#pragma once
#include "../models/registry.hpp"

// C++17 / cJSON. One admitted user turn, no sockets, process-global state or
// filesystem access. The caller owns the request and all permission decisions.
#include <cjson/cJSON.h>
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstring>
#include <deque>
#include <functional>
#include <limits>
#include <map>
#include <memory>
#include <set>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

namespace goagent {
struct Limits {
    int max_steps = 12, max_calls = 24, max_batch = 4, timeout_ms = 86000;
};
struct Call {
    int step = 0, ordinal = 0; // 1-based indices, stable for the journal
    std::string id, name, canonical;
    const cJSON *args = nullptr; // borrowed for this callback only
    bool effect = true;          // conservative deduplication, not authorization
};
struct Hooks {
    std::function<std::string(const cJSON *, int)> model; // complete JSON response, remaining ms
    std::function<std::string(const Call &)> tool;        // returns a JSON object
    std::function<bool()> alive;
    // Persist "running" before dispatch. Throw if the turn is stale or the write
    // cannot commit. Never log raw canonical or result bytes in a public journal.
    std::function<void(const Call &, const std::string &, const std::string &)> event;
    // Single-call hosts atomically commit both the final receipt and cursor.
    std::function<void(const Call &, const std::string &, const cJSON *)> settle;
    // Legacy completion veto. A lease is owned by the host, never an
    // implicit instruction from the model to navigate to the desktop.
    std::function<bool()> releaseWindow;
    // A host may recognize a complete, closed set of local postconditions.
    // This cannot perform actions or turn unverified writes into successes.
    std::function<std::string()> verified;
    // Called after schema validation and before dispatch. A nonempty reason
    // means no action was taken, so the model may choose another legal call.
    std::function<std::string(const Call &)> blocked;
};
struct Result {
    std::string state, text;
    int steps = 0, calls = 0, tokens = 0;
};

namespace loop_detail {
using std::string;
using Clock = std::chrono::steady_clock;
using Node = std::unique_ptr<cJSON, decltype(&cJSON_Delete)>;
constexpr size_t max_response = 1024 * 1024, max_args = 64 * 1024, max_feedback = 12000;
constexpr size_t max_history = 512 * 1024;

inline void require(bool condition) {
    if (!condition)
        throw std::invalid_argument("Invalid turn data");
}
inline Node hold(cJSON *p) {
    if (!p)
        throw std::bad_alloc();
    return Node(p, cJSON_Delete);
}
inline Node object() {
    return hold(cJSON_CreateObject());
}
inline Node array() {
    return hold(cJSON_CreateArray());
}
inline cJSON *field(const cJSON *p, const char *k) {
    return p ? cJSON_GetObjectItemCaseSensitive(p, k) : nullptr;
}
inline string text(const cJSON *p) {
    return cJSON_IsString(p) && p->valuestring ? p->valuestring : "";
}
inline string str(const cJSON *p, const char *key) {
    return text(field(p, key));
}
// A rejected generation never becomes an assistant message or a tool
// receipt. Hosts which rebuild the system prompt can retain this fixed hint.
constexpr char invalidPlan[] =
    "\n上次工具名或参数格式无效，未派发。只从本步提供的工具中重新选择一次，参数必须是符合声明的 JSON 对象。以已收到的回执为准，不重复已完成的动作。";
inline string repairHint(const cJSON *body) {
    const auto *sys = cJSON_GetArrayItem(field(body, "messages"), 0);
    if (str(sys, "role") != "system")
        return {};
    auto s = str(sys, "content");
    constexpr auto len = sizeof(invalidPlan) - 1;
    return s.size() >= len && s.compare(s.size() - len, len, invalidPlan) == 0 ? invalidPlan : "";
}
inline bool blank(const string &s) {
    return s.find_first_not_of(" \n\r\t") == string::npos;
}
inline bool model_error(const cJSON *root) {
    const auto *error = field(root, "error");
    return error && !cJSON_IsNull(error);
}
// Session adapters may repair only a complete assistant decision. Truncated,
// filtered, error or legacy responses belong to the normal loop error path.
inline cJSON *completedChoice(const cJSON *root) {
    auto choices = field(root, "choices");
    if (model_error(root) || !cJSON_IsArray(choices) || !choices->child)
        return nullptr;
    auto choice = choices->child, msg = field(choice, "message");
    auto legacy = field(msg, "function_call"), calls = field(msg, "tool_calls");
    const auto reason = str(choice, "finish_reason");
    if (!cJSON_IsObject(msg) || (field(msg, "role") && str(msg, "role") != "assistant") ||
        (legacy && !cJSON_IsNull(legacy)) || (calls && !cJSON_IsNull(calls) && !cJSON_IsArray(calls)) ||
        (!reason.empty() && reason != "stop" && reason != "tool_calls") ||
        (reason == "tool_calls" && !cJSON_GetArraySize(calls)))
        return nullptr;
    return choice;
}
// Normalize only assistant text. Never stringify other modalities, expose
// reasoning, or interpret a string as an executable tool call.
inline string reply_text(const cJSON *msg) {
    const auto *body = field(msg, "content");
    string content;
    if (cJSON_IsArray(body)) {
        for (auto *part = body->child; part; part = part->next) {
            require(cJSON_IsObject(part) && str(part, "type") == "text" &&
                    cJSON_IsString(field(part, "text")));
            content += str(part, "text");
            require(content.size() <= 65536);
        }
    } else {
        require(!body || cJSON_IsNull(body) || cJSON_IsString(body));
        content = text(body);
        require(content.size() <= 65536);
    }
    auto pos = content.find_first_not_of(" \n\r\t");
    if (pos != string::npos && content.compare(pos, 7, "<think>") == 0) {
        auto end = content.find("</think>", pos + 7);
        if (end == string::npos)
            return {};
        content.erase(0, content.find_first_not_of(" \n\r\t", end + 8));
    }
    return content;
}
inline string encode(const cJSON *p) {
    std::unique_ptr<char, decltype(&cJSON_free)> raw(cJSON_PrintUnformatted(p), cJSON_free);
    if (!raw)
        throw std::bad_alloc();
    return raw.get();
}
inline void put(cJSON *dst, const char *key, Node p) {
    if (!cJSON_AddItemToObject(dst, key, p.get()))
        throw std::bad_alloc();
    p.release();
}
inline void put(cJSON *dst, const char *key, const string &v) {
    put(dst, key, hold(cJSON_CreateString(v.c_str())));
}
inline void push(cJSON *dst, Node p) {
    if (!cJSON_AddItemToArray(dst, p.get()))
        throw std::bad_alloc();
    p.release();
}
inline string prefix(const string &s, size_t n) {
    if (s.size() <= n)
        return s;
    while (n && (static_cast<unsigned char>(s[n]) & 0xc0) == 0x80)
        --n;
    return s.substr(0, n);
}

// cJSON strings are NUL-terminated. Reject a hidden suffix, excessive nesting
// and duplicate fields instead of letting different adapters see different data.
inline void inspect(const cJSON *p, int &left) {
    require(p && --left >= 0);
    if (cJSON_IsNumber(p))
        require(std::isfinite(p->valuedouble));
    std::set<string> keys;
    for (auto *x = p->child; x; x = x->next) {
        if (cJSON_IsObject(p))
            require(x->string && keys.emplace(x->string).second);
        inspect(x, left);
    }
}
inline Node parse(const string &s, size_t cap = max_response) {
    require(!s.empty() && s.size() <= cap && s.find('\0') == string::npos);
    int depth = 0;
    bool quoted = false;
    for (size_t i = 0; i < s.size(); ++i) {
        const char c = s[i];
        if (quoted && c == '\\') {
            require(++i < s.size() && s.compare(i, 5, "u0000") != 0);
        } else if (c == '"')
            quoted = !quoted;
        else if (quoted)
            require(static_cast<unsigned char>(c) >= 0x20);
        else if (c == '{' || c == '[')
            require(++depth <= 32);
        else if (c == '}' || c == ']')
            require(--depth >= 0);
    }
    require(!quoted && !depth);
    Node p(cJSON_ParseWithOpts(s.c_str(), nullptr, 1), cJSON_Delete);
    int left = 16384;
    inspect(p.get(), left);
    return p;
}
inline void canonicalize(const cJSON *p, string &out) {
    if (cJSON_IsObject(p)) {
        std::map<string, const cJSON *> sorted;
        for (auto *x = p->child; x; x = x->next)
            sorted.emplace(x->string, x);
        out += '{';
        bool first = true;
        for (const auto &kv : sorted) {
            if (!first)
                out += ',';
            first = false;
            out += encode(hold(cJSON_CreateString(kv.first.c_str())).get());
            out += ':';
            canonicalize(kv.second, out);
        }
        out += '}';
    } else if (cJSON_IsArray(p)) {
        out += '[';
        for (auto *x = p->child; x; x = x->next) {
            if (x != p->child)
                out += ',';
            canonicalize(x, out);
        }
        out += ']';
    } else
        out += encode(p);
}
inline bool valid_id(const string &id) {
    if (id.empty() || id.size() > 128)
        return false;
    for (unsigned char c : id)
        if (c <= 0x20 || c == 0x7f)
            return false;
    return true;
}
inline bool effect(const string &name, const cJSON *args) {
    // Each UI call is bound to a new window revision. The screen adapter
    // never replays a missing receipt, even across process restarts.
    if (name == "open_app" || name == "tap_control" || name == "screen_back" || name == "read_screen" ||
        name == "return_home" || name == "see_screen" || name == "check_photo")
        return false;
    if (name == "go_info" || name == "go_log" || name == "go_code" || name == "go_exec" ||
        name == "bash" || name == "write_file")
        return false;
    const auto op = str(args, "op");
    if (name == "go_files")
        return !(op == "read" || op == "list" || op == "search");
    if (name == "go_memory")
        return !(op == "list" || op == "get");
    if (name == "go_skill")
        return !(op == "list" || op == "load");
    return true;
}
struct Item {
    Call call;
    Node args{nullptr, cJSON_Delete};
    string wire;
};
// Only an invalid *proposal* is eligible for a new decision. Bad IDs,
// protected fields, truncated envelopes and uncertain tool outcomes are fatal.
struct InvalidProposal : std::invalid_argument {
    InvalidProposal() : std::invalid_argument("Invalid tool proposal") {}
};
inline Item decode(const cJSON *entry, int step, int index) {
    Item row;
    auto &c = row.call;
    c.step = step;
    c.ordinal = index;
    c.id = str(entry, "id");
    auto *fn = field(entry, "function");
    c.name = str(fn, "name");
    require(valid_id(c.id) && cJSON_IsObject(fn) && !c.name.empty() && c.name.size() <= 64 &&
            (!field(entry, "type") || str(entry, "type") == "function"));
    for (unsigned char b : c.name)
        require((b >= 'a' && b <= 'z') || (b >= 'A' && b <= 'Z') || (b >= '0' && b <= '9') ||
                b == '_' || b == '-');
    const auto *a = field(fn, "arguments");
    if (!cJSON_IsObject(a) && !cJSON_IsString(a))
        throw InvalidProposal();
    auto raw = cJSON_IsString(a) ? text(a) : encode(a);
    require(raw.size() <= max_args);
    try {
        row.args = parse(raw, max_args);
    } catch (const std::invalid_argument &) {
        throw InvalidProposal();
    }
    if (!cJSON_IsObject(row.args.get()))
        throw InvalidProposal();
    // Only the host knows the authenticated request. Never trust generated
    // transcripts or route/session metadata as an extra authorization.
    cJSON_DeleteItemFromObjectCaseSensitive(row.args.get(), "utterance");
    for (auto *v = row.args->child; v; v = v->next)
        require(v->string[0] != '_');
    c.args = row.args.get();
    c.effect = effect(c.name, c.args);
    canonicalize(c.args, row.wire);
    c.canonical = "[\"" + c.name + "\"," + row.wire + "]";
    return row;
}
inline Node assistant(const string &content, const std::vector<Item> &items) {
    auto msg = object();
    put(msg.get(), "role", "assistant");
    put(msg.get(), "content", content);
    if (!items.empty()) {
        auto all = array();
        for (const auto &row : items) {
            auto call = object(), fn = object();
            put(call.get(), "type", "function");
            put(call.get(), "id", row.call.id);
            put(fn.get(), "name", row.call.name);
            put(fn.get(), "arguments", row.wire);
            put(call.get(), "function", std::move(fn));
            push(all.get(), std::move(call));
        }
        put(msg.get(), "tool_calls", std::move(all));
    }
    return msg;
}
inline void respond(cJSON *messages, const string &id, const string &content) {
    auto msg = object();
    put(msg.get(), "role", "tool");
    put(msg.get(), "tool_call_id", id);
    put(msg.get(), "content", content);
    push(messages, std::move(msg));
}
inline bool pending(const string &s) {
    return s == "review" || s == "queued" || s == "pc_wait";
}
struct Receipt {
    string state, json, note;
    bool withheld = false;
};
inline Receipt denied(const string &reason) {
    auto p = object();
    put(p.get(), "state", "failed");
    put(p.get(), "dispatched", hold(cJSON_CreateBool(0)));
    put(p.get(), "error", prefix(reason, 512));
    return {"failed", encode(p.get()), prefix(reason, 512), true};
}
inline Receipt receipt(const Call &c, const string &raw, bool restored = false) {
    auto result = parse(raw);
    auto *p = result.get();
    require(cJSON_IsObject(p));
    // Only the host's pre-dispatch barrier may authorize a fresh attempt.
    // A tool cannot label its own ambiguous failure safe to replay.
    if (!restored)
        cJSON_DeleteItemFromObjectCaseSensitive(p, "dispatched");
    auto state = str(p, "state");
    string note = str(p, "message");
    if (note.empty())
        note = str(p, "question");
    if (note.empty() && c.name == "go_ask")
        note = str(c.args, "question");
    const bool withheld = restored && state == "failed" && cJSON_IsFalse(field(p, "dispatched")) &&
                          !str(p, "error").empty();
    if (field(p, "state") && state != "done" && state != "failed" && !pending(state) &&
        !(c.name == "bash" && state == "nonzero")) {
        state = "unknown";
    } else if (field(p, "error") || cJSON_IsFalse(field(p, "ok"))) {
        state = "failed";
        if (!str(p, "error").empty())
            note = str(p, "error");
    } else if (c.name == "bash") {
        auto *rc = field(p, "exit_code");
        if (!cJSON_IsNumber(rc) || rc->valuedouble != rc->valueint || pending(state) ||
            (field(p, "timed_out") && !cJSON_IsBool(field(p, "timed_out"))) ||
            (field(p, "truncated") && !cJSON_IsBool(field(p, "truncated"))))
            state = "unknown";
        else if (rc->valueint != 0 || cJSON_IsTrue(field(p, "timed_out")))
            state = "nonzero";
        else if (cJSON_IsTrue(field(p, "truncated")))
            state = "failed"; // Exit status is known, the required observation is incomplete.
        else if (state.empty())
            state = "done";
    } else if (state.empty() && !field(p, "state")) {
        const bool review = c.name == "go_ask" || (c.effect && c.name == "go_files" && field(p, "id"));
        const bool mustConfirm = c.effect || c.name == "write_file" || c.name == "open_app" ||
                                 c.name == "tap_control" || c.name == "screen_back" ||
                                 c.name == "return_home";
        state = review ? "review" : mustConfirm && !cJSON_IsTrue(field(p, "ok")) ? "unknown" : "done";
    }
    // Persist the decision, too. In particular, a malformed tool claiming
    // "skipped" must not become an eligible retry on checkpoint restore.
    if (state == "unknown")
        return {"unknown", R"({"state":"unknown","error":"无有效回执，未自动重试"})", ""};
    auto output = encode(p);
    if (output.size() > max_feedback) {
        if (c.name == "bash" && state == "done")
            state = "failed";
        auto brief = object();
        put(brief.get(), "truncated", hold(cJSON_CreateBool(1)));
        put(brief.get(), "state", state);
        for (auto key : {"id", "message", "error", "question", "exit_code", "timed_out"}) {
            if (auto *v = field(p, key)) {
                if (cJSON_IsNumber(v) || cJSON_IsBool(v))
                    put(brief.get(), key, hold(cJSON_Duplicate(v, 1)));
                else if (cJSON_IsString(v))
                    put(brief.get(), key, prefix(text(v), 192));
            }
        }
        put(brief.get(), "preview", prefix(output, 3000));
        output = encode(brief.get());
    }
    return {state, std::move(output), prefix(note, 2048), withheld};
}

class Turn {
    cJSON *request, *messages;
    const Hooks &h;
    Limits limit;
    Result out;
    Clock::time_point deadline;
    std::map<string, Receipt> writes;
    std::set<string> allowed;
    bool unresolved = false;
    int corrections = 0;
    // Bounded history of observations, not provider call IDs. Detect short
    // cycles (A A, A B A B, etc.) only while results also stay unchanged.
    struct Observation {
        string key, reason, output;
        bool operator==(const Observation &rhs) const {
            return key == rhs.key && reason == rhs.reason && output == rhs.output;
        }
    };
    std::deque<Observation> recent;
    string blockedCycle;
    string lastCommand;
    Receipt commandResult;

    bool stalled(const Call &c, const string &barrier) const {
        // Two withheld calls are not two observations of the underlying
        // tool. Recheck the host gate if the reason changes or clears.
        const auto reason = prefix(barrier, 512);
        size_t n = recent.size();
        for (size_t len = 1; len * 2 <= n; ++len) {
            if (recent[n - len].key != c.canonical || recent[n - len].reason != reason)
                continue;
            if (std::equal(recent.end() - 2 * len, recent.end() - len, recent.end() - len))
                return true;
        }
        return false;
    }
    static bool scratch(const Call &c) {
        return c.name == "bash" || c.name == "write_file";
    }
    static constexpr const char *noProgress =
        "相同调用已得到相同结果，未重复执行。请核对回执，更正参数或换用其他可用工具。";
    void remember(const Call &c, const Receipt &r) {
        if (r.state == "skipped" || r.state == "unknown" || pending(r.state))
            return;
        if (r.withheld && r.note == noProgress) {
            if (blockedCycle == c.canonical)
                stop("failed", "工具调用重复且没有新进展，已停止");
            blockedCycle = c.canonical;
            return;
        }
        blockedCycle.clear();
        if (r.state == "done" && c.effect)
            writes.emplace(c.canonical, r);
        // Don't run the identical successful shell command twice. A repair
        // or a different command invalidates this single-entry cache.
        if (scratch(c) && !r.withheld) {
            lastCommand = r.state == "done" ? c.canonical : "";
            commandResult = r;
        }
        string observed;
        canonicalize(parse(r.json).get(), observed);
        recent.push_back({c.canonical, r.withheld ? r.note : string{}, std::move(observed)});
        if (recent.size() > 6)
            recent.pop_front();
    }

    int remaining() const {
        return static_cast<int>(
            std::chrono::duration_cast<std::chrono::milliseconds>(deadline - Clock::now()).count());
    }
    bool stop(const string &state, const string &note) {
        if (out.state.empty()) {
            out.state = state;
            out.text = note;
        }
        return false;
    }
    bool active() {
        if (!out.state.empty())
            return false;
        if (remaining() <= 0)
            return stop("timeout", "任务已到时，未继续执行");
        try {
            if (h.alive && !h.alive())
                return stop("cancelled", "任务已停止");
        } catch (...) {
            return stop("cancelled", "无法确认任务仍有效");
        }
        return true;
    }
    bool log(const Call &c, const string &state, const string &body) {
        if (!h.event)
            return true;
        try {
            h.event(c, state, body);
            return true;
        } catch (...) {
            stop("unknown", "无法确认执行记录，请先核对任务，未自动重试");
            return false;
        }
    }
    void finish(const Call &c, const Receipt &r) {
        if (r.state == "unknown") {
            stop("unknown", "工具执行结果未知，请先核对记录，未自动重试");
        } else if (r.state == "failed" || r.state == "nonzero") {
            unresolved = true;
            if (c.effect && !r.withheld)
                stop("failed", r.note.empty() ? "操作没有成功回执，已停止" : r.note);
        } else if (pending(r.state)) {
            stop(r.state, r.note.empty()
                              ? (r.state == "review" ? "等待确认" : "已排队，请在任务页查看结果")
                              : r.note);
        }
    }

    // Recover only the suffix after the last user frame. A saved output is
    // authoritative for this turn. Never replay a missing write receipt.
    void restore() {
        auto *last = messages->child;
        for (auto *x = last; x; x = x->next)
            if (str(x, "role") == "user")
                last = x;
        require(last && str(last, "role") == "user");
        auto *msg = last->next;
        while (msg && out.state.empty()) {
            require(str(msg, "role") == "assistant");
            auto *calls = field(msg, "tool_calls");
            if (!calls || (cJSON_IsArray(calls) && !calls->child)) {
                const auto answer = str(msg, "content");
                require(!msg->next && !blank(answer));
                if (unresolved)
                    stop("failed", "工具未执行完成，请查看记录");
                else
                    stop("done", answer);
                return;
            }
            require(cJSON_IsArray(calls));
            if (++out.steps > limit.max_steps || cJSON_GetArraySize(calls) > limit.max_batch) {
                stop("limit", "恢复的历史超过本轮上限");
                return;
            }
            msg = msg->next;
            int i = 0;
            unresolved = false;
            std::set<string> ids;
            for (auto *x = calls->child; x; x = x->next) {
                auto row = decode(x, out.steps, ++i);
                const Call &c = row.call;
                if (!ids.emplace(c.id).second || ++out.calls > limit.max_calls || !msg ||
                    str(msg, "role") != "tool" || str(msg, "tool_call_id") != c.id) {
                    stop("unknown", "历史缺少完整工具回执，未重放");
                    return;
                }
                const auto raw = str(msg, "content");
                if (str(parse(raw).get(), "state") == "skipped") {
                    // e.g. a sibling after a paused go_ask. Never treat it
                    // as an executed write, or replay it without a new call.
                    unresolved = true;
                } else {
                    auto r = receipt(c, raw, true);
                    remember(c, r);
                    finish(c, r);
                    if (!out.state.empty())
                        return;
                }
                msg = msg->next;
            }
        }
    }

    bool prepare(const cJSON *calls, std::vector<Item> &items) {
        const int n = cJSON_GetArraySize(calls);
        if (n > limit.max_batch || n > limit.max_calls - out.calls) {
            return stop("limit", "工具批次超过本轮上限，未执行");
        }
        std::set<string> ids;
        // Validate every call before dispatching any action in this batch.
        for (auto *entry = calls->child; entry; entry = entry->next) {
            try {
                items.push_back(decode(entry, out.steps, static_cast<int>(items.size() + 1)));
            } catch (const InvalidProposal &) {
                return false;
            }
            const auto &c = items.back().call;
            require(ids.emplace(c.id).second);
            if (!allowed.count(c.name))
                return false;
            // Provider IDs belong to one assistant message. Consecutive
            // responses can reuse call_0. Receipts are keyed by the payload.
        }
        return true;
    }
    void batch(const std::vector<Item> &items, const string &content) {
        const int n = static_cast<int>(items.size());
        auto message = assistant(content, items);
        if (encode(messages).size() + encode(message.get()).size() + n * (max_feedback + 512) >
            max_history) {
            stop("limit", "会话上下文过长，未执行新操作");
            return;
        }
        push(messages, std::move(message));
        out.calls += n;
        unresolved = false;
        bool journal = true;
        for (const auto &row : items) {
            const Call &c = row.call;
            Receipt r = {"skipped", R"({"state":"skipped","error":"前序操作未完成，本项未执行"})", ""};
            string state;
            const bool ready = active() && !unresolved;
            if (journal)
                journal = log(c, "running", "{}");
            if (journal && ready && active()) {
                auto reused = writes.find(c.canonical);
                string reason;
                try {
                    if (h.blocked)
                        reason = h.blocked(c);
                } catch (...) {
                    reason = "无法核对本步权限，未执行";
                    stop("failed", reason);
                }
                if (!out.state.empty()) {
                    r = denied(reason);
                } else if (stalled(c, reason)) {
                    r = denied(noProgress);
                } else if (!reason.empty()) {
                    r = denied(reason);
                } else if (reused != writes.end() || lastCommand == c.canonical) {
                    r = reused != writes.end() ? reused->second : commandResult;
                    state = "reused";
                } else if (active()) {
                    try {
                        r = receipt(c, h.tool(c));
                    } catch (...) {
                        r = {"unknown", R"({"state":"unknown","error":"无有效回执，未自动重试"})", ""};
                    }
                }
            }
            if (state.empty())
                state = r.state;
            respond(messages, c.id, r.json);
            if (journal && h.settle) {
                try {
                    h.settle(c, state, messages);
                } catch (...) {
                    stop("unknown", "无法安全提交工具回执，未重放");
                    return;
                }
            } else if (journal)
                journal = log(c, state, r.json);
            remember(c, r);
            finish(c, r);
        }
    }

    void step(bool correcting = false) {
        if ((!correcting && out.steps + corrections >= limit.max_steps) ||
            encode(messages).size() > max_history) {
            stop("limit", "已达本轮步数或上下文上限");
            return;
        }
        if (!correcting)
            ++out.steps;
        const bool last = out.calls >= limit.max_calls;
        Node final(nullptr, cJSON_Delete);
        const cJSON *body = request;
        if (correcting) {
            // Keep the journal step contiguous. This additional model attempt
            // costs time, tokens and a generation slot, never a tool receipt.
            ++corrections;
            final = hold(cJSON_Duplicate(request, 1));
            auto *sys = cJSON_GetArrayItem(field(final.get(), "messages"), 0);
            require(str(sys, "role") == "system" && cJSON_IsString(field(sys, "content")));
            auto content = str(sys, "content") + invalidPlan;
            cJSON_DeleteItemFromObjectCaseSensitive(sys, "content");
            put(sys, "content", content);
            require(encode(final.get()).size() <= max_history);
            body = final.get();
        } else if (last) {
            final = hold(cJSON_Duplicate(request, 1));
            cJSON_DeleteItemFromObjectCaseSensitive(final.get(), "tools");
            cJSON_DeleteItemFromObjectCaseSensitive(final.get(), "tool_choice");
            body = final.get();
        }
        string response;
        if (!active())
            return;
        try {
            response = h.model(body, std::max(1, remaining()));
        } catch (...) {
            if (active())
                stop("failed", "模型请求失败，未重放本轮操作");
            return;
        }
        if (!active())
            return;
        auto root = parse(response);
        const auto *usage = field(field(root.get(), "usage"), "total_tokens");
        if (cJSON_IsNumber(usage) && usage->valuedouble >= 0 &&
            usage->valuedouble <= std::numeric_limits<int>::max() - out.tokens)
            out.tokens += usage->valueint;
        auto *choices = field(root.get(), "choices");
        if (model_error(root.get())) {
            stop("failed", "模型服务返回错误，未执行新操作");
            return;
        }
        if (!cJSON_IsArray(choices) || !choices->child) {
            stop("failed", "模型回复缺少候选内容");
            return;
        }
        auto *first = choices->child, *msg = field(first, "message");
        require(cJSON_IsObject(msg) && (!field(msg, "role") || str(msg, "role") == "assistant"));
        auto reason = str(first, "finish_reason");
        if (reason == "length") {
            stop("limit", "模型输出被截断，未执行不完整指令");
            return;
        }
        if (reason == "content_filter") {
            stop("failed", "模型回复被过滤，未执行新操作");
            return;
        }
        require(completedChoice(root.get()));
        const auto *calls = field(msg, "tool_calls");
        const string content = reply_text(msg);
        if (calls && calls->child) {
            if (allowed.empty()) {
                stop("failed", "本轮未启用工具，未执行新操作");
                return;
            }
            if (last) {
                stop("limit", "工具次数已用完");
                return;
            }
            std::vector<Item> items;
            if (prepare(calls, items)) {
                batch(items, content);
            } else if (out.state.empty()) {
                // No event, dispatch or settlement has happened. Never retry
                // a batch, a correction, a last step, or an ungated host.
                if (correcting || !h.blocked || calls->child->next ||
                    out.steps + corrections >= limit.max_steps || corrections >= 2) {
                    stop("failed", "工具名或参数格式无效，未执行新操作");
                    return;
                }
                unresolved = true;
                if (active())
                    step(true);
            }
        } else if (unresolved)
            stop("failed", "工具未执行完成，请查看记录");
        else {
            require(reason != "tool_calls");
            if (blank(content)) {
                stop("failed", "模型未返回正文，未自动重发");
                return;
            }
            if (out.calls && h.releaseWindow && h.releaseWindow()) {
                stop("failed", "当前应用仍在前台，尚未核实操作结果");
                return;
            }
            push(messages, assistant(content, {}));
            stop("done", content);
        }
    }

  public:
    Turn(cJSON *req, const Hooks &hooks, Limits bounds)
        : request(req), messages(field(req, "messages")), h(hooks), limit(bounds),
          deadline(Clock::now() + std::chrono::milliseconds(bounds.timeout_ms)) {}

    Result execute() {
        try {
            const auto model = str(request, "model");
            require(h.model && cJSON_IsObject(request) && cJSON_IsArray(messages) &&
                    (model == pinea_models::reason || model == pinea_models::text) &&
                    !cJSON_IsTrue(field(request, "stream")) && limit.max_steps >= 1 &&
                    limit.max_steps <= 128 && limit.max_calls >= 0 && limit.max_calls <= 256 &&
                    limit.max_batch >= 1 && limit.max_batch <= 16);
            const auto *tools = field(request, "tools");
            if (tools) {
                require(cJSON_IsArray(tools));
                for (auto *x = tools->child; x; x = x->next) {
                    string name = str(field(x, "function"), "name");
                    require(!name.empty() && allowed.emplace(name).second);
                }
            }
            require(allowed.empty() || (model == pinea_models::reason && h.tool));
            require(encode(request).size() <= max_history);
            restore();
            while (active()) {
                if (out.calls && !unresolved && h.verified) {
                    auto result = h.verified();
                    if (!blank(result)) {
                        stop("done", result);
                        break;
                    }
                }
                step();
            }
        } catch (...) {
            stop("failed", "任务或模型返回格式无效，已停止");
        }
        return std::move(out);
    }
};
} // namespace loop_detail

// Mutates only request.messages. Save that array privately if the caller needs
// to resume. Restore it only together with the matching turn ID and journal.
inline Result run(cJSON *request, const Hooks &hooks, Limits limits = {}) {
    return loop_detail::Turn(request, hooks, limits).execute();
}
} // namespace goagent
