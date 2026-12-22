// Per-process sensor display client. Preserve the SDK Frame/IVPS/camera path.
// Common pools belong to the desktop until it exits. Child-created private
// pools use the original SDK. No pixel data is written to disk or a socket.
#include "pineadesk.hpp"
#include "ax_sys_api.h"
#include <algorithm>
#include <atomic>
#include <cstdlib>
#include <cstdio>
#include <cstring>
#include <dlfcn.h>
#include <mutex>

namespace {
constexpr int W = 640, H = 480, N = W * H;
bool plan_ok = false;
std::atomic_bool mine[AX_MAX_POOLS]{};
void release_private() {
    // Never enumerate other processes' pools or call the board-wide pool exit.
    auto destroy =
        reinterpret_cast<decltype(&AX_POOL_DestroyPool)>(dlsym(RTLD_NEXT, "AX_POOL_DestroyPool"));
    if (!destroy)
        return;
    for (unsigned i = 0; i < AX_MAX_POOLS; i++) {
        if (mine[i].exchange(false) && destroy(i) != 0)
            mine[i] = true;
    }
}
std::once_flag cleanup;

std::mutex output;
unsigned char base[N * 3], labels[N * 4];
bool has_base = false, has_labels = false;
int channel_fd(const char *name) {
    char *end = nullptr;
    auto val = std::getenv(name);
    long n = val ? std::strtol(val, &end, 10) : -1;
    if (n < 3 || n > 65535 || !end || *end)
        throw std::runtime_error("bad descriptor");
    return (int)n;
}
pineadesk::Client &screen() {
    static pineadesk::Client client(channel_fd("PINEA_RGB_FD"), channel_fd("PINEA_LINK_FD"));
    return client;
}
unsigned char clip(int c) {
    return static_cast<unsigned char>(std::clamp(c, 0, 255));
}
void render() {
    auto &ui = screen();
    auto *dst = ui.pixels();
    if (!has_labels)
        std::memcpy(dst, base, sizeof base);
    else
        for (int i = 0; i < N; ++i) {
            int a = labels[i * 4 + 3];
            for (int c = 0; c < 3; c++)
                dst[i * 3 + c] = (labels[i * 4 + c] * a + base[i * 3 + c] * (255 - a) + 127) / 255;
        }
    ui.show_rgb();
}
} // namespace
extern "C" {
AX_POOL AX_POOL_CreatePool(AX_POOL_CONFIG_T *cfg) {
    auto create =
        reinterpret_cast<decltype(&AX_POOL_CreatePool)>(dlsym(RTLD_NEXT, "AX_POOL_CreatePool"));
    if (!create || !cfg)
        return AX_INVALID_POOLID;
    auto id = create(cfg);
    if (id < AX_MAX_POOLS) {
        mine[id] = true;
        std::call_once(cleanup, [] { std::atexit(release_private); });
    }
    return id;
}
AX_S32 AX_POOL_DestroyPool(AX_POOL id) {
    auto destroy =
        reinterpret_cast<decltype(&AX_POOL_DestroyPool)>(dlsym(RTLD_NEXT, "AX_POOL_DestroyPool"));
    if (!destroy || id >= AX_MAX_POOLS || !mine[id].exchange(false))
        return -1;
    auto status = destroy(id);
    if (status)
        mine[id] = true;
    return status;
}
AX_S32 AX_POOL_Exit() {
    release_private();
    return 0;
}
AX_S32 AX_POOL_SetConfig(const AX_POOL_FLOORPLAN_T *cfg) {
    plan_ok = false;
    AX_POOL_FLOORPLAN_T active{};
    auto get = reinterpret_cast<decltype(&AX_POOL_GetConfig)>(dlsym(RTLD_NEXT, "AX_POOL_GetConfig"));
    static_assert(sizeof(AX_POOL_FLOORPLAN_T) == 1536, "MaixCAM2 v3.0 ABI");
    if (!get || !cfg || get(&active))
        return -1;
    unsigned verified = 0;
    // AX sorts the live floor plan by block size. Do not rely on registration order.
    for (const auto &want : cfg->CommPool) {
        if (!want.BlkCnt)
            continue;
        bool found = false;
        for (auto &got : active.CommPool) {
            if (got.BlkSize == want.BlkSize && got.BlkCnt >= want.BlkCnt &&
                got.MetaSize >= want.MetaSize && got.CacheMode == want.CacheMode &&
                got.IsMergeMode == want.IsMergeMode &&
                std::strncmp(reinterpret_cast<const char *>(got.PartitionName),
                             reinterpret_cast<const char *>(want.PartitionName),
                             sizeof(got.PartitionName)) == 0) {
                verified++;
                got.BlkCnt -= want.BlkCnt;
                found = true;
                break;
            }
        }
        if (!found) {
            std::fprintf(stderr, "Pinea VO: incompatible pool %lu x %u\n", (unsigned long)want.BlkSize,
                         want.BlkCnt);
            return -1;
        }
    }
    if (!verified)
        return -1;
    plan_ok = true;
    return 0;
}
AX_S32 AX_POOL_Init() {
    return plan_ok ? 0 : -1;
}
}

namespace maix::middleware::maixcam2 {
struct ax_vo_param_t;
struct ax_vo_channel_param_t;
// Match the exported maixcam_lib 1.2.5 Frame layout. Never construct or own
// these SDK buffers. The client copies into shared host memory before return.
class Frame {
  public:
    void *data;
    std::uint64_t phy;
    int len, w, h;
    AX_IMG_FORMAT_E fmt;
    void *frame, *owner;
};
static_assert(sizeof(Frame) == 48);
class VO {
    int layer, channel;
    bool active;

  public:
    VO();
    ~VO();
    int init(ax_vo_param_t *);
    void deinit();
    int get_unused_channel(int);
    int add_channel(int, int, ax_vo_channel_param_t *);
    int del_channel(int, int);
    int push(int, int, Frame *);
};
VO::VO() : layer(0), channel(0), active(false) {}
VO::~VO() {
    deinit();
}
int VO::init(ax_vo_param_t *) {
    try {
        screen();
        active = true;
        return 0;
    } catch (...) {
        return -1;
    }
}
void VO::deinit() {
    active = false;
}
int VO::get_unused_channel(int l) {
    return active && (l == 0 || l == 1) ? 0 : -1;
}
int VO::add_channel(int l, int c, ax_vo_channel_param_t *) {
    layer = l;
    channel = c;
    return active && (l == 0 || l == 1) && c == 0 ? 0 : -1;
}
int VO::del_channel(int l, int) {
    std::lock_guard<std::mutex> lock(output);
    if (l == 1)
        has_labels = false;
    return 0;
}
int VO::push(int l, int c, Frame *f) {
    if (!active || !f || !f->data || l != layer || c != channel || (l != 0 && l != 1))
        return -1;
    try {
        std::lock_guard<std::mutex> lock(output);
        const auto *src = static_cast<unsigned char *>(f->data);
        static unsigned logged = 0;
        if (logged++ < 4)
            std::fprintf(stderr, "Pinea VO: layer %d %dx%d format=%d bytes=%d\n", l, f->w, f->h,
                         (int)f->fmt, f->len);
        const auto fmt = f->fmt;
        // The stock camera sends its unscaled 16:9 preview on layer 0.
        // Preserve aspect ratio under the 640x480 controls. Packed frames only.
        if (!l && f->w == 1920 && f->h == 1080 && f->len == 3110400 &&
            (fmt == AX_FORMAT_YUV420_SEMIPLANAR_VU || fmt == AX_FORMAT_YUV420_SEMIPLANAR)) {
            const int u = fmt == AX_FORMAT_YUV420_SEMIPLANAR ? 0 : 1;
            for (int j = 0; j < 360; j++) {
                auto dst = base + (j + 60) * W * 3;
                const int sy = j * 3 + 1;
                auto ys = src + sy * 1920;
                auto uv = src + (1080 + sy / 2) * 1920;
                for (int i = 0; i < W; i++, dst += 3) {
                    const int x = i * 3 + 1, q = x & ~1;
                    const int a = uv[q + u] - 128, b = uv[q + 1 - u] - 128,
                              y = 298 * (ys[x] - 16) + 128;
                    dst[0] = clip((y + 409 * b) >> 8);
                    dst[1] = clip((y - 100 * a - 208 * b) >> 8);
                    dst[2] = clip((y + 516 * a) >> 8);
                }
            }
            has_base = true;
            render();
            return 0;
        }
        if (f->w != W || f->h != H)
            return -1;
        if (fmt == AX_FORMAT_ARGB8888 || fmt == AX_FORMAT_ABGR8888) {
            if (f->len != N * 4)
                return -1;
            const int r = fmt == AX_FORMAT_ABGR8888 ? 0 : 2;
            for (int i = 0; i < N; i++, src += 4) {
                auto p = l ? labels + i * 4 : base + i * 3;
                p[0] = src[r];
                p[1] = src[1];
                p[2] = src[2 - r];
                if (l)
                    p[3] = src[3];
            }
            if (l)
                has_labels = true;
        } else if (l)
            return -1;
        else if (fmt == AX_FORMAT_BGR888 && f->len == N * 3)
            std::memcpy(base, src, N * 3);
        else if (fmt == AX_FORMAT_RGB888 && f->len == N * 3) {
            for (int i = 0; i < N * 3; i += 3) {
                base[i] = src[i + 2];
                base[i + 1] = src[i + 1];
                base[i + 2] = src[i];
            }
        } else if (fmt == AX_FORMAT_YUV400 && f->len == N) {
            for (int i = 0; i < N; i++)
                base[i * 3] = base[i * 3 + 1] = base[i * 3 + 2] = src[i];
        } else if ((fmt == AX_FORMAT_YUV420_SEMIPLANAR || fmt == AX_FORMAT_YUV420_SEMIPLANAR_VU) &&
                   f->len == N * 3 / 2) {
            int u = fmt == AX_FORMAT_YUV420_SEMIPLANAR ? 0 : 1;
            for (int j = 0; j < H; j++)
                for (int i = 0; i < W; i += 2) {
                    int p = j * W + i, q = N + (j / 2) * W + i;
                    int a = src[q + u] - 128, b = src[q + 1 - u] - 128;
                    for (int k = p; k < p + 2; k++) {
                        int y = 298 * (src[k] - 16) + 128;
                        base[3 * k] = clip((y + 409 * b) >> 8);
                        base[3 * k + 1] = clip((y - 100 * a - 208 * b) >> 8);
                        base[3 * k + 2] = clip((y + 516 * a) >> 8);
                    }
                }
        } else
            return -1;
        if (!l)
            has_base = true;
        if (has_base)
            render();
        return 0;
    } catch (...) {
        return -1;
    }
}
} // namespace maix::middleware::maixcam2
