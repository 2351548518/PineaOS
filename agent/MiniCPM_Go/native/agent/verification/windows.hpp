#pragma once
#include "receipts.hpp"
#include "../planning/subgoals.hpp"
namespace native_agent {
namespace runtime65 {

// Only facts received by the native dispatcher enter the ledger. A model
// statement, a menu listing or a set's iteration order is not a visit.
struct Windows {
    using Names = map<string, string>;
    struct Visit {
        string app;
        int start, changed = 0, visual = 0;
        string title, mode, selection;
        runtime68::Trail trail;
    };
    vector<Visit> log;
    set<string> changes, images;
    vector<string> order;
    // Dependencies are recomputed from the original instruction. A
    // checkpoint can supply visit receipts, never new ordering authority.
    map<string, set<string>> predecessors;
    bool once = false, answered = false;
    map<string, runtime68::Requirement> plans;
    bool explicitPlan() const {
        if (plans.empty())
            return false;
        for (auto &kv : plans) {
            auto found =
                find_if(log.rbegin(), log.rend(), [&](const Visit &v) { return v.app == kv.first; });
            if (found == log.rend() || !found->trail.complete(kv.second))
                return false;
        }
        return true;
    }
    string guard(const string &id, const string &label, const cJSON *page) const {
        auto rule = plans.find(id);
        if (rule == plans.end())
            return {};
        if (log.empty() || log.back().app != id || str(page, "app") != id)
            return "目标窗口已变化";
        return log.back().trail.guard(rule->second, label, page);
    }
    void observe(const string &id, const string &op, const string &label, const cJSON *page) {
        auto rule = plans.find(id);
        if (rule == plans.end() || (op != "open" && op != "tap" && op != "back"))
            return;
        check(!log.empty() && log.back().app == id && str(page, "app") == id, "目标不属于本次窗口");
        auto &v = log.back();
        v.trail.append(runtime68::Event::project(rule->second, op, label, page), v.start, v.changed);
    }
    // A clarification may constrain the order within an already granted
    // set. Never append an app from a reply or change an existing visit.
    void constrainOrder(const Names &names, const string &reply) {
        if (names.size() < 2 || !log.empty() || !order.empty() ||
            contains(reply, {"不", "别", "不要", "取消", "停止", "排除", "跳过", "除了", "如果", "否则",
                             "或", "？", "?"}))
            return;
        vector<pair<size_t, string>> seq;
        for (auto &kv : names) {
            auto pos = reply.find(kv.second);
            if (pos == string::npos || reply.find(kv.second, pos + 1) != string::npos)
                return;
            seq.emplace_back(pos, kv.first);
        }
        sort(seq.begin(), seq.end());
        auto link = reply.substr(seq.front().first, seq.back().first - seq.front().first);
        bool reversed = contains(link, {"在后", "排后", "第二", "最后", "晚于"});
        if (!contains(reply, {"先", "再", "第一", "在前", "排前", "早于", "按顺序", "依次", "然后"}) &&
            !reversed)
            return;
        if (reversed && seq.size() != 2)
            return;
        if (reversed)
            std::reverse(seq.begin(), seq.end());
        for (const auto &row : seq)
            order.push_back(row.second);
        answered = true;
    }
    // Mentioning several applications in the background of a request does
    // not grant the right to visit them. A literal exclusive launch can
    // only REDUCE an existing candidate set. No alias or target inference.
    static void narrow(const string &text, Names &names) {
        if (names.size() < 2 ||
            contains(text, {"如果", "否则", "假如", "若", "或者", "“", "「", "\"", "《", "举例"}))
            return;
        size_t pos = string::npos, length = 0;
        for (string verb : {"打开", "进入", "启动", "点开", "唤起"}) {
            for (auto at = text.find(verb); at != string::npos;
                 at = text.find(verb, at + verb.size())) {
                // An attributive phrase ("打开的应用") is not a launch.
                if (!text.compare(at + verb.size(), string("的").size(), "的"))
                    continue;
                if (pos != string::npos)
                    return;
                pos = at;
                length = verb.size();
            }
        }
        if (pos == string::npos)
            return;
        auto prefix = trim(text.substr(0, pos));
        if (!exclusivePrefix(prefix))
            return;
        auto operand = trim(text.substr(pos + length));
        Names keep;
        for (const auto &kv : names) {
            auto index = operand.find(kv.second);
            if (index == string::npos)
                continue;
            if (index != 0 && !(index == string("系统").size() && operand.rfind("系统", 0) == 0))
                return;
            auto tail = trim(operand.substr(index + kv.second.size()));
            if (!tail.empty() && tail.find_first_of(".,!; ") != 0 && tail.rfind("。", 0) &&
                tail.rfind("，", 0) && tail.rfind("；", 0) && tail.rfind("！", 0))
                return;
            keep.insert(kv);
        }
        if (keep.size() == 1)
            names.swap(keep);
    }
    static bool exclusivePrefix(const string &prefix) {
        for (string word : {"只", "仅", "只需", "仅需", "只要", "仅限"})
            if (prefix.size() >= word.size() &&
                prefix.compare(prefix.size() - word.size(), word.size(), word) == 0)
                return !contains(prefix, {"不只", "不仅", "不需要", "不要", "不必", "禁止", "别只",
                                          "无需", "不许", "也要", "还要"});
        return false;
    }
    static string join(const vector<string> &apps, const Names &names) {
        string s;
        for (const auto &id : apps) {
            if (!s.empty())
                s += " → ";
            s += names.at(id);
        }
        return s;
    }
    void entered(const string &app, int rev) {
        check(!app.empty() && rev > 0 && rev <= 999 && log.size() < 128, "无效的应用进入回执");
        log.push_back({app, rev});
    }
    void record(const string &id, int rev, bool visual = false) {
        check(!log.empty() && log.back().app == id, "窗口回执不属于当前应用");
        auto &item = log.back();
        check(rev >= max(item.changed, item.visual) && rev <= 999 &&
                  (visual ? rev >= item.start : rev > max(item.start, item.changed)),
              "过期的窗口回执");
        (visual ? item.visual : item.changed) = rev;
    }
    bool has(const string &id, bool visual) const {
        for (const auto &v : log)
            if (v.app == id && (visual ? v.visual : v.changed))
                return true;
        return false;
    }
    string gap(const string &id, const Names &names) const {
        if (auto p = plans.find(id); p != plans.end()) {
            auto v =
                find_if(log.rbegin(), log.rend(), [&](const Visit &item) { return item.app == id; });
            if (v != log.rend()) {
                auto reason = v->trail.gap(p->second);
                if (!reason.empty())
                    return names.at(id) + reason;
            }
        }
        if (changes.count(id) && !has(id, false))
            return names.at(id) + "还缺控件变化回执";
        if (images.count(id) && !has(id, true))
            return names.at(id) + "还缺画面核对结果";
        return {};
    }
    // Match only names already admitted by the caller. A short name embedded
    // in another app's full label is not a separate occurrence. A crossing
    // overlap or a shared alias has no unique interpretation: do not guess.
    using Mentions = vector<pair<size_t, string>>;
    static Mentions mentionsIn(const string &goal, const Names &names) {
        Mentions hits, matched;
        for (auto &kv : names) {
            const auto &label = kv.second;
            if (label.empty())
                return {};
            for (auto p = goal.find(label); p != string::npos; p = goal.find(label, p + label.size())) {
                if (hits.size() >= 128)
                    return {};
                hits.emplace_back(p, kv.first);
            }
        }
        sort(hits.begin(), hits.end(), [&](const auto &a, const auto &b) {
            if (a.first != b.first)
                return a.first < b.first;
            return names.at(a.second).size() > names.at(b.second).size();
        });
        size_t end = 0;
        set<string> seen;
        for (const auto &hit : hits) {
            size_t stop = hit.first + names.at(hit.second).size();
            if (hit.first < end) {
                if (stop > end || (stop == end && hit.first == matched.back().first))
                    return {};
                continue;
            }
            matched.push_back(hit);
            seen.insert(hit.second);
            end = stop;
        }
        if (seen.size() != names.size())
            return {};
        return matched;
    }
    // Infer order only for unambiguous, independent mentions. Plans may
    // join repeated clauses, but they never supply new launch authority.
    void bind(const string &raw, const Names &names, bool change, bool visual, bool conditional,
              bool interactive = false) {
        if (names.empty() || contains(raw, {"「", "“", "\"", "举例", "例如", "假如"}))
            return;
        const auto goal = runtime68::Requirement::actionText(raw);
        if (conditional || contains(raw, {"若是", "如果", "否则"})) {
            // A shared postcondition is evaluated only on visited, permitted
            // branches. Never infer order or enable any destination from it.
            auto branch = goal.find("否则");
            auto end = branch == string::npos ? string::npos : goal.find("。", branch);
            if (end != string::npos && interactive && change) {
                auto shared = sharedAction(goal, end, goal.size());
                auto rule = runtime68::Requirement::parseClause(shared);
                if (rule.typed() && !rule.readOnly)
                    for (auto &kv : names) {
                        changes.insert(kv.first);
                        plans.emplace(kv.first, rule);
                    }
            }
            return;
        }
        auto mentions =
            names.size() == 1 ? Mentions{{0, names.begin()->first}} : mentionsIn(goal, names);
        if (mentions.empty())
            return;
        if (change || interactive)
            bindPlans(goal, names, mentions);
        if (names.size() < 2 || mentions.size() != names.size() ||
            contains(goal, {"不分先后", "顺序不限", "任意顺序"}))
            return;
        once = contains(goal, {"各一次", "只去一次", "各打开一次", "每个一次", "只访问一次", "各看一次",
                               "各进一次", "仅访问一次"});
        bool sequential = true;
        for (size_t i = 1; i < mentions.size(); ++i) {
            auto p = mentions[i - 1].first + names.at(mentions[i - 1].second).size();
            auto link = goal.substr(p, mentions[i].first - p);
            sequential &= contains(
                link, {"再打开", "再进入", "再去", "然后", "接着", "之后打开", "随后", "再启动"});
        }
        const bool waiting =
            contains(goal, {"先问", "先询问", "先向我提问", "等我答复", "等我回复", "等我回答"});
        if (!waiting && contains(goal, {"逆序", "倒序", "从后往前", "末尾往前", "从最后到最前"}) &&
            !contains(goal,
                      {"不按", "不需要", "不用", "不要", "别倒", "别逆", "别按", "先后不限", "改为"})) {
            for (auto it = mentions.rbegin(); it != mentions.rend(); ++it)
                order.push_back(it->second);
        } else if (!waiting &&
                   !contains(goal, {"之前", "排在", "早于", "晚于", "逆序", "倒序", "先后不限", "先别",
                                    "不要"}) &&
                   (sequential || contains(goal, {"依次打开", "依次进入", "按顺序打开", "依次访问"}))) {
            for (const auto &m : mentions)
                order.push_back(m.second);
        }
        // Do not assign a global verb to every window unless the user
        // explicitly distributes that requirement. Per-app verbs can also
        // be bound by a locally unambiguous clause.
        auto distributed = [&](initializer_list<string> verbs) {
            for (string quantifier : {"分别", "每个应用", "每个页面", "各自", "都要", "各", "都"})
                for (const auto &verb : verbs)
                    if (goal.find(quantifier + verb) != string::npos)
                        return true;
            return false;
        };
        const bool changeEach = change && distributed({"点", "切换", "暂停", "翻一页", "定格"});
        const bool imageEach = visual && distributed({"截图", "截一张", "视觉核对", "上传画面"});
        for (size_t i = 0; i < mentions.size(); ++i) {
            auto p = mentions[i].first + names.at(mentions[i].second).size();
            auto section =
                goal.substr(p, i + 1 < mentions.size() ? mentions[i + 1].first - p : string::npos);
            auto stop = section.find_first_of("\n;");
            for (string end : {"然后", "接着", "再打开", "再去", "再进入", "；", "。"})
                stop = min(stop, section.find(end));
            auto clause = section.substr(0, stop);
            if (contains(clause, {"不", "别", "禁止", "无需", "只看", "只读"}))
                continue;
            const auto &id = mentions[i].second;
            if (changeEach)
                changes.insert(id);
            if (imageEach)
                images.insert(id);
            // A pronoun belongs to the action in its own clause.
            size_t at = 0;
            while (at < clause.size()) {
                auto end = clause.find("，", at);
                auto part = clause.substr(at, end - at);
                bool first = contains(part, {"前者", "第一个应用"}),
                     last = contains(part, {"后者", "第二个应用"});
                if ((first || last) && (mentions.size() != 2 || first == last))
                    break;
                const auto &target = first  ? mentions.front().second
                                     : last ? mentions.back().second
                                            : id;
                if (change &&
                    contains(part, {"点按", "点击", "切换模式", "翻一页", "暂停", "定格", "切到"}))
                    changes.insert(target);
                if (visual && contains(part, {"截图", "视觉核对", "视觉模型看", "上传画面",
                                              "用图像核对", "视觉看"}))
                    images.insert(target);
                if (end == string::npos)
                    break;
                at = end + string("，").size();
            }
        }
    }
    static string sharedAction(const string &goal, size_t listed, size_t end) {
        using R = runtime68::Requirement;
        // Match a distributive quantifier in the same clause as its verb.
        // Do not spread "只答各自的…" or an example to other windows.
        auto section = goal.substr(listed, end - listed);
        for (const string marker : {"只回复", "只答", "只报告", "仅回复", "只报", "举例", "例如"}) {
            if (auto p = section.find(marker); p != string::npos)
                section.resize(p);
        }
        size_t best = string::npos;
        for (const string quant : {"分别", "每个", "各自", "逐一", "逐个", "两边都", "两者都", "每一站",
                                   "每站", "每次", "每处", "每一处", "各", "都", "均"}) {
            for (auto at = section.find(quant); at != string::npos;
                 at = section.find(quant, at + quant.size())) {
                auto from = at + quant.size(), stop = section.find_first_of(";,.\n", from);
                for (auto d : {"。", "；", "，"})
                    stop = min(stop, section.find(d, from));
                string part = section.substr(from, stop - from);
                if (R::pauseVerb(part) || R::listVerb(part) || R::directed(part) ||
                    contains(part, {"进入", "点开", "点看"})) {
                    best = min(best, from);
                    break;
                }
            }
        }
        return best == string::npos ? string() : section.substr(best);
    }
    void bindPlans(const string &goal, const Names &names, const Mentions &mentions) {
        using R = runtime68::Requirement;
        // Distribute only explicit quantifiers. Other verbs belong to the
        // corresponding app's span, never automatically to every app.
        auto shared = mentions.size() == names.size() && names.size() > 1
                          ? sharedAction(goal, mentions.back().first, goal.size())
                          : string();
        map<string, string> clauses;
        for (size_t i = 0; i < mentions.size(); ++i) {
            const auto &id = mentions[i].second;
            auto start = mentions[i].first;
            auto stop = i + 1 < mentions.size() ? mentions[i + 1].first : goal.size();
            auto piece = goal.substr(start, stop - start);
            if (mentions.size() == 2 && names.size() == 2 &&
                contains(goal, {"前者", "后者", "第一个应用", "第二个应用"})) {
                const auto a = min(goal.find("前者"), goal.find("第一个应用"));
                const auto b = min(goal.find("后者"), goal.find("第二个应用"));
                auto at = i ? b : a, other = i ? a : b;
                if (at != string::npos)
                    piece = goal.substr(at, other > at ? other - at : string::npos);
                else if (other != string::npos && other >= start && other < stop)
                    piece.resize(other - start);
            }
            clauses[id] += piece + "。";
        }
        for (auto &item : clauses) {
            const auto &id = item.first;
            auto rule = R::parseClause(item.second +
                                       (item.second.find(shared) == string::npos ? shared : string()));
            if (!rule.readOnly && (rule.typed() || R::directed(rule.scope) ||
                                   (rule.parent && contains(rule.scope, {"进入", "点开", "查看"}))))
                changes.insert(id);
            plans.emplace(id, move(rule));
        }
    }
    bool admits(const string &id) const {
        if (auto deps = predecessors.find(id); deps != predecessors.end()) {
            for (const auto &prior : deps->second)
                if (none_of(log.begin(), log.end(), [&](const Visit &v) { return v.app == prior; }))
                    return false;
        }
        size_t index = 0;
        for (const auto &v : log) {
            if (once && id == v.app)
                return false;
            if (index < order.size() && v.app == order[index])
                ++index;
        }
        return index >= order.size() || id == order[index];
    }
    bool ordered() const {
        size_t index = 0;
        set<string> seen;
        for (const auto &v : log) {
            if (auto deps = predecessors.find(v.app); deps != predecessors.end())
                for (const auto &prior : deps->second)
                    if (!seen.count(prior))
                        return false;
            if (!seen.insert(v.app).second) {
                if (once)
                    return false;
                continue;
            }
            if (index < order.size() && order[index++] != v.app)
                return false;
        }
        return index == order.size();
    }
    string history(const Names &names) const {
        vector<string> ids;
        for (const auto &v : log)
            ids.push_back(v.app);
        return join(ids, names);
    }
    void save(cJSON *dest) const {
        if (answered) {
            auto sequence = cJSON_AddArrayToObject(dest, "clarifiedOrder");
            for (auto &id : order)
                cJSON_AddItemToArray(sequence, cJSON_CreateString(id.c_str()));
        }
        auto rows = cJSON_AddArrayToObject(dest, "visits65");
        for (auto &v : log) {
            auto item = cJSON_CreateObject();
            cJSON_AddItemToArray(rows, item);
            cJSON_AddStringToObject(item, "app", v.app.c_str());
            cJSON_AddNumberToObject(item, "start", v.start);
            cJSON_AddNumberToObject(item, "change", v.changed);
            cJSON_AddNumberToObject(item, "visual", v.visual);
            if (!v.title.empty())
                cJSON_AddStringToObject(item, "title", v.title.c_str());
            if (!v.mode.empty())
                cJSON_AddStringToObject(item, "mode", v.mode.c_str());
            if (!v.selection.empty())
                cJSON_AddStringToObject(item, "selection", v.selection.c_str());
            if (!v.trail.events.empty()) {
                auto a = cJSON_AddArrayToObject(item, "proof68");
                for (auto &e : v.trail.events)
                    e.save(a);
            }
        }
    }
    void restore(const cJSON *frame, const Names &names, const set<string> &visited) {
        if (auto sequence = cJSON_GetObjectItemCaseSensitive(frame, "clarifiedOrder")) {
            check(order.empty() && cJSON_IsArray(sequence) &&
                      names.size() == size_t(cJSON_GetArraySize(sequence)),
                  "断点访问次序无效");
            set<string> checked;
            for (auto v = sequence->child; v; v = v->next) {
                check(cJSON_IsString(v) && names.count(v->valuestring) &&
                          checked.insert(v->valuestring).second,
                      "断点目的地不匹配");
                order.emplace_back(v->valuestring);
            }
            answered = true;
        }
        auto rows = cJSON_GetObjectItemCaseSensitive(frame, "visits65");
        if (!rows) {
            check(visited.empty() || (order.empty() && !once && changes.empty() && images.empty()),
                  "旧断点缺少逐项访问证据，请核对历史");
            return;
        }
        check(log.empty() && cJSON_IsArray(rows) && cJSON_GetArraySize(rows) <= 128, "窗口历史无效");
        auto revision = [](const cJSON *row, const char *key) {
            auto x = cJSON_GetObjectItemCaseSensitive(row, key);
            check(cJSON_IsNumber(x) && x->valuedouble == x->valueint && x->valueint >= 0 &&
                      x->valueint <= 999,
                  "窗口版本无效");
            return x->valueint;
        };
        set<string> ids;
        for (auto item = rows->child; item; item = item->next) {
            auto id = str(item, "app");
            check(names.count(id) && visited.count(id) && admits(id), "断点窗口与授权不符");
            entered(id, revision(item, "start"));
            auto &rec = log.back();
            rec.title = str(item, "title");
            rec.mode = str(item, "mode");
            rec.selection = str(item, "selection");
            check(rec.title.size() <= 128 && rec.mode.size() <= 128 && rec.selection.size() <= 128,
                  "断点字段过长");
            const auto change = revision(item, "change"), image = revision(item, "visual");
            if (change && image && image < change)
                record(id, image, true);
            if (change)
                record(id, change);
            if (image && image >= change)
                record(id, image, true);
            if (auto rows68 = cJSON_GetObjectItemCaseSensitive(item, "proof68")) {
                auto p = plans.find(id);
                check(p != plans.end() && cJSON_IsArray(rows68) && cJSON_GetArraySize(rows68) > 0 &&
                          cJSON_GetArraySize(rows68) <= 128,
                      "断点缺少有效的控件范围");
                int last = 0;
                for (auto e = rows68->child; e; e = e->next) {
                    auto proof = runtime68::Event::restore(e, p->second);
                    if (proof.op == "tap")
                        last = proof.rev;
                    rec.trail.append(move(proof), rec.start, rec.changed);
                }
                check(last == change, "控件回执与断点状态不符");
            }
            ids.insert(id);
        }
        check(ids == visited, "窗口历史不完整");
    }
};
} // namespace runtime65
} // namespace native_agent
