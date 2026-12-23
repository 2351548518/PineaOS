#pragma once
#include "navigation.hpp"
#include <algorithm>

namespace native_agent::nav53 {
// A reference is a presentation alias, never an additional capability. The
// host freezes its filtered label schema before advertising these shortcuts.
class ControlRefs {
    string owner;
    long version = 0;
    map<string, string> labels;

  public:
    string offer(cJSON *tools, const string &app, long rev, const string &view, int decision) {
        labels.clear();
        if (app.empty() || rev < 1 || view.empty() || decision < 1)
            return {};
        using goagent::loop_detail::field;
        cJSON *choices = nullptr;
        for (auto row = tools ? tools->child : nullptr; row; row = row->next) {
            auto fn = field(row, "function");
            if (str(fn, "name") == "tap_control") {
                auto props = field(field(fn, "parameters"), "properties");
                choices = field(field(props, "label"), "enum");
                break;
            }
        }
        if (!cJSON_IsArray(choices) || !choices->child)
            return {};
        const auto page = parse(view);
        auto revision = field(page.get(), "rev");
        if (str(page.get(), "app") != app || !cJSON_IsNumber(revision) || revision->valuedouble != rev)
            return {};
        set<string> allowed;
        for (auto v = choices->child; v; v = v->next)
            if (cJSON_IsString(v))
                allowed.insert(v->valuestring);
        auto targets = nodes(view);
        map<string, size_t> copies;
        for (const auto &t : targets)
            ++copies[t.label];
        stable_sort(targets.begin(), targets.end(), [](const Target &a, const Target &b) {
            return a.y == b.y ? a.x < b.x : a.y < b.y;
        });
        owner = app;
        version = rev;
        const auto prefix = "#" + to_string(decision) + "." + to_string(rev) + ".";
        auto refs = obj();
        size_t bytes = 0;
        for (size_t i = 0; i < targets.size(); ++i) {
            const auto &t = targets[i];
            if (!t.enabled || !allowed.count(t.label) || copies.at(t.label) != 1)
                continue;
            const string id = prefix + to_string(i + 1);
            if (allowed.count(id) || bytes + id.size() + t.label.size() + 8 > 900)
                continue;
            bytes += id.size() + t.label.size() + 8;
            labels.emplace(id, t.label);
            add(refs, id.c_str(), t.label);
            cJSON_AddItemToArray(choices, cJSON_CreateString(id.c_str()));
        }
        return labels.empty()
                   ? string()
                   : "\n本步 tap_control.label 可用编号或原名。编号按从上到下、同高从左到右排列，含不可点位置，每步更新。" +
                         pack(refs);
    }

    // Decode before adapting. A malformed response, extra arguments or
    // protected fields must not be silently repaired into a valid action.
    bool canonicalize(cJSON *message, const string &app, long rev) const {
        using goagent::loop_detail::field;
        if (labels.empty() || app != owner || rev != version)
            return false;
        auto calls = field(message, "tool_calls");
        if (!cJSON_IsArray(calls) || !calls->child)
            return false;
        auto fn = field(calls->child, "function");
        if (str(fn, "name") != "tap_control")
            return false;
        try {
            auto entry = goagent::loop_detail::decode(calls->child, 1, 1);
            auto it = labels.find(str(entry.args.get(), "label"));
            if (it == labels.end())
                return false;
            auto args = field(fn, "arguments");
            if (cJSON_IsString(args)) {
                auto copy = parse(args->valuestring);
                cJSON_SetValuestring(field(copy.get(), "label"), it->second.c_str());
                return cJSON_SetValuestring(args, pack(copy).c_str()) != nullptr;
            }
            return cJSON_SetValuestring(field(args, "label"), it->second.c_str()) != nullptr;
        } catch (const invalid_argument &) {
            return false;
        }
    }
};
} // namespace native_agent::nav53
