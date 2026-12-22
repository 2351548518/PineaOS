#pragma once
// Intent limits the capabilities and the evidence required to finish. It
// never generates a tool call. No text written by a model can mint a receipt.
#include <cjson/cJSON.h>
#include <algorithm>
#include <initializer_list>
#include <string>
#include <stdexcept>

namespace native_agent {
namespace evidence63 {
using std::string;
inline bool has(const string &text, std::initializer_list<const char *> needles) {
    for (const auto word : needles)
        if (text.find(word) != string::npos)
            return true;
    return false;
}
inline bool key(const string &s) {
    return s.size() == 16 && s.find_first_not_of("0123456789abcdef") == string::npos;
}
inline bool yes(const cJSON *data, const char *name) {
    return cJSON_IsTrue(cJSON_GetObjectItemCaseSensitive(data, name));
}
inline string field(const cJSON *data, const char *name) {
    auto p = cJSON_GetObjectItemCaseSensitive(data, name);
    return cJSON_IsString(p) ? p->valuestring : "";
}
struct Photo {
    string token;
    bool saved = false, indexed = false, shown = false;
    bool issued() const {
        return !token.empty();
    }
    void begin(const string &id) {
        if (issued() || !key(id))
            throw std::invalid_argument("本轮已申请过快门，不能重复拍摄");
        token = id;
    }
    // Only call for a matched desktop response. The opaque ID is private:
    // it never belongs in tool arguments, model observations or summaries.
    bool accept(const cJSON *data, const string &app, bool viewing = false) {
        if (!issued() || !cJSON_IsObject(data) || field(data, "app") != app ||
            field(data, "photo") != token || !yes(data, "saved"))
            return false;
        saved = true;
        indexed = yes(data, "indexed");
        if (viewing)
            shown = indexed && yes(data, "displayed");
        return !viewing || shown;
    }
    string missing(bool view) const {
        if (!issued())
            return "未触发快门，没有拍照。";
        if (!saved)
            return "拍摄结果未确认。请核对本次照片，未重复拍摄。";
        if (!indexed)
            return "照片已保存，相册收录尚未确认。请重新核对，避免重复拍照。";
        if (view && !shown)
            return "照片已保存到相册，但还没确认相册显示了这一张。";
        return {};
    }
    string outcome(bool requested) const {
        if (saved && indexed)
            return "photo";
        if (issued())
            return "check";
        return requested ? "missed" : "";
    }
};

// Keep affirmative UI operations separate from words quoted in prohibitions.
// The result can narrow a host grant. It never identifies an app or opens it.
struct Interaction {
    string positive;
    bool restricted = false, noTap = false, noSelection = false, noLaunch = false;

    void clause(const string &part) {
        size_t cut = string::npos;
        for (const string word :
             {"不要",   "不许",   "不必",   "不需",   "不用",   "不能",   "不允",   "不准",   "不再",
              "不做",   "不进行", "不执行", "别点",   "别按",   "别碰",   "别动",   "别摸",   "别切",
              "别选",   "别操作", "别暂停", "别改",   "别调",   "别翻",   "别展开", "别去",   "别再",
              "别帮",   "别做",   "别对",   "别进行", "请勿",   "禁止",   "无需",   "无须",   "避免",
              "勿点",   "不点",   "不按",   "不碰",   "不触",   "不动",   "不操作", "不暂停", "不切",
              "不选",   "不翻",   "不展",   "不改",   "不修改", "不变更", "不更改", "不调",   "不拍",
              "不摸",   "不打开", "不进入", "不启动", "不点开", "不开启", "不唤起", "别打开", "别进入",
              "别启动", "别开启", "别唤起"}) {
            auto pos = part.find(word);
            // 文字识别点击暂停 contains “别点” across the name/action boundary.
            while (pos != string::npos && pos >= 3 && word.rfind("别", 0) == 0 &&
                   has(part.substr(pos - 3, 3), {"识", "类", "区", "分", "鉴", "判", "辨", "特"}))
                pos = part.find(word, pos + 1);
            cut = std::min(cut, pos);
        }
        positive += part.substr(0, cut);
        positive += '\n'; // a negation cannot splice two adjacent words into a verb
        if (cut == string::npos)
            return;
        const string scope = part.substr(cut);
        // The app registry resolves names across the whole request. If a
        // launch is negated it cannot yet prove which names are in scope.
        noLaunch |= has(scope, {"打开", "进入", "启动", "点开", "开启", "唤起"});
        const bool touch =
            has(scope, {"点击",   "点按",   "按键",   "按下",   "触碰",   "触摸",   "轻触",  "点一下",
                        "操作",   "点按钮", "点任何", "碰任何", "动任何", "不点",   "别点",  "别动",
                        "不要点", "不要动", "触控",   "别按",   "不按",   "按任何", "按按钮"});
        noSelection |= has(scope, {"切换", "切到", "选择", "选中", "选项", "列表项", "改动模式",
                                   "更改模式", "修改模式", "改选"});
        const bool choiceOnly = has(scope, {"选项", "列表项", "列表中", "列表里"}) &&
                                !has(scope, {"任何按钮", "任何控件", "任何操作", "整个页面"});
        noTap |= touch && !choiceOnly;
        restricted |= touch || noSelection ||
                      has(scope, {"暂停", "定格", "改动", "改变", "更改", "变更", "修改", "翻页",
                                  "展开", "拍摄", "拍照", "切换"});
    }
    explicit Interaction(string s) {
        for (const string sep : {"，", "。", "；", ",", ";", "！", "!", "但", "然后", "接着"}) {
            for (size_t i = 0; (i = s.find(sep, i)) != string::npos; ++i)
                s.replace(i, sep.size(), "\n");
        }
        for (size_t i = 0; i < s.size();) {
            const size_t next = s.find('\n', i);
            if (i != next)
                clause(s.substr(i, next - i));
            if (next == string::npos)
                break;
            i = next + 1;
        }
    }
};

struct Goal {
    bool photo = false, view = false, multiple = false, home = false, chat = false, change = false;
    bool readLevel = false, writeLevel = false, pet = false, conditional = false, previewOnly = false;
    bool readOnly = false, menuOnly = false;
    string denied;
    int targetLevel = -1;
    void init(const string &raw, bool enabled) {
        *this = Goal{};
        if (!enabled)
            return;
        string s;
        for (char c : raw)
            if (c != ' ' && c != '\t' && c != '\r')
                s += c;
        const Interaction ui(s);
        s.erase(std::remove(s.begin(), s.end(), '\n'), s.end());
        // A negative, hypothetical or informational mention cannot authorize
        // the shutter. The model can still be asked to explain how it works.
        bool action = has(s, {"拍照", "拍个照", "拍张照", "拍一张", "拍张照片", "拍摄一张", "拍摄照片",
                              "拍个照片", "拍一幅", "按快门", "按下快门", "按一次快门", "拍下",
                              "照一张", "照张相", "照相", "拍两张", "连拍"});
        const bool refuse = has(
            s, {"不拍",     "别拍",       "不许拍",   "不能拍",   "别按",     "不按",     "禁止",
                "仅预览",   "只预览",     "等我按",   "我自己拍", "我来拍",   "先不",     "拍照功能",
                "拍照按钮", "拍照模式",   "拍照界面", "拍照教程", "拍照步骤", "拍照方法", "拍照分析",
                "拍照吗",   "拍张照吗",   "不要",     "示例",     "比如",     "例如",     "假设",
                "假如",     "我说",       "什么是",   "能拍",     "可以拍",   "支持拍",   "请勿",
                "不保存",   "取消",       "如何",     "怎么",     "别给",     "不要给",   "别帮",
                "不需要",   "不用",       "是否",     "为什么",   "请问",     "能否",     "能不能",
                "不准",     "不能",       "别让",     "暂不",     "不想",     "并非",     "没让",
                "不允许",   "不希望",     "不可以",   "不进行",   "跳过",     "无需",     "只打开",
                "只开",     "仅打开",     "写教程",   "解释",     "演示步骤", "这句话",   "翻译",
                "转述",     "文字",       "口令",     "写入文件", "等待我",   "手动拍",   "不要按",
                "测试语句", "是什么意思", "是什么",   "什么意思", "有哪些",   "怎么样",   "能做什么",
                "操作方法", "拍照要",     "拍照前",   "拍照时"});
        photo = action && !refuse;
        multiple = photo && has(s, {"两张", "二张", "多张", "几张", "连拍", "一组", "三张", "四张",
                                    "五张", "张照片再拍", "再拍一张"});
        for (size_t p = 0; (p = s.find("张", p)) != string::npos; p += string("张").size())
            if (photo && p && s[p - 1] >= '0' && s[p - 1] <= '9' &&
                (s[p - 1] != '1' || (p >= 2 && s[p - 2] >= '0' && s[p - 2] <= '9')))
                multiple = true;
        view = photo && has(s, {"打开相册", "在相册", "相册里", "相册看", "去相册", "进相册",
                                "到相册查看", "到相册看", "查看照片", "查看这张", "查看刚拍",
                                "看一下照片", "展示照片", "看刚拍", "给我看", "给我看看", "显示照片"});
        home = has(s, {"回桌面", "回到桌面", "返回桌面", "退回桌面", "退出应用", "回主屏"});
        chat = has(s, {"回对话", "回到对话", "回聊天", "回到聊天", "返回对话", "返回聊天"});
        conditional = has(s, {"如果", "若", "否则", "当且仅当"});
        if (ui.noLaunch)
            denied = "指令中有禁止打开应用的要求。未执行，请只列出允许打开的应用。";
        // Without a locally verified predicate, a conditional request
        // cannot authorize a shutter. Never reduce it to a preview either.
        if (photo && (conditional || has(s, {"满足条件", "前提是", "才拍", "仅当", "除非"})))
            denied = "无法核实拍摄条件，未执行。请先确认条件，再单独下达拍摄指令。";
        if (!denied.empty())
            photo = view = multiple = false;
        pet = has(ui.positive, {"宠物"}) && has(ui.positive, {"摸", "碰", "点一下", "轻触"});
        readLevel = has(ui.positive, {"亮度"}) &&
                    has(ui.positive, {"看", "读", "查询", "告诉", "多少", "获取", "检查"});
        writeLevel =
            has(ui.positive, {"亮度"}) &&
            has(ui.positive, {"调到", "调成", "改成", "调节", "调高", "调低", "调整", "调亮", "调暗",
                              "改为", "设置为", "设为", "改到", "调至", "设置成", "亮度调"});
        if (writeLevel && !refuse && !conditional &&
            !has(s, {"别", "不", "吗", "？", "?", "仅查看", "先问", "确认", "可否", "恢复", "还原",
                     "复原", "改回", "调回"})) {
            const auto pos = s.find_first_of("0123456789");
            if (pos != string::npos) {
                auto end = s.find_first_not_of("0123456789", pos);
                if (end == string::npos)
                    end = s.size();
                const auto before = s.substr(0, pos);
                bool explicitValue = false;
                for (const string expr :
                     {"亮度调到", "亮度调至", "亮度调成", "亮度调整到", "亮度设置为", "亮度改到",
                      "亮度设为", "亮度改为", "亮度改成", "亮度调整为", "亮度设置成", "亮度调节到",
                      "亮度调整至", "调节亮度到", "调整亮度到", "设置亮度为", "调整显示亮度到",
                      "调节显示亮度到"})
                    if (before.size() >= expr.size() &&
                        before.compare(before.size() - expr.size(), expr.size(), expr) == 0)
                        explicitValue = true;
                string after = s.substr(end);
                for (const string mark : {"%", "％"})
                    if (after.rfind(mark, 0) == 0) {
                        after.erase(0, mark.size());
                        break;
                    }
                bool boundary = after.empty();
                for (const string sep : {"。", "，", ",", ";", "；", "！", "后", "然后", "并", "再"})
                    if (after.rfind(sep, 0) == 0)
                        boundary = true;
                if (explicitValue && boundary && end - pos <= 3 &&
                    after.find_first_of("0123456789") == string::npos) {
                    const int n = std::stoi(s.substr(pos, end - pos));
                    if (n >= 10 && n <= 100)
                        targetLevel = n;
                }
            }
        }
        // A navigation request to open a chooser grants no right to pick
        // an option. Distinguish verbs aimed at a control from asking which
        // controls are visible, or describing where to return afterwards.
        const bool navigate = has(ui.positive, {"点开", "打开", "展开", "进入", "点击", "点按", "查看",
                                                "浏览", "检查", "核对"});
        const bool menu = has(ui.positive, {"模式列表", "模式菜单", "选择列表"}) ||
                          (navigate && has(ui.positive, {"选择模式"}) &&
                           has(ui.positive, {"点开选择", "打开选择", "展开选择", "进入选择", "点击选择",
                                             "点按选择", "菜单", "列表", "选项"}));
        const bool edit = has(ui.positive, {"试选", "试遍", "切到", "更换", "换成", "改成", "切换到",
                                            "依次选", "轮流选", "选另", "选一个", "再选择", "选中第"});
        menuOnly =
            menu &&
            (ui.noSelection ||
             (!edit && has(ui.positive, {"只打开", "仅打开", "只看", "仅看", "只查看", "仅查看",
                                         "只浏览", "仅浏览", "只展开", "仅展开", "只读", "保留原",
                                         "保持原", "维持原", "不要改变", "不改变", "不更改"})));
        string destination = ui.positive;
        for (const string back : {"返回", "回到", "退到", "退回", "回至", "返回到", "退回到"})
            for (const string owner : {"", "应用", "本应用", "当前应用", "原应用"})
                for (const string root : {"首页", "主页", "主界面", "首屏"}) {
                    const string phrase = back + owner + root;
                    for (auto pos = destination.find(phrase); pos != string::npos;
                         pos = destination.find(phrase, pos + 1))
                        destination.replace(pos, phrase.size(), "\n");
                }
        const bool landing = has(destination, {"首页", "主页", "主界面", "首屏", "第一屏", "当前页",
                                               "当前界面", "初始页", "初始界面", "默认页"});
        const bool only =
            has(ui.positive, {"只浏览", "仅浏览", "只看", "仅看", "只查看", "仅查看", "只读", "仅读",
                              "只观察", "仅观察", "只预览", "仅预览", "只截图", "仅截图", "只需看",
                              "只需查看", "只需要看", "仅需查看", "纯浏览"});
        const bool observe =
            has(ui.positive, {"浏览", "查看", "看一下", "看一眼", "看看", "读屏", "读取", "观察",
                              "有哪些", "描述", "列出", "截图", "检查", "确认"});
        string actions = ui.positive;
        if (observe)
            for (const string label : {"可点击", "可点按", "能点击", "可以点击", "支持点击", "暂停按钮",
                                       "暂停键", "切换按钮"}) {
                for (size_t pos = 0; (pos = actions.find(label, pos)) != string::npos; ++pos)
                    actions.replace(pos, label.size(), "\n");
            }
        change = menu ||
                 has(actions, {"暂停", "定格", "歇一会", "切到", "试选", "换个", "反过来", "翻一页",
                               "切一遍", "翻回", "切换", "展开列表", "试遍", "切回来", "点击", "点按"});
        // Opening a selector is itself an authorized navigation operation.
        // No blanket ban on reading a level from a nested settings page.
        readOnly = ui.noTap || (only && landing) ||
                   (!change && !photo && !readLevel && !writeLevel &&
                    (ui.restricted || only || (landing && observe) ||
                     has(ui.positive, {"读屏", "截图", "仅预览", "只预览"})));
        if (readOnly) {
            change = menuOnly = photo = view = multiple = writeLevel = false;
            targetLevel = -1;
        }
        previewOnly = !photo && !change && !readLevel && !writeLevel && !home && !chat && !pet &&
                      !conditional && !observe &&
                      has(s, {"打开", "进入", "启动", "点开", "帮我开", "开一下"}) &&
                      !has(s, {"退出", "关掉", "关闭", "退回", "读取", "读屏", "截图", "视觉模型",
                               "回到", "恢复", "切回", "翻页", "查看", "看一下", "查询"});
        readOnly |= previewOnly;
    }
    // A readback, not a settings-page visit, proves that a level was read.
    static int level(const string &text) {
        if (text.size() < 2 || text.size() > 4 || text.back() != '%' ||
            text.find_first_not_of("0123456789") != text.size() - 1)
            return -1;
        int n = std::stoi(text.substr(0, text.size() - 1));
        return n <= 100 ? n : -1;
    }
    string levelProblem(int actual, bool changed) const {
        if (writeLevel && (!changed || targetLevel < 0 || actual != targetLevel))
            return "没有核对到目标亮度，无法确认调节成功。";
        if (readLevel && actual < 0)
            return "没有读到实际亮度。";
        return {};
    }
};
} // namespace evidence63
} // namespace native_agent
