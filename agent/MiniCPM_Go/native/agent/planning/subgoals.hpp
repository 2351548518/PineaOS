#pragma once
#include "../verification/evidence.hpp"

namespace native_agent {
namespace runtime68 {
// This layer may constrain a granted window. It cannot introduce an app,
// choose a branch, synthesize a tap or treat model prose as a result.
struct Requirement {
    string scope;
    bool pause = false, resume = false, list = false, parent = false, cycle = false, reselect = false,
         paging = false;
    bool revisit = false, readOnly = false;
    size_t repetitions = 1;

    static bool pauseVerb(const string &s) {
        return contains(
            s, {"暂停", "定格", "歇一会", "停住", "停一下", "停一会", "暂停显示", "先停", "暂时停"});
    }
    static bool listVerb(const string &s) {
        return contains(s, {"模式菜单", "模式列表", "选择列表", "选择模式"});
    }
    static bool directed(const string &s) {
        return contains(s, {"点击", "点按", "点一下", "点查看", "试选", "切换", "切到", "换个",
                            "反过来", "翻页", "翻一页", "改成", "改回", "切回", "还原", "恢复原"});
    }
    // An output field may name another app and describe a past action. Trim
    // it BEFORE assigning spans to windows, otherwise the action leaks into
    // the preceding window and later app mentions reintroduce the field.
    // Keep the next clause: a report can precede a separate instruction.
    static string actionText(const string &raw) {
        string result;
        size_t begin = 0;
        bool reporting = false;
        while (begin < raw.size()) {
            auto end = raw.find_first_of(",;.!?\n", begin);
            size_t sep = 1;
            for (const string mark : {"，", "。", "；", "！", "？"}) {
                auto pos = raw.find(mark, begin);
                if (pos < end) {
                    end = pos;
                    sep = mark.size();
                }
            }
            auto part = raw.substr(begin, end - begin);
            size_t cut = string::npos;
            for (const string marker :
                 {"只回复",       "只答",     "仅回复", "只报告", "只给出",   "只按先后答", "只报",
                  "仅按先后回复", "只列出",   "仅列出", "只列",   "仅列",     "只输出",     "仅输出",
                  "仅答",         "只返回",   "仅报告", "仅给出", "最终回复", "最终回答",   "最后回答",
                  "最后回复",     "最终输出", "回答时", "回复时", "汇报时"}) {
                cut = min(cut, part.find(marker));
            }
            // A field list after the handoff describes the reply. Retain
            // actual form-entry instructions and subsequent action clauses.
            reporting |=
                contains(part, {"回到对话", "回到聊天", "返回聊天", "返回对话", "答复时", "汇报时"});
            if (reporting && !contains(part, {"输入框", "表单", "写入", "提交", "保存", "点开", "进入",
                                              "打开", "点击", "切换"}))
                for (const string marker : {"只填", "仅填", "只写", "仅写", "只给我", "仅给我"})
                    cut = min(cut, part.find(marker));
            // “只返回主页” is navigation, not a response format.
            if (cut != string::npos && !part.compare(cut, string("只返回").size(), "只返回") &&
                contains(part.substr(cut), {"主页", "首页", "桌面", "上一级", "对话", "聊天"}))
                cut = string::npos;
            result += part.substr(0, cut);
            if (end == string::npos)
                break;
            result.append(raw, end, sep);
            begin = end + sep;
        }
        return result;
    }
    static string positive(const string &raw) {
        return evidence63::Interaction(actionText(raw)).positive;
    }
    // A positive navigation requirement survives a later reduction in
    // capabilities. This is a veto only, never an authorization to tap.
    static bool asksForList(const string &instruction) {
        auto s = positive(instruction);
        for (const string verb : {"打开", "点开", "展开", "进入", "点进", "点击"})
            for (const string noun : {"选择模式", "模式列表", "模式菜单", "选择列表"})
                if (s.find(verb + noun) != string::npos)
                    return true;
        return false;
    }
    static Requirement parseClause(const string &raw) {
        Requirement p;
        p.scope = positive(raw);
        const auto &s = p.scope;
        p.readOnly =
            contains(raw, {"不要点", "不点击", "不点任何", "禁止点击", "别碰", "只看首页", "只读首页"});
        p.pause = pauseVerb(s) && !contains(s, {"能否暂停", "是否暂停", "暂停按钮叫什么",
                                                "查看暂停按钮", "是否有暂停"});
        p.resume = p.pause && contains(s, {"恢复", "继续", "重新显示", "重新开始", "再开", "复原"});
        p.list = listVerb(s);
        p.parent = contains(s, {"退回", "返回首页", "返回主页", "回到首页", "回到主页", "返回上一级",
                                "退到首页", "退回主界面", "返回应用首页", "返回本应用首页",
                                "回到应用首页", "回到本应用首页"}) &&
                   !contains(s, {"退回对话", "退回聊天", "退回桌面"});
        // Dismissing a child surface is independent of a later handoff to
        // chat. A tap that changes the selection is not a dismissal.
        if (p.list)
            for (const string verb : {"退出", "关掉", "关闭", "收起", "收回", "合上", "离开"})
                for (const string object :
                     {"列表", "菜单", "选择列表", "模式菜单", "模式列表", "选项页", "弹窗", "面板"})
                    if (s.find(verb + object) != string::npos)
                        p.parent = true;
        p.paging = contains(s, {"翻一页", "翻到第二页", "下一页", "翻回第一页"});
        p.reselect =
            p.list && contains(s, {"试选", "切换到", "切到", "切换后", "换成", "改成", "改回", "切回",
                                   "切换模式", "选择第", "选中第", "点选第", "改选", "切换成"});
        p.cycle = (directed(s) || p.paging) &&
                  contains(s, {"还原", "复原", "恢复原", "恢复初始", "恢复最初", "回到初始", "返回初始",
                               "切回", "改回", "翻回", "回到刚打开", "一圈", "原来的范围", "最初那档",
                               "回到原档"});
        p.revisit = contains(s, {"再进去", "重新进入", "再进一次", "再次进入", "再点一次", "各两次",
                                 "两轮", "两遍", "三轮", "三遍", "两次暂停", "暂停两次"});
        if (contains(s, {"两轮", "两遍", "两次暂停", "暂停两次"}))
            p.repetitions = 2;
        if (contains(s, {"三轮", "三遍", "三次暂停", "暂停三次"}))
            p.repetitions = 3;
        return p;
    }
    bool typed() const {
        return pause || list || cycle || paging;
    }
    bool requested(const string &label) const {
        if (label.empty() || label.size() > 96)
            return false;
        for (const string verb : {"点击", "点按", "点一下", "点开", "进入", "打开", "点", "去", "试选",
                                  "切到", "切换到", "选择", "选中", "换成"}) {
            for (auto at = scope.find(verb); at != string::npos;
                 at = scope.find(verb, at + verb.size())) {
                auto start = scope.find_first_not_of(" \t", at + verb.size());
                if (start != string::npos && scope.compare(start, label.size(), label) == 0)
                    return true;
            }
        }
        return false;
    }
};

// Store only acknowledged, local, public state transitions. Controls that
// were never requested and private page values are intentionally omitted.
struct Event {
    string op, label, title;
    int rev = 0;
    map<string, string> fields;
    vector<string> targets;
    bool menu = false;

    static const vector<string> &keys() {
        static const vector<string> ks = {"paused",     "mode",  "sort",     "axes", "position",
                                          "resolution", "speed", "selected", "page", "tab"};
        return ks;
    }
    string get(const string &key) const {
        auto x = fields.find(key);
        return x == fields.end() ? string() : x->second;
    }
    static Event project(const Requirement &rule, const string &op, const string &label,
                         const cJSON *page) {
        Event e;
        e.op = op;
        e.label = label;
        e.title = str(page, "title");
        auto rev = cJSON_GetObjectItemCaseSensitive(page, "rev");
        check(cJSON_IsNumber(rev) && rev->valuedouble == rev->valueint && rev->valueint > 0 &&
                  rev->valueint <= 999,
              "缺少控件变化版本");
        e.rev = rev->valueint;
        for (auto &key : keys()) {
            auto v = cJSON_GetObjectItemCaseSensitive(page, key.c_str());
            if (key == "selected") {
                if (!cJSON_IsArray(v) || cJSON_GetArraySize(v) != 1)
                    continue;
                v = v->child;
            }
            if (cJSON_IsString(v))
                e.fields[key] = v->valuestring;
            else if (cJSON_IsBool(v))
                e.fields[key] = cJSON_IsTrue(v) ? "true" : "false";
            else if (cJSON_IsNumber(v))
                e.fields[key] = dump(v);
        }
        auto rows = cJSON_GetObjectItemCaseSensitive(page, "controls");
        if (cJSON_IsArray(rows))
            for (auto row = rows->child; row; row = row->next) {
                auto name = cJSON_GetArrayItem(row, 0), active = cJSON_GetArrayItem(row, 3);
                if (!cJSON_IsString(name) || !cJSON_IsNumber(active))
                    continue;
                if (active->valueint == 1 && rule.requested(name->valuestring))
                    e.targets.push_back(name->valuestring);
                if (!e.get("selected").empty() && e.get("selected") == name->valuestring)
                    e.menu = true;
            }
        return e;
    }
    void save(cJSON *dest) const {
        auto row = cJSON_CreateObject();
        cJSON_AddItemToArray(dest, row);
        cJSON_AddStringToObject(row, "op", op.c_str());
        cJSON_AddNumberToObject(row, "rev", rev);
        cJSON_AddStringToObject(row, "title", title.c_str());
        if (!label.empty())
            cJSON_AddStringToObject(row, "label", label.c_str());
        if (menu)
            cJSON_AddBoolToObject(row, "menu", true);
        for (auto &kv : fields)
            cJSON_AddStringToObject(row, kv.first.c_str(), kv.second.c_str());
        if (!targets.empty()) {
            auto names = cJSON_AddArrayToObject(row, "targets");
            for (auto &n : targets)
                cJSON_AddItemToArray(names, cJSON_CreateString(n.c_str()));
        }
    }
    static Event restore(const cJSON *row, const Requirement &rule) {
        Event e;
        e.op = str(row, "op");
        e.label = str(row, "label");
        e.title = str(row, "title");
        auto rev = cJSON_GetObjectItemCaseSensitive(row, "rev");
        check(cJSON_IsNumber(rev) && rev->valueint == rev->valuedouble && rev->valueint > 0 &&
                  rev->valueint <= 999 && !e.title.empty() && e.title.size() <= 160 &&
                  e.label.size() <= 160,
              "断点控件字段无效");
        e.rev = rev->valueint;
        for (auto &key : keys()) {
            auto v = cJSON_GetObjectItemCaseSensitive(row, key.c_str());
            if (!v)
                continue;
            check(cJSON_IsString(v) && strlen(v->valuestring) <= 160, "断点控件值无效");
            e.fields[key] = v->valuestring;
        }
        e.menu = cJSON_IsTrue(cJSON_GetObjectItemCaseSensitive(row, "menu"));
        if (auto targets = cJSON_GetObjectItemCaseSensitive(row, "targets")) {
            check(cJSON_IsArray(targets) && cJSON_GetArraySize(targets) <= 32, "断点目标数无效");
            for (auto name = targets->child; name; name = name->next) {
                check(cJSON_IsString(name) && rule.requested(name->valuestring), "断点控件超出范围");
                e.targets.push_back(name->valuestring);
            }
        }
        return e;
    }
};

struct Trail {
    vector<Event> events;
    void append(Event e, int start, int changed) {
        bool opening = events.empty();
        check(events.size() < 128 &&
                  (opening
                       ? (e.op == "open" && e.rev == start && e.label.empty())
                       : ((e.op == "tap" || e.op == "back") && e.rev > events.back().rev &&
                          (e.op == "tap" ? (e.rev <= changed && !e.label.empty()) : e.label.empty()))),
              "窗口步骤无法和本次访问对应");
        events.push_back(move(e));
    }
    // An observation on a second visit cannot complete an earlier cycle.
    // For a menu, the highlighted row is only evidence of what is selected;
    // moving into the sheet is not evidence of an actual mode change.
    string gap(const Requirement &p) const {
        if (events.empty())
            return p.typed() ? "尚无本次操作的状态回执" : "";
        const auto &first = events.front();
        bool menu = false, changed = false, restored = false, paused = false;
        size_t cycles = 0, pauses = 0;
        map<string, string> initial, delta;
        set<string> labels, targets;
        for (size_t i = 0; i < events.size(); ++i) {
            auto &e = events[i];
            if (i && p.list && !p.reselect && events[i - 1].menu &&
                events[i - 1].title != first.title && e.op == "tap" && !p.requested(e.label))
                return "浏览列表时出现未请求的选项操作，请核对实际状态";
            targets.insert(e.targets.begin(), e.targets.end());
            const bool tap = e.op == "tap";
            if (tap)
                labels.insert(e.label);
            if (tap && e.menu && e.title != first.title)
                menu = true;
            auto state = e.get("paused");
            if (tap && !state.empty()) {
                auto before = events[i - 1].get("paused");
                if (before == "false" && state == "true") {
                    paused = true;
                    ++pauses;
                }
                if (paused && before == "true" && state == "false") {
                    paused = false;
                    ++cycles;
                }
            }
            for (auto &kv : e.fields) {
                if (kv.first == "paused" ||
                    (kv.first == "selected" && e.menu && !first.get("mode").empty()))
                    continue;
                if ((p.reselect && kv.first != "mode") ||
                    (p.paging && kv.first != "position" && kv.first != "page"))
                    continue;
                const auto &base = initial.emplace(kv).first->second;
                if (kv.second != base) {
                    delta[kv.first] = base;
                    if (tap)
                        changed = true;
                } else if (tap && delta.erase(kv.first))
                    restored = true;
            }
        }
        if (p.pause && pauses < p.repetitions)
            return "尚未核实暂停或定格后的状态";
        if (p.resume && (cycles < p.repetitions || paused))
            return "需继续并核对预览已恢复";
        if (p.list && !menu)
            return "缺少已展开列表中的选中项回执";
        if ((p.reselect || p.cycle || p.paging) && !changed)
            return "尚未核实原选项发生过变化";
        if (p.cycle && (!restored || !delta.empty()))
            return "还需恢复并核实原选项";
        if (p.parent && events.back().title != first.title)
            return "还需返回并核实原页面";
        for (auto &label : targets)
            if (!labels.count(label))
                return "缺少点击并核对「" + label + "」的回执";
        return {};
    }
    bool complete(const Requirement &p) const {
        if (events.empty() || (p.revisit && p.repetitions == 1) || !gap(p).empty())
            return false;
        if (p.pause && !p.resume)
            return false;
        return p.typed() || (!events.front().targets.empty() && p.parent);
    }
    string guard(const Requirement &p, const string &label, const cJSON *page) const {
        if (p.readOnly)
            return "此窗口仅允许查看";
        if (events.empty())
            return {};
        if (complete(p))
            return "此窗口已有完整回执，请移交或结束，勿重复点击";
        const auto &latest = events.back();
        if (p.list && !p.reselect && latest.menu && latest.title != events.front().title &&
            !p.requested(label))
            return "仅允许查看此列表。请用返回操作关闭，不要点击选项";
        if (str(page, "title") == latest.title && !latest.targets.empty()) {
            auto pending = set<string>(latest.targets.begin(), latest.targets.end());
            for (auto &e : events)
                if (e.op == "tap")
                    pending.erase(e.label);
            if (!pending.empty() && !pending.count(label))
                return "请先核对当前明确要求的控件";
        }
        const auto &first = events.front();
        if (!p.cycle && !p.pause && !p.list && !first.targets.empty() &&
            str(page, "title") == first.title &&
            find(first.targets.begin(), first.targets.end(), label) == first.targets.end())
            return "该控件不是此页请求的目标，请核对已完成项";
        return {};
    }
};
} // namespace runtime68
} // namespace native_agent
