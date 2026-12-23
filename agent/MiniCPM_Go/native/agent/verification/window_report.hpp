#pragma once
#include "../tools/navigation.hpp"

// An answer can select data from authenticated calls in the current journal.
// The selection has no ability to schedule an action or grant a permission.
namespace native_agent {
namespace runtime64 {
namespace report68 {

inline bool windowTool(const string &name) {
    return name == "tap_control" || name == "open_app" || name == "read_screen" ||
           name == "return_home" || name == "screen_back";
}

struct Frame {
    string app, title, pressed, appeared, wire;
    map<string, string> values;
    vector<string> visible, enabled;
    int revision = 0;
    bool tap = false, optionGroup = false;
    string value(const string &key) const {
        auto it = values.find(key);
        return it == values.end() ? string{} : it->second;
    }
    static bool label(const string &s) {
        return !s.empty() && s.size() <= 128 && s.find_first_of("\r\n\t") == string::npos;
    }
    void read(const string &text) {
        auto page = parse(text);
        app = str(page.get(), "app");
        title = str(page.get(), "title");
        auto rev = cJSON_GetObjectItemCaseSensitive(page.get(), "rev");
        check(label(app) && label(title) && cJSON_IsNumber(rev) && rev->valueint > 0 &&
                  rev->valueint <= 999 && rev->valuedouble == rev->valueint,
              "缺少窗口版本");
        revision = rev->valueint;
        wire = text;
        // Do not copy image, local readings, coordinates or additional fields.
        for (auto key : {"mode", "axes", "speed", "resolution", "sort", "position", "tab", "page",
                         "selected", "paused"}) {
            auto v = cJSON_GetObjectItemCaseSensitive(page.get(), key);
            if (!v)
                continue;
            if (cJSON_IsArray(v) && string(key) == "selected") {
                if (cJSON_GetArraySize(v) == 0)
                    continue;
                check(cJSON_GetArraySize(v) == 1, "多个选中项");
                v = v->child;
            }
            if (string(key) == "paused")
                check(cJSON_IsBool(v), "状态不明确");
            check(cJSON_IsString(v) || cJSON_IsNumber(v) || cJSON_IsBool(v), "字段不明确");
            auto val = cJSON_IsString(v) ? string(v->valuestring) : dump(v);
            check(label(val), "字段不完整");
            values[key] = move(val);
        }
        auto controls = nav53::nodes(text);
        set<string> buttons;
        for (auto b = cJSON_GetObjectItemCaseSensitive(page.get(), "buttons")->child; b; b = b->next)
            check(cJSON_IsString(b) && buttons.insert(b->valuestring).second, "按钮不明确");
        stable_sort(controls.begin(), controls.end(),
                    [](const auto &a, const auto &b) { return a.y != b.y ? a.y < b.y : a.x < b.x; });
        const string selected = value("selected");
        set<string> distinct;
        set<pair<int, int>> positions;
        for (const auto &c : controls) {
            check(label(c.label) && distinct.insert(c.label).second, "控件不明确");
            if (c.x >= 0)
                check(positions.emplace(c.x, c.y).second, "控件位置不明确");
            if (buttons.count(c.label))
                visible.push_back(c.label);
            if (c.enabled)
                enabled.push_back(c.label);
        }
        check(visible.size() == buttons.size(), "缺少可见控件");
        // A single-choice list carries the selected row as a visible but
        // disabled control. Disabled arrows or hidden controls are not options.
        optionGroup = !selected.empty() && buttons.count(selected) &&
                      visible.size() == controls.size() && enabled.size() + 1 == visible.size() &&
                      positions.size() == controls.size() &&
                      find(enabled.begin(), enabled.end(), selected) == enabled.end();
    }

    // A snapshot contains only public state. The previous click and the
    // button it revealed are events, not properties of this snapshot.
    Json stateFields() const {
        auto state = obj();
        add(state, "title", title);
        cJSON_AddNumberToObject(state.get(), "rev", revision);
        for (const auto &kv : values) {
            if (kv.first == "paused")
                cJSON_AddBoolToObject(state.get(), "paused", kv.second == "true");
            else
                add(state, kv.first, kv.second);
        }
        return state;
    }
    void present(Json &item) const {
        auto after = stateFields();
        add(after, "app", app);
        if (!pressed.empty())
            add(item, "pressed", pressed);
        if (!appeared.empty())
            add(after, "appeared", appeared);
        auto list = cJSON_AddArrayToObject(after.get(), "visible");
        for (const auto &word : visible)
            cJSON_AddItemToArray(list, cJSON_CreateString(word.c_str()));
        // Both ranks include the selected option. Never infer a position
        // from unordered buttons, hidden controls or an ambiguous list.
        if (optionGroup) {
            int size = static_cast<int>(visible.size());
            cJSON_AddNumberToObject(after.get(), "option_count", size);
            auto rows = cJSON_AddArrayToObject(after.get(), "rows");
            for (int i = 0; i < size; ++i) {
                auto row = obj();
                cJSON_AddNumberToObject(row.get(), "正", i + 1);
                cJSON_AddNumberToObject(row.get(), "倒", size - i);
                add(row, "名称", visible[i]);
                cJSON_AddItemToArray(rows, row.release());
            }
        }
        add(item, "after", move(after));
    }
};

using Visit = vector<Frame>;
// Project a small, typed delta into the tool message, so it survives a
// handoff without treating the old viewport as a set of current actions.
// A page switch is a new baseline, never a change in a shared setting.
inline Json delta(const string &op, const string &before, const string &after) {
    if (!windowTool(op) || before.empty() || after.empty())
        return own(nullptr);
    try {
        Frame a, b;
        a.read(before);
        b.read(after);
        auto out = obj();
        add(out, "from", a.app);
        add(out, "to", b.app);
        if (op == "open_app") {
            add(out, "kind", "new_visit");
            add(out, "previous_page", a.title);
            add(out, "current_page", b.title);
        } else {
            if (a.app != b.app || b.revision <= a.revision)
                return own(nullptr);
            add(out, "kind", a.title == b.title ? "refresh" : "page");
            if (a.title != b.title) {
                add(out, "previous_page", a.title);
                add(out, "current_page", b.title);
            }
            for (const auto &kv : a.values) {
                auto current = b.values.find(kv.first);
                if (current == b.values.end() || current->second == kv.second)
                    continue;
                auto change = obj();
                add(change, "before", kv.second);
                add(change, "after", current->second);
                add(out, kv.first.c_str(), move(change));
            }
            auto difference = [&](const char *key, const auto &x, const auto &y) {
                auto list = own(cJSON_CreateArray());
                for (const auto &s : x) {
                    if (find(y.begin(), y.end(), s) != y.end())
                        continue;
                    if (cJSON_GetArraySize(list.get()) >= 4) {
                        if (!cJSON_GetObjectItemCaseSensitive(out.get(), "partial"))
                            cJSON_AddBoolToObject(out.get(), "partial", true);
                        break;
                    }
                    cJSON_AddItemToArray(list.get(), cJSON_CreateString(s.c_str()));
                }
                if (list->child)
                    add(out, key, move(list));
            };
            difference("appeared", b.visible, a.visible);
            difference("disappeared", a.visible, b.visible);
        }
        if (pack(out).size() <= 900)
            return out;
    } catch (const invalid_argument &) {
        // An optional projection can be absent. It must never cause a
        // post-dispatch exception which a caller could mistake for a retry.
    }
    return own(nullptr);
}
struct Journal {
    vector<Visit> visits;
    bool closed = true, exact = true;
    int taps = 0;
    void record(const string &name, const string &args, const string &text, Json &item) {
        if (text == "home") {
            check(!closed && (name == "return_home" || name == "screen_back"), "退出回执不明确");
            cJSON_AddNumberToObject(item.get(), "visit", static_cast<int>(visits.size()));
            closed = true;
            add(item, "after", "home");
            return;
        }
        Frame frame;
        frame.read(text);
        if (name == "open_app") {
            check(str(parse(args).get(), "app") == frame.app, "窗口应用不符");
            visits.emplace_back();
            taps = 0;
            closed = false;
        } else {
            check(!closed && !visits.empty() && !visits.back().empty() && name != "return_home",
                  "缺少前一页");
            auto &prev = visits.back().back();
            check(frame.app == prev.app && frame.revision >= prev.revision, "页面回执已失效");
            if (name == "read_screen") {
                cJSON_AddNumberToObject(item.get(), "visit", static_cast<int>(visits.size()));
                frame.present(item);
                if (frame.values != prev.values || frame.visible != prev.visible ||
                    frame.title != prev.title || frame.enabled != prev.enabled ||
                    frame.optionGroup != prev.optionGroup) {
                    // A refreshed page is the baseline for a future tap.
                    // Never combine the old labels with the new wire data.
                    exact = false;
                    visits.back().push_back(move(frame));
                    return;
                }
                prev.revision = frame.revision;
                prev.wire = move(frame.wire);
                return;
            }
            check(frame.revision > prev.revision, "缺少新版本");
            if (name == "tap_control") {
                // Resolve against the *prior* verified page. Never quote
                // unverified model arguments as if they were button names.
                frame.pressed = nav53::resolve(prev.wire, str(parse(args).get(), "label"));
                frame.tap = true;
                cJSON_AddNumberToObject(item.get(), "tap", ++taps);
                add(item, "before", prev.stateFields());
                // A pressed label belongs to the previous frame. Only one
                // newly visible control can justify a singular result label.
                for (const auto &s : frame.visible) {
                    if (find(prev.visible.begin(), prev.visible.end(), s) != prev.visible.end())
                        continue;
                    if (!frame.appeared.empty()) {
                        frame.appeared.clear();
                        break;
                    }
                    frame.appeared = s;
                }
            }
        }
        cJSON_AddNumberToObject(item.get(), "visit", static_cast<int>(visits.size()));
        frame.present(item);
        visits.back().push_back(move(frame));
    }
};

// A read-only reduction over comparable visits, never an answer template.
// Include disabled selected rows. A refresh, missing list, pagination or
// second distinct list makes a visit-level statistic ambiguous.
inline string listSummary(const Journal &history) {
    const auto &visits = history.visits;
    if (!history.exact || visits.size() < 2 || visits.size() > 12)
        return {};
    vector<size_t> sizes;
    size_t total = 0;
    for (const auto &visit : visits) {
        if (visit.empty() || visit.front().title.empty())
            return {};
        const Frame *list = nullptr;
        for (const auto &frame : visit) {
            if (!frame.optionGroup)
                continue;
            if (list || frame.visible.empty() || !frame.value("page").empty() ||
                !frame.value("position").empty())
                return {};
            list = &frame;
        }
        if (!list)
            return {};
        sizes.push_back(list->visible.size());
        total += sizes.back();
    }
    auto data = obj();
    auto entries = cJSON_AddArrayToObject(data.get(), "visits");
    const auto bounds = minmax_element(sizes.begin(), sizes.end());
    for (size_t i = 0; i < sizes.size(); ++i) {
        auto item = obj();
        cJSON_AddNumberToObject(item.get(), "visit", i + 1);
        add(item, "title", visits[i].front().title);
        cJSON_AddNumberToObject(item.get(), "count", sizes[i]);
        if (sizes[i] == *bounds.first)
            cJSON_AddBoolToObject(item.get(), "min", true);
        if (sizes[i] == *bounds.second)
            cJSON_AddBoolToObject(item.get(), "max", true);
        cJSON_AddItemToArray(entries, item.release());
    }
    cJSON_AddNumberToObject(data.get(), "sum", total);
    cJSON_AddNumberToObject(data.get(), "range", *bounds.second - *bounds.first);
    auto summary = pack(data);
    return summary.size() <= 1200 ? summary : string{};
}

inline string join(const vector<string> &values) {
    string out;
    for (const auto &s : values) {
        if (s.empty() || s.find("、") != string::npos)
            return {};
        if (!out.empty())
            out += "、";
        out += s;
    }
    return out.size() <= 1200 ? out : string{};
}

// The event and the observation are different facts. "Pressed" resolves
// against the prior frame. A resulting label must have appeared in the new
// frame. Do not infer it from the next tap (the user may stop or navigate).
struct Timing {
    bool before = false, after = false;
    explicit Timing(const string &s) {
        before = contains(s, {"点击前", "操作前", "点按前", "按下前", "切换前",     "按下的",
                              "按过的", "按了的", "点过的", "点了的", "点击的按钮", "点击的控件",
                              "点按的", "所按",   "所点",   "点击了", "按了哪些",   "点了哪些",
                              "被点",   "被按下", "按下了"});
        after = contains(s, {"点击后", "操作后", "点按后", "按下后", "切换后", "出现", "变成", "变为",
                             "变到", "新显示", "新按钮", "新的按钮", "新控件", "完成后", "动作后",
                             "点完", "点后", "按完", "按后"});
        if (contains(s, {"点击前后", "操作前后", "按下前后", "点按前后", "切换前后"}))
            before = after = true;
    }
    bool valid(const string &s) const {
        return !(before && after &&
                 !contains(s, {"前后", "前和", "和操作后", "和点击后", "和按下后", "及操作后",
                               "及点击后", "及按下后"}));
    }
};

// A stated number constrains the answer, never the actions. Check the
// entire adjacent numeral so that e.g. 十二 cannot be mistaken for 二.
inline bool matchesCount(const string &s, const string &unit, size_t count) {
    static const char *digits[] = {"", "一", "二", "三", "四", "五", "六", "七", "八", "九"};
    for (auto pos = s.find(unit); pos != string::npos; pos = s.find(unit, pos + unit.size())) {
        auto prefix = trim(s.substr(0, pos));
        auto p = prefix.size();
        while (p) {
            if (prefix[p - 1] >= '0' && prefix[p - 1] <= '9') {
                --p;
                continue;
            }
            if (p < 3 || !contains(prefix.substr(p - 3, 3), {"零", "一", "二", "两", "三", "四", "五",
                                                             "六", "七", "八", "九", "十", "百"}))
                break;
            p -= 3;
        }
        if (p == prefix.size())
            continue;
        auto n = prefix.substr(p);
        if (n == "一" && p >= 3 && prefix.substr(p - 3, 3) == "每")
            continue;
        if (n == to_string(count) || (count == 2 && n == "两"))
            continue;
        if (!count || count >= 100)
            return false;
        auto chinese = count < 10
                           ? string(digits[count])
                           : string(count < 20 ? "" : digits[count / 10]) + "十" + digits[count % 10];
        if (n != chinese)
            return false;
    }
    return true;
}

inline bool inCorner(const Frame &frame, const string &label, const string &spec) {
    bool top = contains(spec, {"右上角", "左上角"}), bottom = contains(spec, {"右下角", "左下角"});
    if (!top && !bottom)
        return true;
    bool right = contains(spec, {"右上角", "右下角"}), left = contains(spec, {"左上角", "左下角"});
    if (top == bottom || right == left)
        return false;
    for (auto &node : nav53::nodes(frame.wire))
        if (node.label == label)
            return node.x >= 0 && node.y >= 0 && (right ? node.x >= 320 : node.x < 320) &&
                   (top ? node.y < 240 : node.y >= 240);
    return false;
}

inline string buttonLabels(const Journal &history, const string &spec, const string &prefix,
                           const string &actionsText = {}) {
    bool title = contains(spec, {"标题"});
    bool paused = contains(spec, {"暂停", "定格"});
    bool resumed = contains(spec, {"恢复后", "恢复时", "恢复预览后", "恢复显示后", "恢复运行后"});
    if (!paused && !resumed && contains(spec, {"恢复按钮", "恢复预览的按钮"}))
        paused = true;
    bool each = contains(
        spec, {"每次", "各次", "依次", "历次", "先后", "逐次", "两次", "操作顺序", "点击顺序"});
    if (contains(spec, {"暂停前", "定格前", "恢复前", "初始", "原始", "最多", "几个",
                        "多少",   "数量",   "第一",   "第二", "最后", "当前", "选中",
                        "编号",   "位置",   "颜色",   "没有", "没按", "未按", "未点击"}))
        return {};
    if (title &&
        (history.visits.size() != 1 || spec.find("标题") > min(spec.find("按钮"), spec.find("控件"))))
        return {};
    Timing timing(spec);
    // A coordinated pair of action names scopes both transitions. A
    // purpose clause such as "暂停时用于恢复的按钮" only scopes the first.
    if (paused && contains(spec, {"、恢复", "和恢复", "再恢复", "与恢复", "及恢复", "后恢复", "并恢复",
                                  "然后恢复"}))
        resumed = true;
    if (!timing.before && !timing.after) {
        if (paused || resumed)
            timing.after = true;
        else if (contains(prefix, {"每次", "逐次", "先后", "操作后", "按下后", "点击后"}))
            timing = Timing(prefix);
    }
    if ((!timing.before && !timing.after) || !timing.valid(spec))
        return {};
    if (paused && resumed && spec.find("恢复") < min(spec.find("暂停"), spec.find("定格")))
        return {};
    vector<string> fields;
    size_t actions = 0, labels = 0;
    for (auto &v : history.visits) {
        if (title)
            fields.push_back(v.front().title);
        int n = 0, stops = 0, starts = 0;
        const auto previous = fields.size();
        // A preparatory navigation can expose a toggle for the first
        // time. Only project its subsequent state changes when the user
        // explicitly scoped the report to that cycle. Never take a suffix
        // merely because its length fits.
        bool cycle = !paused && !resumed && contains(actionsText, {"暂停", "定格"}) &&
                     contains(actionsText, {"恢复", "继续"}) &&
                     !contains(spec, {"所有", "全部", "包括", "每次", "每一步"});
        for (size_t i = 1; i < v.size(); ++i) {
            auto &post = v[i];
            if (!post.tap)
                continue;
            if (paused || resumed || cycle) {
                auto old = v[i - 1].value("paused"), now = post.value("paused");
                if (old.empty() || now.empty() || old == now)
                    continue;
                if (now == "true") {
                    if (!paused && !cycle)
                        continue;
                    ++stops;
                } else {
                    if (!resumed && !cycle)
                        continue;
                    ++starts;
                }
            }
            if (timing.before) {
                if (!inCorner(v[i - 1], post.pressed, spec))
                    return {};
                fields.push_back(post.pressed);
            }
            if (timing.after) {
                if (post.appeared.empty() || !inCorner(post, post.appeared, spec))
                    return {};
                fields.push_back(post.appeared);
            }
            ++n;
        }
        if (!n || (paused && !stops) || (resumed && !starts) || (cycle && (!stops || stops != starts)))
            return {};
        actions += n;
        labels += fields.size() - previous;
        if (!each && (stops > 1 || starts > 1))
            return {};
        if (!each && !paused && !resumed && n > 1 &&
            !contains(prefix + spec,
                      {"顺序", "依次", "每次", "先后", "分别", "两次", "所有", "哪些", "逐次"}))
            return {};
    }
    if (!matchesCount(spec, "次", actions) || !matchesCount(spec, "个时刻", actions))
        return {};
    for (auto noun : {"个按钮", "个控件", "个按键", "项"})
        if (!matchesCount(spec, noun, labels))
            return {};
    return join(fields);
}

// One-based indexes, with -1 representing the last visible row. Consume
// selectors in the requested order. A range or an unknown ordinal is not
// silently reduced to the first index we happened to understand.
inline bool indexes(const string &spec, vector<int> &found) {
    static const char *digits[] = {"", "一", "二", "三", "四", "五", "六", "七", "八", "九"};
    if (contains(spec,
                 {"倒着", "从下", "倒第", "至", "之间", "范围内", "相邻", "连续", "前几", "到第"}))
        return false;
    for (size_t i = 0; i < spec.size();) {
        auto match = [&](const string &token) { return !spec.compare(i, token.size(), token); };
        string token;
        for (const string s :
             {"最后一项", "最后一个选项", "最后一个模式", "最后一行", "最后一个", "最末一项",
              "最后一条", "末项", "末尾一项", "首项", "第一行", "首尾", "首末"}) {
            if (!match(s))
                continue;
            if (s == "首尾" || s == "首末") {
                found.push_back(1);
                found.push_back(-1);
            } else
                found.push_back(s == "首项" || s == "第一行" ? 1 : -1);
            token = s;
            break;
        }
        if (!token.empty()) {
            i += token.size();
            continue;
        }
        bool reversed = match("倒数");
        if (reversed)
            i += string("倒数").size();
        if (!match("第")) {
            if (reversed)
                return false;
            ++i;
            continue;
        }
        i += string("第").size();
        int value = 0;
        for (int n = 64; n >= 1; --n) {
            string cn =
                n < 10 ? digits[n] : string(n < 20 ? "" : digits[n / 10]) + "十" + digits[n % 10];
            if (match(cn))
                token = cn;
            else if (match(to_string(n)))
                token = to_string(n);
            else
                continue;
            value = n;
            break;
        }
        if (!value)
            return false;
        i += token.size();
        if (!match("项") && !match("行") && !match("条") && !match("个选项") && !match("个模式") &&
            !match("个、") && !match("个和") && !match("个及") && !match("个与") && !match("、") &&
            !match("和") && !match("及") && !match("与"))
            return false;
        found.push_back(reversed ? -value : value);
    }
    return true;
}
inline string options(const Journal &history, const string &spec, const string &goal) {
    bool total = contains(spec, {"合计", "总和", "加起来", "之和", "相加", "一共", "总共"}) ||
                 contains(goal, {"个数相加", "数量相加", "项数相加", "个数之和", "数量之和", "项数之和",
                                 "合计数"});
    bool count =
        total || contains(spec, {"数量", "总数", "个数", "项数", "几项", "总项", "多少项", "多少个"});
    bool current = contains(spec, {"选中", "已选", "当前模式", "当前项"});
    bool all =
        contains(spec, {"每个", "各自", "分别", "各列表", "各窗口", "各项", "每张", "各个", "每份"});
    vector<int> order;
    if (!indexes(spec, order) || int(count) + int(current) + int(!order.empty()) != 1 ||
        contains(spec, {"可点", "可选",         "能选",         "不含",        "排除", "除去", "剩余",
                        "未选", "差值",         "相差",         "次序号",      "编号", "标题", "按钮",
                        "颜色", "位置",         "第一站",       "第二站",      "最大", "最小", "平均",
                        "哪些", "最后一个窗口", "最后一个应用", "最后一个列表"}))
        return {};
    if (count && !contains(goal, {"模式", "选项", "列表"}))
        return {};
    if (!order.empty() && history.visits.size() > 1 && !all)
        return {};
    if (total && all && contains(spec, {"分别", "以及", "另外", "再", "和合计"}))
        return {};
    if (count && history.visits.size() > 1 && !all && !total && contains(spec, {"总数", "总项"})) {
        if (!contains(spec, {"所有", "共", "总计", "合并", "全部", "列表的选项总数"}))
            return {};
        total = true;
    }
    vector<string> fields;
    size_t sum = 0;
    for (auto &v : history.visits) {
        // A verified singleton selection can also be visible alongside
        // unrelated controls. Their presence precludes a count, not a read.
        if (current) {
            string selected;
            for (auto &f : v) {
                auto value = f.value("selected");
                if (value.empty())
                    continue;
                if ((!selected.empty() && selected != value) ||
                    find(f.visible.begin(), f.visible.end(), value) == f.visible.end())
                    return {};
                selected = value;
            }
            if (selected.empty())
                return {};
            fields.push_back(selected);
            continue;
        }
        const Frame *list = nullptr;
        for (auto &f : v)
            if (f.optionGroup) {
                if (list)
                    return {};
                list = &f;
            }
        if (!list || list->visible.empty())
            return {};
        if (count) {
            sum += list->visible.size();
            fields.push_back(to_string(list->visible.size()));
        } else
            for (auto index : order) {
                const auto n = static_cast<int>(list->visible.size());
                if (!index || index > n || index < -n)
                    return {};
                fields.push_back(list->visible[index < 0 ? n + index : index - 1]);
            }
    }
    return total && count ? to_string(sum) : join(fields);
}

// A sequence belongs to one stable channel across all visits. A switch
// into a menu is not a choice; a confirmed choice changes the selected
// entry, or returns from that entry's list with the new value displayed.
inline string sequence(const Journal &history, const string &spec, const string &goal,
                       const string &prefix) {
    if (contains(spec, {"最大", "最小", "除了", "最终", "原始", "初始", "之前", "第", "最后", "标题",
                        "名称和", "数量", "总和", "几个", "几项", "总数", "合计", "编号", "差值"}))
        return {};
    Timing timing(spec);
    if (!timing.before && !timing.after && contains(prefix, {"按每次", "每次点击", "逐次", "依次"}))
        timing = Timing(prefix);
    if (!timing.valid(prefix + spec))
        return {};
    if (!timing.before && !timing.after)
        timing.after = true;
    const bool selected = contains(spec, {"选中", "已选", "所选", "选项", "选定", "选择的"});
    vector<string> fields;
    string channel;
    for (auto &v : history.visits) {
        size_t start = fields.size();
        for (size_t i = 1; i < v.size(); ++i) {
            const auto &a = v[i - 1];
            const auto &b = v[i];
            if (!b.tap)
                continue;
            if (!a.optionGroup && b.optionGroup && a.value("selected").empty() &&
                (selected || a.value("mode") == b.value("selected")))
                continue;
            size_t prior = fields.size();
            for (const string key : {"axes", "sort", "selected", "resolution", "speed", "mode"}) {
                if (selected && key != "selected")
                    continue;
                auto before = a.value(key), after = b.value(key);
                if (key == "selected" && a.optionGroup && after.empty() && b.value("mode") == b.pressed)
                    after = b.value("mode");
                if (before.empty() || after.empty() || before == after)
                    continue;
                if (!channel.empty() && channel != key)
                    return {};
                channel = key;
                if (timing.before)
                    fields.push_back(before);
                if (timing.after)
                    fields.push_back(after);
            }
            if (fields.size() != prior + int(timing.before) + int(timing.after))
                return {};
        }
        if (start == fields.size())
            return {};
    }
    if ((channel == "axes" && !contains(goal, {"坐标", "轴"})) ||
        (channel == "speed" && !contains(goal, {"速度", "档", "快慢"})) ||
        (channel == "resolution" && !contains(goal, {"尺寸", "分辨率"})) ||
        (channel == "sort" && !contains(goal, {"排序", "优先"})) ||
        ((channel == "mode" || channel == "selected") &&
         !contains(goal, {"选项", "模式", "选中", "选择", "范围", "所选", "选定"})))
        return {};
    return join(fields);
}

// Bind a field to an observed visit, never an app mentioned in a prompt.
// The selector consumes only a visit unit. "第 N 项" remains a row index.
struct Reference {
    size_t begin, end, visit;
};
inline vector<Reference> references(const string &spec, size_t size) {
    vector<Reference> refs;
    const char *numerals[] = {"", "一", "二", "三", "四", "五", "六", "七", "八", "九", "十"};
    for (size_t p = 0; p < spec.size(); ++p) {
        auto at = [&](size_t i, const string &token) { return !spec.compare(i, token.size(), token); };
        size_t q = p, n = 0;
        if (at(p, "第")) {
            q += string("第").size();
            while (q < spec.size() && spec[q] >= '0' && spec[q] <= '9') {
                if (n > 1000)
                    return {{0, 0, 0}};
                n = n * 10 + spec[q++] - '0';
            }
            if (!n)
                for (size_t k = 1; k <= 10; ++k)
                    if (at(q, numerals[k])) {
                        n = k;
                        q += strlen(numerals[k]);
                        break;
                    }
        } else if (at(p, "最后")) {
            n = size;
            q += string("最后").size();
        } else if (at(p, "前者") || at(p, "后者")) {
            if (size != 2)
                return {{0, 0, 0}};
            n = at(p, "前者") ? 1 : 2;
            q += string("前者").size();
            refs.push_back({p, q, n});
            p = q - 1;
            continue;
        } else
            continue;
        if (!n)
            continue;
        bool classifier = at(q, "个");
        if (classifier)
            q += string("个").size();
        bool matched = false;
        for (const string unit : {"窗口", "列表", "应用", "站", "处", "页面", "界面", "次访问",
                                  "张列表", "套列表", "程序"}) {
            if (at(q, unit)) {
                matched = true;
                q += unit.size();
                break;
            }
        }
        if (!matched && classifier && size > 1) {
            for (const string token :
                 {"的", "当前", "选中", "按钮", "标题", "暂停", "恢复", "定格", "按下"})
                if (at(q, token)) {
                    matched = true;
                    break;
                }
        }
        if (matched) {
            refs.push_back({p, q, n});
            p = q - 1;
        }
    }
    return refs;
}

inline string valueAt(const Visit &visit, const string &field) {
    if (contains(field, {"窗口名", "应用名", "总页", "个数相加", "初始和", "切换前后", "当前和", "大小",
                         "时长", "时间", "编号", "从下"}))
        return {};
    bool title = contains(field, {"标题"});
    bool buttons = contains(field, {"按钮", "控件", "按键"});
    bool optionsRequested =
        contains(field, {"选中", "已选", "第", "数量", "总数", "项数", "个数", "当前项", "末项",
                         "最后一项", "首项", "总项", "几项", "当前模式", "多少项"});
    if (int(title) + int(buttons) + int(optionsRequested) != 1)
        return {};
    if (title) {
        for (auto &f : visit)
            if (f.title != visit.front().title)
                return {};
        return visit.front().title;
    }
    Journal local;
    local.visits.push_back(visit);
    if (buttons)
        return buttonLabels(local, field, {});
    if (contains(field, {"每次", "每步", "逐次"}))
        return sequence(local, field, field, {});
    return options(local, field, "列表" + field);
}

inline string indexed(const Journal &history, const string &spec, const vector<Reference> &refs) {
    const auto intro = spec.substr(0, refs.front().begin);
    if (contains(intro, {"选中", "第", "按钮", "数量", "标题", "总数", "末项", "总和", "当前", "最后"}))
        return {};
    if (contains(spec, {"之和", "相加", "相似", "相反", "共同", "总和", "合计", "加起来", "再按",
                        "排列", "依大小"}))
        return {};
    vector<string> fields;
    for (size_t i = 0; i < refs.size(); ++i) {
        auto &r = refs[i];
        if (!r.visit || r.visit > history.visits.size())
            return {};
        const auto end = i + 1 < refs.size() ? refs[i + 1].begin : spec.size();
        auto component = spec.substr(r.end, end - r.end);
        auto value = valueAt(history.visits[r.visit - 1], component);
        if (value.empty())
            return {};
        fields.push_back(value);
    }
    string out;
    for (auto &value : fields) {
        if (!out.empty())
            out += "、";
        out += value;
    }
    return out.size() <= 1200 ? out : string{};
}

inline string project(const Journal &history, const string &goal, bool branchVerified) {
    if (!history.exact || history.visits.empty())
        return {};
    for (auto &v : history.visits)
        if (v.empty())
            return {};
    size_t at = string::npos;
    for (const string verb : {"回复", "回答", "报告", "给出", "列出", "告诉我", "说出", "只写出",
                              "仅写出", "只答", "仅答", "只给我", "仅给我", "输出", "返回文字"}) {
        auto p = goal.rfind(verb);
        if (p != string::npos && (at == string::npos || at < p))
            at = p;
    }
    // A trailing qualifier like "重复也写出" must not supersede an
    // earlier explicit output instruction.
    if (at == string::npos)
        at = goal.find("写出");
    if (at == string::npos || contains(goal, {"举例", "翻译", "引用", "复述", "原样回复"}))
        return {};
    const auto conditional = [](const string &s) {
        return contains(s, {"否则", "如果", "若是", "假如", "除非", "条件", "若", "要是"});
    };
    if (conditional(goal) && (!branchVerified || conditional(goal.substr(at))))
        return {};
    auto spec = goal.substr(at);
    auto prefix = goal.substr(at > 54 ? at - 54 : 0, at > 54 ? 54 : at);
    if ((!contains(prefix, {"只", "仅", "按每次", "按先后", "按顺序"}) && spec.find("只") != 0 &&
         spec.find("仅") != 0) ||
        contains(spec,
                 {"解释", "原因", "为什么", "是否",   "过程", "结果",       "总结",     "再打开",
                  "另外", "并且", "并写",   "同时",   "比较", "不要",       "不用",     "不含",
                  "除了", "不同", "相同",   "JSON",   "json", "格式",       "英文",     "逐行",
                  "换行", "竖线", "冒号",   "空格",   "引号", "逗号",       "箭头",     "分号",
                  "倒序", "逆序", "反过来", "去重",   "次数", "之前",       "还是",     "还是说",
                  "或",   "加上", "再加",   "乘",     "减",   "对比",       "总页",     "总共几页",
                  "亮度", "文件", "代码",   "应用名", "路径", "名称和标题", "应用顺序", "任务",
                  "序号", "把",   "“",      "「",     "\""}))
        return {};
    if (contains(spec, {"分隔", "隔开"}) && !contains(spec, {"顿号"}))
        return {};
    // A short anaphoric reply can refer to row selectors in a previous
    // clause. Require a single list, a single unambiguous selector group
    // and a matching requested cardinality. No inferred taps or sorting.
    if (history.visits.size() == 1 && contains(spec, {"这", "上述", "以上"}) &&
        contains(spec, {"名字", "名称"}) &&
        !contains(spec, {"第", "标题", "按钮", "选中", "数量", "总数", "最后", "当前", "和", "与", "及",
                         "首尾"})) {
        const auto before = goal.substr(0, at);
        if (contains(before, {"不要", "别看", "排除", "不含", "除去", "跳过", "未选", "不计", "不算",
                              "从下", "倒序", "去重", "不同", "还是", "或者", "更改为", "试选"}))
            return {};
        vector<int> requested;
        if (!indexes(before, requested) || requested.empty() || requested.size() > 9)
            return {};
        const string nums[] = {"", "一", "二", "三", "四", "五", "六", "七", "八", "九"};
        size_t amount = 0;
        for (size_t i = 1; i <= 9; ++i)
            if (contains(spec, {nums[i] + "个", to_string(i) + "个"}) ||
                (i == 2 && contains(spec, {"两个"}))) {
                if (amount)
                    return {};
                amount = i;
            }
        if (amount != requested.size() || !matchesCount(spec, "个", amount))
            return {};
        string query;
        for (int k : requested)
            query += (k < 0 ? "倒数第" : "第") + to_string(abs(k)) + "项、";
        return options(history, query, goal);
    }
    auto refs = references(spec, history.visits.size());
    if (!refs.empty())
        return indexed(history, spec, refs);
    if (contains(spec, {"按钮", "控件", "按键"}))
        return buttonLabels(history, spec, prefix, goal.substr(0, at));
    bool sequential =
        contains(prefix + spec, {"按每次", "每次点击", "点击后", "点击的先后", "两次点击", "每换一档",
                                 "依次切换后", "三次选中", "两次试选", "三档"}) ||
        contains(spec, {"每次", "逐次", "每步", "每一步", "每一档", "每轮", "历次", "每次所选",
                        "点击前", "操作前", "按下前", "切换前"});
    if (sequential)
        return sequence(history, spec, goal, prefix);
    if (contains(spec, {"标题"})) {
        if (contains(spec, {"选", "模式", "菜单", "页", "名称", "数量", "状态", "档", "初始", "最后",
                            "第一", "第二", "和", "与", "、"}))
            return {};
        vector<string> fields;
        for (auto &v : history.visits) {
            for (auto &f : v)
                if (f.title != v.front().title)
                    return {};
            fields.push_back(v.front().title);
        }
        return join(fields);
    }
    return options(history, spec, goal);
}
inline string answer(const Journal &history, const string &goal, bool branchVerified = false) {
    string normalized = goal, sep;
    for (const auto &pair : vector<pair<string, string>>{{"中文逗号", "，"},
                                                         {"英文逗号", ","},
                                                         {"竖线", "|"},
                                                         {"斜杠", "/"},
                                                         {"空格", " "},
                                                         {"换行", "\n"}}) {
        auto p = normalized.rfind(pair.first);
        if (p == string::npos || !contains(normalized.substr(p), {"分隔", "隔开", "分开"}))
            continue;
        if (!sep.empty() || contains(goal, {"顿号", "不用", "不要", "禁止", "双竖线"}))
            return {};
        normalized.replace(p, pair.first.size(), "顿号");
        sep = pair.second;
    }
    auto out = project(history, normalized, branchVerified);
    if (sep.empty() || out.empty())
        return out;
    if (out.find(sep) != string::npos)
        return {};
    for (size_t p = 0; (p = out.find("、", p)) != string::npos; p += sep.size())
        out.replace(p, string("、").size(), sep);
    return out;
}
} // namespace report68
} // namespace runtime64
} // namespace native_agent
