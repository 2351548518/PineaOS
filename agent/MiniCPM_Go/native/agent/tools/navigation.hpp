#pragma once
#include "../models/model.hpp"
#include <charconv>
namespace native_agent {
namespace nav53 {
// A capability question is not an instruction to operate a device. A new,
// affirmative sentence may explicitly request execution in the same message.
inline string nonImperativeNames(const string &raw) {
    // A negative imperative cannot start in the last character of a noun.
    // Preserve any independent negation following that noun.
    string goal = raw;
    for (const string word : {"分别", "识别", "类别", "区别", "鉴别", "判别", "辨别", "特别"})
        for (auto at = goal.find(word); at != string::npos; at = goal.find(word, at + word.size()))
            goal.replace(at + word.size() - 3, 3, "   ");
    return goal;
}
inline bool informationOnly(const string &raw) {
    const auto goal = nonImperativeNames(raw);
    auto question = goal.find("怎么");
    if (question != string::npos &&
        !contains(goal, {"不",   "别",   "禁止", "举例", "示例", "假设", "解释", "演示", "取消",
                         "请勿", "停止", "教程", "方法", "假如", "是否", "拍照", "执行", "运行",
                         "录音", "发送", "上传", "保存", "删除", "亮度", "修改"})) {
        const auto sep = min(goal.find("。", question), goal.find("？", question));
        if (sep != string::npos) {
            auto suffix = trim(goal.substr(sep + string("。").size()));
            if (!contains(suffix, {"怎么", "为什么", "如何", "如果", "吗", "？", "?"}) &&
                (suffix.rfind("打开", 0) == 0 || suffix.rfind("请打开", 0) == 0 ||
                 suffix.rfind("进入", 0) == 0) &&
                contains(suffix, {"点击", "点按", "点开", "，点", "再点", "然后点"}))
                return false;
        }
    }
    if (contains(goal, {"不要",       "禁止",   "不允许",   "别打开",   "先不",
                        "如何",       "怎么",   "演示步骤", "写教程",   "取消",
                        "停止",       "别动",   "别点",     "请勿",     "不操作",
                        "只解释",     "暂不",   "解释一下", "解释打开", "会发生什么",
                        "是什么意思", "仅说明", "举例说明", "假如我说", "比如我说"}))
        return true;
    if (!contains(goal, {"能否", "能不能", "可不可以", "能打开", "可以打开", "是否能", "是否可以"}))
        return false;
    for (const string delim : {"？", "?", "。", "；", ";", "\n"}) {
        auto p = goal.find(delim);
        if (p == string::npos)
            continue;
        string after = trim(goal.substr(p + delim.size()));
        if (!contains(after, {"能否", "能不能", "可不可以", "是否", "吗", "?", "？"}) &&
            contains(after, {"实际", "请执行", "请打开", "帮我", "现在打开", "直接执行", "试一次"}))
            return false;
    }
    return true;
}

// Use one restriction for every model-bound binary input, including screens.
inline bool mediaDenied(const string &goal) {
    string s;
    for (char c : goal)
        if (c != ' ' && c != '\t' && c != '\r' && c != '\n')
            s += c;
    return contains(s, {"不发",     "别发",     "离线",       "不要上传",  "不上传",   "别上传",
                        "禁止上传", "请勿上传", "不联网",     "不要联网",  "别联网",   "禁止联网",
                        "请勿联网", "不外传",   "别外传",     "只在本机",  "仅在本机", "仅本地",
                        "只在本地", "仅在本地", "仅查看大小", "仅查看文件"});
}
inline bool mediaIntent(const string &goal, bool visual) {
    if (mediaDenied(goal))
        return false;
    return visual ? contains(goal, {"看图", "看一下图", "看这张", "查看图片", "查看照片", "图像理解",
                                    "分析图片", "识别图片", "识别照片", "图片内容", "照片内容",
                                    "视觉识别", "视觉模型", "视觉和双工", "画面内容", "看这幅"})
                  : contains(goal, {"听一下", "听这", "听音", "听录音", "听语音", "双工", "语音转写",
                                    "音频内容", "语音识别", "音频转文字", "转录", "听 "});
}
// Track only observed, reversible state. No app IDs, action sequences or
// invented target values. The model decides how to restore the requested state.
struct Restore {
    bool requested = false, selectionMirrorsMode = false;
    map<string, string> initial, difference;
    void init(const string &goal) {
        requested =
            contains(goal, {"还原", "复原", "恢复原", "切回", "改回", "恢复正常", "再恢复", "恢复显示",
                            "恢复预览", "恢复分类", "恢复识别", "翻回", "最初那档", "回到刚打开"}) ||
            (contains(goal, {"暂停", "定格", "歇一会"}) &&
             contains(goal, {"继续", "恢复", "接着", "重新显示"}));
    }
    void reset() {
        initial.clear();
        difference.clear();
        selectionMirrorsMode = false;
    }
    void observe(const cJSON *current) {
        if (!requested)
            return;
        // A selector sheet reports [selected] while the parent reports mode.
        // Link them only after seeing the same initial value on both pages.
        auto selected = cJSON_GetObjectItemCaseSensitive(current, "selected");
        auto mode = cJSON_GetObjectItemCaseSensitive(current, "mode");
        if (!initial.count("selected") && !mode && initial.count("mode") &&
            cJSON_GetArraySize(selected) == 1 && cJSON_IsString(selected->child))
            selectionMirrorsMode = initial.at("mode") == dump(selected->child);
        for (auto field :
             {"paused", "axes", "speed", "resolution", "sort", "selected", "position", "mode"}) {
            auto v = cJSON_GetObjectItemCaseSensitive(current, field);
            if (!v)
                continue;
            const auto value = dump(v);
            auto old = initial.emplace(field, value).first;
            if (old->second == value)
                difference.erase(field);
            else
                difference[field] = old->second;
        }
        if (selectionMirrorsMode && !selected && cJSON_IsString(mode) &&
            dump(mode) == initial.at("mode"))
            difference.erase("selected");
    }
    string reminder() const {
        string text;
        for (auto &f : difference)
            text += f.first + "=" + f.second + " ";
        return text;
    }
};
// Corroborate only explicit equality to a published option. Do not
// infer numeric thresholds, free-form conditions, or a choice of action.
inline int verifiedSide(const string &condition, const cJSON *frame) {
    if (condition.empty() || contains(condition, {"不", "或", "且", "同时", "并且", "包含", "不是",
                                                  "大于", "小于", "等于或"}))
        return -1;
    auto end = condition.find("就");
    if (end == string::npos)
        return -1;
    string before = condition.substr(0, end);
    string expected;
    for (const string verb : {"是", "为", "选中"}) {
        auto pos = before.rfind(verb);
        if (pos == string::npos)
            continue;
        expected = trim(before.substr(pos + verb.size()));
        for (const string punct : {"，", ",", " "})
            if (expected.size() >= punct.size() &&
                expected.compare(expected.size() - punct.size(), punct.size(), punct) == 0)
                expected = trim(expected.substr(0, expected.size() - punct.size()));
        break;
    }
    if (expected.empty() || expected.size() > 80)
        return -1;
    // A literal comparison to the current field is independent of the list
    // of selectable controls. Never read an option label as a current value.
    if (contains(before, {"模式", "标题"}) &&
        !contains(before, {"选项", "按钮", "开头", "结尾", "之一", "相同", "一样", "上次", "之前"})) {
        if (contains(before, {"模式"}) && contains(before, {"标题"}))
            return -1;
        auto val =
            cJSON_GetObjectItemCaseSensitive(frame, contains(before, {"模式"}) ? "mode" : "title");
        if (cJSON_IsString(val) && *val->valuestring)
            return expected == val->valuestring ? 0 : 1;
    }
    auto choices = cJSON_GetObjectItemCaseSensitive(frame, "selected");
    if (!cJSON_IsArray(choices) || cJSON_GetArraySize(choices) != 1)
        return -1;
    auto current = choices->child;
    if (!cJSON_IsString(current))
        return -1;
    if (expected == current->valuestring)
        return 0;
    auto rows = cJSON_GetObjectItemCaseSensitive(frame, "controls");
    if (cJSON_IsArray(rows))
        for (auto row = rows->child; row; row = row->next) {
            auto option = cJSON_GetArrayItem(row, 0);
            auto h = cJSON_GetArrayItem(row, 2);
            if (!cJSON_IsString(option) || expected != option->valuestring || !cJSON_IsNumber(h))
                continue;
            for (auto other = rows->child; other; other = other->next) {
                auto label = cJSON_GetArrayItem(other, 0);
                auto y = cJSON_GetArrayItem(other, 2);
                if (cJSON_IsString(label) && string(current->valuestring) == label->valuestring &&
                    cJSON_IsNumber(y) && y->valueint == h->valueint)
                    return 1;
            }
        }
    return -1;
}
struct Target {
    string label;
    int x, y;
    bool enabled;
};
inline vector<Target> nodes(const string &view) {
    vector<Target> result;
    if (view.empty())
        return result;
    auto tree = parse(view);
    auto rows = cJSON_GetObjectItemCaseSensitive(tree.get(), "controls");
    auto buttons = cJSON_GetObjectItemCaseSensitive(tree.get(), "buttons");
    check(cJSON_IsArray(buttons) && cJSON_GetArraySize(buttons) <= 64, "缺少窗口按钮");
    set<string> visible;
    for (auto p = buttons->child; p; p = p->next)
        if (cJSON_IsString(p))
            visible.emplace(p->valuestring);
    if (!rows) {
        for (auto p = buttons->child; p; p = p->next)
            if (cJSON_IsString(p))
                result.push_back({p->valuestring, -1, -1, true});
        return result;
    }
    check(cJSON_IsArray(rows) && cJSON_GetArraySize(rows) <= 64, "控件数量异常");
    for (auto p = rows->child; p; p = p->next) {
        auto at = [&](int i) { return cJSON_GetArrayItem(p, i); };
        auto valid = [&](int i, int limit) {
            auto v = at(i);
            return cJSON_IsNumber(v) && v->valuedouble == v->valueint && v->valueint >= 0 &&
                   v->valueint < limit;
        };
        check(cJSON_IsArray(p) && cJSON_GetArraySize(p) == 4 && cJSON_IsString(at(0)) &&
                  valid(1, 640) && valid(2, 480) && valid(3, 2),
              "控件数据异常");
        string label = at(0)->valuestring;
        result.push_back({label, at(1)->valueint, at(2)->valueint,
                          at(3)->valueint == 1 && visible.count(label) > 0});
    }
    return result;
}
inline int decimal(const string &s, int upper) {
    int n = 0;
    auto last = s.data() + s.size();
    auto res = from_chars(s.data(), last, n);
    check(res.ec == errc{} && res.ptr == last && n >= 0 && n < upper, "控件编号或坐标无效");
    return n;
}
inline string resolve(const string &view, const string &input) {
    auto targets = nodes(view);
    bool number = input.size() && input[0] == '#', point = input.size() && input[0] == '@';
    int index = -1, x = 0, y = 0;
    if (number)
        index = decimal(input.substr(1), 65) - 1;
    if (point) {
        auto split = input.find(',');
        check(split != string::npos, "缺少坐标");
        x = decimal(input.substr(1, split - 1), 640);
        y = decimal(input.substr(split + 1), 480);
    }
    const Target *match = nullptr;
    for (size_t i = 0; i < targets.size(); i++) {
        auto &t = targets[i];
        if (number  ? int(i) == index && t.x >= 0
            : point ? t.x >= 0 && ((x - t.x) * (x - t.x) + (y - t.y) * (y - t.y) <= 144)
                    : input == t.label) {
            check(!match && t.enabled, "位置不明确或控件已选中，请重新观察");
            match = &t;
        }
    }
    check(match, "目标不在当前可操作控件中，请依据新页面选择");
    check(count_if(targets.begin(), targets.end(),
                   [&](const Target &t) { return t.label == match->label; }) == 1,
          "同名控件无法唯一定位，未执行");
    return match->label;
}
inline bool constrain(cJSON *fn, const string &view) {
    if (view.empty())
        return false;
    auto params = cJSON_GetObjectItemCaseSensitive(fn, "parameters");
    auto props = cJSON_GetObjectItemCaseSensitive(params, "properties");
    auto label = cJSON_GetObjectItemCaseSensitive(props, "label");
    auto choices = cJSON_AddArrayToObject(label, "enum");
    // The device ultimately acts on a label. Even a unique coordinate
    // cannot disambiguate two controls once reduced to that wire format.
    const auto targets = nodes(view);
    map<string, size_t> copies;
    for (const auto &t : targets)
        ++copies[t.label];
    for (const auto &t : targets)
        if (t.enabled && !t.label.empty() && copies[t.label] == 1 && t.label.front() != '#' &&
            t.label.front() != '@')
            cJSON_AddItemToArray(choices, cJSON_CreateString(t.label.c_str()));
    return cJSON_GetArraySize(choices) > 0;
}
} // namespace nav53
} // namespace native_agent
