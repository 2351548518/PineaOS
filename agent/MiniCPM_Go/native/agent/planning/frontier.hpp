#pragma once
#include "../runtime/loop.hpp"
#include "../models/model.hpp"

namespace native_agent::planning {
// A fresh dependency frontier for each decision. Never store a second plan
// in the transcript: completion, file versions and current grants can change
// across a question, a worker yield or a window handoff.
struct Frontier {
    string phase;
    set<string> candidates;
    bool exclusive = false;

    template <class Turn> static Frontier derive(const Turn &t, bool release) {
        auto lacks = [&](const string &name) { return !t.used.count(name); };
        const auto &d = t.display;
        if (t.askFirst)
            return {"等待补充", {"go_ask"}, true};
        if (d.refreshRequired)
            return {"页面已失效", {"read_screen"}, true};
        if (release)
            return {"先释放当前窗口", {"return_home", "read_screen"}, true};
        if (t.terminal.pending)
            return {"修正并重新核验", {"write_file", "bash"}, true};
        if (t.waitMedia()) {
            Frontier next{"缺少前置资料", {}, true};
            if (!t.image.empty() && t.evidence.visual.empty())
                next.candidates.insert("go_vision");
            if (!t.audio.empty() && t.evidence.duplex.empty())
                next.candidates.insert("go_duplex");
            return next;
        }
        if (d.opened())
            return {"核对当前窗口", {}, false};
        if (t.plugins.pending(t.used))
            return {"缺少扩展回执", {}, false};
        if ((t.requestedRun || t.goalState.has("program")) && !t.runOK) {
            const bool absent = !t.script.empty() && !cJSON_IsString(cJSON_GetObjectItemCaseSensitive(
                                                         t.terminal.files.get(), t.script.c_str()));
            return absent ? Frontier{"准备输入", {"write_file", "bash"}, false}
                          : Frontier{"核验当前版本", {"bash"}, false};
        }
        if (t.goalState.has("shell") && !t.goalState.executed)
            return {"执行目标命令", {"bash"}, false};
        for (const auto &name : t.fileReads)
            if (lacks("readback65:" + name))
                return {"核对最新产物", {"bash", "write_file"}, false};
        Frontier next{"补齐缺失的观察", {}, false};
        if (t.policy.metrics && lacks("go_info"))
            next.candidates.insert("go_info");
        if (t.policy.logs && lacks("go_log"))
            next.candidates.insert("go_log");
        if (t.policy.workspace && lacks("go_files"))
            next.candidates.insert("go_files");
        if (t.goalState.has("context") && lacks("go_memory") && lacks("go_skill")) {
            next.candidates.insert("go_memory");
            next.candidates.insert("go_skill");
        }
        if (!t.image.empty() && t.evidence.visual.empty())
            next.candidates.insert("go_vision");
        if (!t.audio.empty() && t.evidence.duplex.empty())
            next.candidates.insert("go_duplex");
        if (t.screen && d.missingVisit(t.used))
            next.candidates.insert("open_app");
        if (next.candidates.empty())
            return {};
        // During an exclusively read-only inspection no intervening
        // operation can require re-reading a completed sibling. Once all
        // checks are met, a requested second measurement is possible again.
        next.exclusive = t.diagnosticsOnly;
        return next;
    }

    // Apply only to the disposable, already authorized tool projection.
    // Dependencies may narrow choices, never create an absent permission.
    static string lastRead(const cJSON *messages) {
        using goagent::loop_detail::field;
        auto tail = cJSON_IsArray(messages) && messages->child ? messages->child->prev : nullptr;
        if (str(tail, "role") != "tool" || str(tail->prev, "role") != "assistant")
            return {};
        auto calls = field(tail->prev, "tool_calls");
        if (cJSON_GetArraySize(calls) != 1 || str(calls->child, "id").empty() ||
            str(calls->child, "id") != str(tail, "tool_call_id"))
            return {};
        auto name = str(field(calls->child, "function"), "name");
        if (name != "go_info" && name != "go_log")
            return {};
        auto receipt = parse(str(tail, "content"));
        if (get(receipt, "state") != "done" || field(receipt.get(), "error") ||
            cJSON_IsFalse(field(receipt.get(), "dispatched")) ||
            cJSON_IsFalse(field(receipt.get(), "ok")) ||
            cJSON_IsTrue(field(receipt.get(), "truncated")))
            return {};
        return name;
    }
    string project(cJSON *tools, const cJSON *messages) const {
        if (!tools || phase.empty())
            return {};
        auto previous = lastRead(messages);
        bool reachable = false;
        for (auto item = tools->child; item; item = item->next)
            if (candidates.count(str(cJSON_GetObjectItemCaseSensitive(item, "function"), "name")))
                reachable = true;
        string ready;
        for (auto item = tools->child; item;) {
            auto next = item->next;
            auto name = str(cJSON_GetObjectItemCaseSensitive(item, "function"), "name");
            if (candidates.count(name)) {
                if (!ready.empty())
                    ready += " / ";
                ready += name;
            } else if ((exclusive && name != "go_ask") || (reachable && previous == name))
                cJSON_Delete(cJSON_DetachItemViaPointer(tools, item));
            item = next;
        }
        if (ready.empty())
            return exclusive ? "\n没有可用的前置操作，说明缺证，不要猜测或重复已完成的步骤。" : "";
        return "\n" + phase + (exclusive ? "。本步可用 " : "。按目标需要优先考虑 ") + ready +
               "，收到新回执后再决定后续步骤。";
    }
};
} // namespace native_agent::planning
