// Foreground O5 admission and audio conversion. The C ABI has no allocation,
// OS handles, Python objects, model/tool execution rights or process state.
#if defined(_WIN32)
#define API extern "C" __declspec(dllexport)
// Empty Win64 loader entry for the freestanding parity-test DLL.
extern "C" {
unsigned int _tls_index = 0;
int __stdcall _DllMainCRTStartup(void *, unsigned, void *) {
    return 1;
}
}
#else
#define API extern "C" __attribute__((visibility("default")))
#endif

static_assert(sizeof(short) == 2 && sizeof(float) == 4 && __BYTE_ORDER__ == __ORDER_LITTLE_ENDIAN__);
using Byte = unsigned char;
using Wide = long long;
API int g52_version() {
    return 5202;
}

template <class T> inline T read(const Byte *p) {
    T v;
    __builtin_memcpy(&v, p, sizeof(v));
    return v;
}
template <class T> inline void write(Byte *p, T v) {
    __builtin_memcpy(p, &v, sizeof(v));
}

// mode 1 S16 → float32, 2 float32 → S16, 3 four-slot capture → mono.
API int g52_pcm(int mode, const Byte *data, int size, Byte *out, int capacity) {
    if (!data || !out || size < 0 || size > 8 * 1024 * 1024)
        return -1;
    if (mode == 1 && size % 2 == 0 && capacity >= size * 2) {
        for (int i = 0; i < size; i += 2)
            write<float>(out + 2 * i, float(read<short>(data + i)) * (1.0f / 32768.f));
        return size * 2;
    }
    if (mode == 2 && size % 4 == 0 && capacity >= size / 2) {
        for (int i = 0; i < size; i += 4) {
            float v = read<float>(data + i);
            if (!__builtin_isfinite(v))
                return -2;
            v = v > 1.f ? 1.f : v < -1.f ? -1.f : v;
            write<short>(out + i / 2, short(v * 32767.f));
        }
        return size / 2;
    }
    if (mode == 3 && size % 8 == 0 && capacity >= size / 4) {
        for (int i = 0; i < size; i += 8) {
            if (read<unsigned>(data + i + 4) != 0)
                return -3;
            write<short>(out + i / 4,
                         short((int(read<short>(data + i)) + read<short>(data + i + 2)) / 2));
        }
        return size / 4;
    }
    return -1;
}

// Population stddev > 120, DC offset excluded. Bound n to protect the two
// 64-bit products. Do not need a float buffer, sqrt, or Python array.
API int g52_voice(const Byte *data, int size) {
    if (!data || size < 0 || size > 96000 || size % 2 != 0)
        return -1;
    Wide sum = 0, sq = 0;
    for (int i = 0; i < size; i += 2) {
        int sample = read<short>(data + i);
        sum += sample;
        sq += sample * sample;
    }
    Wide n = size / 2;
    return n * sq - sum * sum > 14400 * n * n;
}

// 1: speech needed. 2: still speaking. 3: turn already consumed.
// 4: another FC tried to reuse the speech boundary consumed by the agent.
API int g52_gate(unsigned flags, double now, double voice, double sent, double consumed) {
    const bool action = flags & 1, guarded = flags & 2, muted = flags & 4;
    const bool agent = flags & 8, conflict = flags & 16, have_bridge = flags & 32;
    if (flags & ~63u || !__builtin_isfinite(now) || !__builtin_isfinite(voice) ||
        !__builtin_isfinite(sent) || !__builtin_isfinite(consumed))
        return 1;
    if (action && (muted || voice > now || now - voice > 14.))
        return 1;
    if (guarded && (voice > sent || now - voice < .32))
        return 2;
    if (agent && conflict)
        return 3;
    if (have_bridge && !agent && action && sent <= consumed)
        return 4;
    return 0;
}

namespace {
// ASCII folding for media extensions. Text is supplied by Python's UTF-8
// encoder. Starts/ends are always checked against the given byte length.
struct Text {
    const char *p;
    int n;
    static char fold(char c) {
        return (c >= 'A' && c <= 'Z') ? char(c + 32) : c;
    }
    bool at(int i, const char *word) const {
        for (; *word; ++i, ++word)
            if (i >= n || fold(p[i]) != *word)
                return false;
        return true;
    }
    template <int Count> bool any(const char *const (&words)[Count]) const {
        for (int i = 0; i < n; ++i) {
            if ((p[i] & 0xc0) == 0x80)
                continue;
            for (const char *w : words)
                if (fold(p[i]) == *w && at(i, w))
                    return true;
        }
        return false;
    }
    bool negated() const {
        if (any({"不要", "不许", "禁止", "不允许", "取消", "停止", "暂不", "先不"}))
            return true;
        for (int i = 0; i < n; ++i)
            if (at(i, "别")) {
                int j = i + 3;
                if (at(j, "再") || at(j, "去"))
                    j += 3;
                else if (at(j, "给我") || at(j, "帮我"))
                    j += 6;
                for (auto verb : verbs)
                    if (at(j, verb))
                        return true;
            }
        return false;
    }
    static constexpr const char *verbs[] = {"开", "打", "拍", "改", "做", "调", "执",
                                            "连", "启", "保", "删", "写", "查", "点"};
};
} // namespace

// Positive decisions: 1 submit, 2 review, 3 release foreground, 4 answer.
// The caller binds the exact job/SID and must still check its stored question.
API int g52_admit(const char *s, int len, unsigned flags) {
    if (!s || len <= 0 || len > 3800 || (flags & ~255u))
        return -1;
    for (int i = 0; i < len; ++i)
        if (!s[i])
            return -1;
    const Text t{s, len};
    if (t.negated())
        return -1;
    const bool reply = flags & 1, full = flags & 2, job = flags & 4, fresh_question = flags & 8;
    const bool screen = flags & 16, asr = flags & 32, recognized = flags & 64,
               safe_screen = flags & 128;
    if (reply) {
        if (!job || !fresh_question || !full || len > 1000)
            return -2;
        if (t.any({"打开", "启动", "点击", "切换", "保存", "追加", "删除", "执行", "运行", "上传",
                   "联网", "拍照", "录音", "文件", "屏幕", "密码", "秘钥", "密钥", "授权", "mcp"}))
            return -3;
        return 4;
    }
    if (job)
        return -4;
    if (t.any(
            {"怎么", "如何", "能否", "能不能", "如果我说", "举例", "教程", "假如", "假设", "演示步骤"}))
        return -5;
    if (!full || !recognized ||
        t.any({"删除",     "清空", "支付", "下单", "转账", "安装", "卸载",   "重启", "关机",
               "恢复出厂", "上传", "外发", "发给", "发送", "联网", "下载",   "拍照", "拍摄",
               "录像",     "录音", "相机", "镜头", "相册", "摄像", "麦克风", "密码", "密钥",
               "授权",     "改动", "覆盖", "改名", "追加", "归档", "修改",   "调节", "设置亮度",
               "调亮",     "调暗", "音量", "mcp",  ".jpg", ".pcm", ".wav",   ".mp4"}))
        return 2;
    if (!asr &&
        ((screen && !safe_screen) || t.any({"新建", "创建", "写入", "保存", "存到", "存为", "工作区",
                                            "已有文件", "存盘", "落盘", "点击", "点按", "操作屏幕"})))
        return 2;
    return screen ? 3 : 1;
}
