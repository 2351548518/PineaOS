#pragma once
#include "../planning/objective.hpp"
#include "command.hpp"
#include "window_report.hpp"
namespace native_agent {
namespace runtime64 {

// Use the trusted tool message joined to its immediately preceding call.
// Never extract data from presentation logs, model claims or older turns.
// The turn journal is already scoped to and validated against this job.
inline string commandOutput(const cJSON *messages, bool acrossWindows = false,
                            string *command = nullptr) {
    if (command)
        command->clear();
    string result, pending;
    string pendingCommand;
    if (!cJSON_IsArray(messages))
        return {};
    auto first = messages->child;
    for (auto row = first; row; row = row->next)
        if (str(row, "role") == "user")
            first = row;
    for (auto row = first; row; row = row->next) {
        const auto role = str(row, "role");
        if (!pending.empty()) {
            if (role != "tool" || str(row, "tool_call_id") != pending)
                return {};
            pending.clear();
            auto r = parse(str(row, "content"));
            if (confirmedCommand(r.get())) {
                auto output = trim(str(r.get(), "stdout"));
                if (output.size() <= 2048) {
                    result = output;
                }
            }
        }
        if (role == "user")
            result.clear();
        if (role != "assistant")
            continue;
        auto calls = cJSON_GetObjectItemCaseSensitive(row, "tool_calls");
        if (cJSON_GetArraySize(calls) > 1)
            return {};
        auto call = cJSON_GetArrayItem(calls, 0);
        if (!call)
            continue;
        auto name = str(cJSON_GetObjectItemCaseSensitive(call, "function"), "name");
        // Read-only observations cannot modify the scratch directory. Keep
        // the proven result available to later predicates, never text from
        // the intervening model, user, or a failed/mismatched observation.
        const bool observation =
            name == "go_info" || name == "go_log" || name == "go_vision" || name == "go_duplex";
        if (observation || (acrossWindows && (report68::windowTool(name) || name == "see_screen"))) {
            auto reply = row->next;
            if (!reply || str(reply, "role") != "tool" || str(call, "id").empty() ||
                str(reply, "tool_call_id") != str(call, "id"))
                return {};
            auto receipt = parse(str(reply, "content"));
            // The loop strips "dispatched" from tool-supplied receipts.
            // A rejected proposal made no change and did not invalidate
            // the preceding command. It is NOT a successful window visit.
            if (str(receipt.get(), "state") == "failed" && !str(receipt.get(), "error").empty() &&
                cJSON_IsFalse(cJSON_GetObjectItemCaseSensitive(receipt.get(), "dispatched")))
                continue;
            if (str(receipt.get(), "state") != "done" ||
                cJSON_IsFalse(cJSON_GetObjectItemCaseSensitive(receipt.get(), "ok")) ||
                cJSON_IsFalse(cJSON_GetObjectItemCaseSensitive(receipt.get(), "dispatched")) ||
                cJSON_IsTrue(cJSON_GetObjectItemCaseSensitive(receipt.get(), "truncated")) ||
                cJSON_GetObjectItemCaseSensitive(receipt.get(), "error"))
                return {};
            continue;
        }
        result.clear();
        if (name == "bash") {
            pending = str(call, "id");
            if (pending.empty())
                return {};
            if (command) {
                auto raw = str(cJSON_GetObjectItemCaseSensitive(call, "function"), "arguments");
                if (raw.empty())
                    return {};
                auto args = parse(raw);
                pendingCommand = str(args.get(), "command");
            }
        }
    }
    if (!pending.empty() || result.empty())
        return {};
    if (command)
        *command = pendingCommand;
    return result;
}

// The finalizer gets the public results, never the assistant's earlier
// arguments, invented intermediate answers, or contents of the scratch files.
// Preserve order. A completed receipt without its caller cannot be reattributed.
inline string recap(const cJSON *messages, string &target, report68::Journal *projected = nullptr) {
    string results, pending, tool, args;
    int step = 0;
    report68::Journal scratch;
    auto &timeline = projected ? *projected : scratch;
    for (auto row = messages ? messages->child : nullptr; row; row = row->next) {
        auto role = str(row, "role");
        if (role == "user") {
            check(pending.empty(), "上一回执缺失");
            target = str(row, "content");
            results.clear();
            step = 0;
            timeline = report68::Journal{};
            continue;
        }
        check(pending.empty() || role == "tool", "调用和回执未相邻");
        if (role == "assistant") {
            auto calls = cJSON_GetObjectItemCaseSensitive(row, "tool_calls");
            if (!cJSON_GetArraySize(calls))
                continue;
            check(pending.empty() && cJSON_GetArraySize(calls) == 1, "无法归属调用结果");
            auto call = cJSON_GetArrayItem(calls, 0);
            pending = str(call, "id");
            // Provider IDs can repeat across model turns. Bind locally to
            // the adjacent result instead of indexing by ID across turns.
            check(!pending.empty(), "调用标识缺失");
            auto fn = cJSON_GetObjectItemCaseSensitive(call, "function");
            tool = str(fn, "name");
            args = str(fn, "arguments");
            continue;
        }
        if (role != "tool")
            continue;
        check(!pending.empty() && pending == str(row, "tool_call_id") && !tool.empty(),
              "工具回执标识不一致");
        pending.clear();
        auto r = parse(str(row, "content"));
        auto item = obj();
        add(item, "tool", tool);
        cJSON_AddNumberToObject(item.get(), "step", ++step);
        const bool withheld = cJSON_IsFalse(cJSON_GetObjectItemCaseSensitive(r.get(), "dispatched"));
        const bool valid =
            str(r.get(), "state") == "done" && !cJSON_GetObjectItemCaseSensitive(r.get(), "error") &&
            !cJSON_IsFalse(cJSON_GetObjectItemCaseSensitive(r.get(), "ok")) &&
            !cJSON_IsTrue(cJSON_GetObjectItemCaseSensitive(r.get(), "truncated")) && !withheld;
        if (!valid || (!report68::windowTool(tool) && tool != "go_ask"))
            timeline.exact = false;
        const auto copy = [&](const char *key) {
            if (auto x = cJSON_GetObjectItemCaseSensitive(r.get(), key))
                cJSON_AddItemToObject(item.get(), key, cJSON_Duplicate(x, 1));
        };
        for (auto key : {"state", "dispatched", "ok", "truncated", "error"})
            copy(key);
        if (tool == "bash") {
            for (auto key : {"exit_code", "timed_out"})
                copy(key);
            auto out = str(r.get(), "stdout");
            if (confirmedCommand(r.get()) && !out.empty()) {
                add(item, "stdout", clip(out, 2048));
                if (out.size() > 2048)
                    cJSON_AddBoolToObject(item.get(), "truncated_here", 1);
            } else if (!out.empty()) {
                add(item, "evidence", "命令未通过核验，不引用输出");
            }
        } else if (tool == "go_ask") {
            if (valid)
                copy("answer");
        } else if (report68::windowTool(tool)) {
            if (valid) {
                try {
                    timeline.record(tool, args, str(r.get(), "text"), item);
                } catch (const invalid_argument &) {
                    timeline.exact = false;
                    timeline.closed = true;
                    add(item, "evidence", "缺少完整可核验的控件记录");
                }
            } else if (!withheld) {
                // A missing observation cannot anchor the next press.
                timeline.exact = false;
                timeline.closed = true;
                add(item, "evidence", "本步没有可核验的窗口回执");
            }
        } else if (!valid) {
            add(item, "evidence", "本步无可核验的结果");
        } else if (tool == "go_vision" || tool == "go_duplex") {
            // A text observation belongs to its model even if the text is
            // formatted like JSON. Never reinterpret it as a window/command.
            const auto text = str(r.get(), "text");
            if (trim(text).empty() || text.size() > 2400)
                add(item, "evidence", "缺少完整的附件观察");
            else {
                add(item, "receipt", text);
                add(item, "source",
                    tool == "go_vision"                       ? "image"
                    : str(r.get(), "source") == "audio+image" ? "audio+image"
                                                              : "audio");
            }
        } else {
            auto observation = str(r.get(), "text");
            if (!observation.empty() && observation[0] == '{' && observation.back() == '}') {
                auto data = own(cJSON_ParseWithOpts(observation.c_str(), nullptr, 1));
                if (!cJSON_IsObject(data.get())) {
                    add(item, "evidence", "无法核对结构化回执");
                    results += pack(item) + "\n";
                    continue;
                }
                for (auto k : {"buttons", "controls", "image", "local", "rev"})
                    cJSON_DeleteItemFromObjectCaseSensitive(data.get(), k);
                observation = pack(data);
            }
            if (!observation.empty())
                add(item, "receipt", clip(observation, 300));
        }
        results += pack(item) + "\n";
    }
    check(pending.empty(), "尚未收到工具结果");
    return results;
}

// Only after the host independently verifies all mandatory effects. No
// answer synthesis on missing, stale, ambiguous or mixed receipts.
inline string receiptAnswer(const cJSON *messages, const string &goal, const string &scope = {},
                            bool branchVerified = false) {
    try {
        report68::Journal timeline;
        string current;
        recap(messages, current, &timeline);
        if (current != goal)
            return {};
        return report68::answer(timeline, scope.empty() ? goal : scope, branchVerified);
    } catch (const invalid_argument &) {
        return {};
    }
}

// Never truncate in the middle of a JSON record or a UTF-8 label. Prefer
// removing duplicate representations to losing an intermediate transition.
inline string conciseRecap(const string &journal, size_t bound = 10000) {
    if (journal.size() <= bound)
        return journal;
    string compact;
    for (size_t at = 0; at < journal.size();) {
        const auto end = journal.find('\n', at);
        auto line = journal.substr(at, end - at);
        if (!line.empty() && line[0] == '{' && line.find("\"rows\"") != string::npos) {
            auto entry = own(cJSON_ParseWithOpts(line.c_str(), nullptr, 1));
            auto after = cJSON_GetObjectItemCaseSensitive(entry.get(), "after");
            auto rows = cJSON_GetObjectItemCaseSensitive(after, "rows");
            auto visible = cJSON_GetObjectItemCaseSensitive(after, "visible");
            if (cJSON_IsArray(rows) && cJSON_IsArray(visible) && rows->child &&
                cJSON_GetArraySize(rows) == cJSON_GetArraySize(visible)) {
                // The numbered table is a superset of visible. For a
                // single oversized table fall back to its ordered labels.
                const char *duplicate = line.size() > bound ? "rows" : "visible";
                cJSON_DeleteItemFromObjectCaseSensitive(after, duplicate);
                line = pack(entry);
            }
        }
        compact += line;
        if (end == string::npos)
            break;
        compact += '\n';
        at = end + 1;
    }
    if (compact.size() <= bound)
        return compact;
    const string omitted = "部分回执已省略，未列出的内容不能推断。\n";
    if (bound < omitted.size())
        return {};
    // Reserve whole lines for user answers, command evidence and changes
    // across visits. A prefix/suffix cut can lose the only branch input.
    // Reorder selection, never the records shown to the next model.
    enum Priority { observation, other, transition, evidence, boundary, attachment, reply };
    struct Line {
        size_t at, bytes;
        int priority;
        bool keep = false;
    };
    vector<Line> lines;
    for (size_t at = 0; at < compact.size();) {
        const auto stop = compact.find('\n', at);
        const auto end = stop == string::npos ? compact.size() : stop + 1;
        auto priority = observation;
        if (compact[at] == '{') {
            auto record = own(cJSON_ParseWithOpts(compact.substr(at, end - at).c_str(), nullptr, 1));
            auto has = [&](const char *key) {
                return cJSON_GetObjectItemCaseSensitive(record.get(), key) != nullptr;
            };
            const auto tool = str(record.get(), "tool");
            if (tool == "go_ask" && has("answer"))
                priority = reply;
            else if ((tool == "go_vision" || tool == "go_duplex") && has("receipt"))
                priority = attachment;
            else if (has("stdout") || has("evidence") || has("error") || has("exit_code"))
                priority = evidence;
            else if (has("pressed") || tool == "open_app" || tool == "screen_back")
                priority = transition;
            else if (tool != "read_screen" && tool != "return_home")
                priority = other;
        }
        if (priority < boundary && (at == 0 || end == compact.size()))
            priority = boundary;
        lines.push_back({at, end - at, priority});
        at = end;
    }
    size_t room = bound - omitted.size();
    auto keep = [&](Line &line) {
        if (!line.keep && line.bytes <= room) {
            line.keep = true;
            room -= line.bytes;
        }
    };
    for (int priority = reply; priority >= observation; --priority) {
        for (auto it = lines.rbegin(); it != lines.rend(); ++it)
            if (it->priority == priority)
                keep(*it);
    }
    string out = omitted;
    for (auto &line : lines)
        if (line.keep)
            out.append(compact, line.at, line.bytes);
    return out;
}

// PineaDesk emits a single selected label as ["label"]. Reject ambiguous
// arrays on either side, including a malformed pre-action baseline.
inline bool expectation(const cJSON *page, const cJSON *expect, bool after) {
    static const set<string> keys = {"title",    "selected", "mode",       "sort", "paused", "axes",
                                     "position", "speed",    "resolution", "page", "tab"};
    auto key = str(expect, "field"), target = str(expect, "value");
    if (!keys.count(key) || target.empty())
        return false;
    auto v = cJSON_GetObjectItemCaseSensitive(page, key.c_str());
    if (!v)
        return !after;
    if (key == "selected" && cJSON_IsArray(v)) {
        if (cJSON_GetArraySize(v) != 1)
            return false;
        v = v->child;
    }
    if (key == "selected" && !cJSON_IsString(v))
        return false;
    if (!cJSON_IsString(v) && !cJSON_IsNumber(v) && !cJSON_IsBool(v))
        return false;
    auto actual = cJSON_IsString(v) ? string(v->valuestring) : dump(v);
    return !actual.empty() && ((actual == target) == after);
}
// Only observable facts in the matching application can confirm a transition.
// Reject revision-only replies, stale pages and facts true before dispatch.
inline bool verifyTransition(const string &before, const string &after, const cJSON *expect) {
    if (!stateChanged(before, after))
        return false;
    auto a = parse(before), b = parse(after);
    auto rv = [](const Json &x) { return cJSON_GetObjectItemCaseSensitive(x.get(), "rev"); };
    if (!cJSON_IsNumber(rv(a)) || !cJSON_IsNumber(rv(b)) || rv(b)->valuedouble <= rv(a)->valuedouble)
        return false;
    return !expect || (expectation(a.get(), expect, false) && expectation(b.get(), expect, true));
}
} // namespace runtime64
} // namespace native_agent
