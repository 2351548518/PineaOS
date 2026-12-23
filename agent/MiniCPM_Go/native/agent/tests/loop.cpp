// Offline only: g++ -std=c++17 -O2 -Wall -Wextra tests/loop.cpp -lcjson -o loop-test
#ifdef NDEBUG
#undef NDEBUG
#endif
#include "../runtime/loop.hpp"
#include <cassert>
#include <iostream>

using namespace goagent;
using namespace goagent::loop_detail;
using std::string;

static string answer(const string &body = "done") {
    return R"({"choices":[{"finish_reason":"stop","message":{"role":"assistant","content":")" + body +
           R"("}}],"usage":{"total_tokens":7}})";
}
static string invoke(const string &id, const string &tool, const string &args = "{}") {
    return R"({"type":"function","id":")" + id + R"(","function":{"name":")" + tool +
           R"(","arguments":)" + args + "}}";
}
static string actions(const std::vector<string> &calls) {
    string out =
        R"({"choices":[{"finish_reason":"tool_calls","message":{"content":null,"tool_calls":[)";
    for (auto &c : calls) {
        if (out.back() != '[')
            out += ',';
        out += c;
    }
    return out + R"(]}}]})";
}
static Node request() {
    auto p = parse(
        R"({"model":"MiniCPM5-2B","messages":[{"role":"system","content":"local test"},{"role":"user","content":"demo"}],"tools":[]})");
    for (string name :
         {"go_info", "go_files", "go_exec", "go_code", "go_log", "go_ask", "go_skill", "go_memory"})
        push(field(p.get(), "tools"),
             parse(R"({"type":"function","function":{"name":")" + name + "\"}}"));
    return p;
}
struct Mock {
    Node body = request();
    Hooks h;
    std::vector<string> responses, events, executed;
    int requests = 0;
    bool alive = true;
    Mock() {
        h.alive = [this] { return alive; };
        h.model = [this](const cJSON *req, int ms) {
            assert(ms > 0 && cJSON_IsArray(field(req, "messages")));
            assert(requests < static_cast<int>(responses.size()));
            return responses[requests++];
        };
        h.event = [this](const Call &c, const string &s, const string &r) {
            assert(c.step >= 1 && c.ordinal >= 1 && !c.id.empty() && c.args && !c.canonical.empty());
            assert(cJSON_IsObject(parse(r).get()));
            events.push_back(c.id + ":" + s);
        };
        h.tool = [this](const Call &c) {
            assert(events.back() == c.id + ":running");
            executed.push_back(c.name);
            return R"({"state":"done","message":"ok"})";
        };
    }
    Result run_once(Limits lim = {}) {
        return goagent::run(body.get(), h, lim);
    }
    cJSON *history() {
        return field(body.get(), "messages");
    }
};
static const string write1 =
    invoke("a", "go_files", R"({"op":"append","name":"x.md","text":"x","utterance":"untrusted"})");
static const string write2 =
    invoke("b", "go_files", R"("{\"text\":\"x\",\"name\":\"x.md\",\"op\":\"append\"}")");

static void conversation() {
    Mock m;
    m.responses = {actions({write1, invoke("l", "go_files", R"({"op":"list"})")}),
                   actions({write2, invoke("i", "go_info")}), answer("complete")};
    auto a = m.run_once();
    assert(a.state == "done" && a.steps == 3 && a.calls == 4 && a.tokens == 7 && a.text == "complete");
    assert((m.executed == std::vector<string>{"go_files", "go_files", "go_info"}));
    assert((m.events == std::vector<string>{"a:running", "a:done", "l:running", "l:done", "b:running",
                                            "b:reused", "i:running", "i:done"}));
    assert(cJSON_GetArraySize(m.history()) == 9);
    assert(str(cJSON_GetArrayItem(m.history(), 3), "tool_call_id") == "a");
    assert(str(cJSON_GetArrayItem(m.history(), 4), "tool_call_id") == "l");
    assert(encode(m.history()).find("untrusted") == string::npos);
    auto b = m.run_once();
    assert(b.state == "done" && b.text == "complete" && m.requests == 3 && m.executed.size() == 3);
    // A new user turn is independent and can ask for that same write explicitly.
    push(m.history(), parse(R"({"role":"user","content":"repeat"})"));
    m.responses.push_back(actions({write1}));
    m.responses.push_back(answer());
    assert(m.run_once().state == "done" && m.executed.size() == 4);
}
static void declared_tools() {
    Mock m;
    m.responses = {actions({invoke("e", "go_exec", R"({"command":"status"})"),
                            invoke("c", "go_code", R"json({"name":"x.py","code":"print(1)"})json"),
                            invoke("l", "go_log"), invoke("q", "go_skill", R"({"op":"list"})")}),
                   actions({invoke("m", "go_memory", R"({"op":"get","id":3})"),
                            invoke("r", "go_files", R"({"op":"read","name":"a"})"),
                            invoke("f", "go_files", R"({"name":"a","op":"create"})")}),
                   answer()};
    m.h.tool = [&](const Call &c) {
        // Command and code tools must be runnable again after a repair.
        // Only the explicit create is deduplicated by its canonical arguments.
        assert(c.effect == (c.id == "f"));
        m.executed.push_back(c.name);
        return R"({"ok":true})";
    };
    assert(m.run_once().state == "done" && m.executed.size() == 7);
    Mock text;
    text.body = parse(R"({"model":"MiniCPM5-1B","messages":[{"role":"user","content":"hello"}]})");
    text.responses = {answer()};
    assert(text.run_once().state == "done");
}
static void map_messages() {
    auto text = [](const string &wire, const string &expected, const string &status = "done") {
        Mock m;
        m.body = parse(R"({"model":"MiniCPM5-1B","messages":[{"role":"user","content":"4+5"}]})");
        m.responses = {wire};
        auto r = m.run_once();
        assert(r.state == status && m.requests == 1 && m.executed.empty());
        assert(r.text.find("private") == string::npos);
        assert(encode(m.history()).find("private") == string::npos);
        if (status == "done") {
            assert(r.text == expected);
            assert(m.run_once().text == expected && m.requests == 1);
        } else
            assert(r.text.find(expected) != string::npos);
    };
    text(
        R"({"error":null,"choices":[{"finish_reason":"stop","message":{"role":"assistant","content":"9"}}]})",
        "9");
    text(
        R"({"choices":[{"message":{"content":[{"type":"text","text":"答"},{"type":"text","text":"9"}]}}]})",
        "答9");
    text(answer(R"(  <think>private</think>\n9)"), "9");
    text(answer("<think>private</think>"), "未返回正文", "failed");
    text(answer("<think>private"), "未返回正文", "failed");
    text(R"({"error":{"message":"private"},"choices":[{"message":{"content":"pretend"}}]})",
         "服务返回错误", "failed");
    text(R"({"choices":[]})", "缺少候选", "failed");
    text(R"({"choices":[{"finish_reason":"content_filter","message":{"content":"private"}}]})", "过滤",
         "failed");
    text(R"({"choices":[{"message":{"reasoning_content":"private","content":null}}]})", "未返回正文",
         "failed");
    text(R"({"choices":[{"message":{"content":"pretend","function_call":{"name":"write"}}}]})",
         "格式无效", "failed");
    text(R"({"choices":[{"message":{"content":[{"type":"image_url","text":"private"}]}}]})", "格式无效",
         "failed");
    text(actions({write1}), "未启用工具", "failed");
    Mock invalid;
    invalid.responses = {R"({"error":{"message":"private"},"choices":[{"message":{"tool_calls":[)" +
                         write1 + R"(]}}]})"};
    assert(invalid.run_once().state == "failed" && invalid.executed.empty());
    Mock interrupted;
    interrupted.h.model = [&](const cJSON *, int) {
        if (++interrupted.requests == 1)
            return actions({write1});
        throw std::runtime_error("private transport error");
    };
    assert(interrupted.run_once().state == "failed");
    assert(interrupted.requests == 2 && interrupted.executed.size() == 1);
}
static void budgets() {
    Mock steps;
    steps.responses = {actions({invoke("a", "go_info")})};
    assert(steps.run_once({1, 24, 4, 86000}).state == "limit");
    Mock batch;
    batch.responses = {actions({write1, write2})};
    assert(batch.run_once({12, 24, 1, 86000}).state == "limit" && batch.executed.empty());
    Mock calls;
    calls.responses = {actions({write1, write2})};
    assert(calls.run_once({12, 1, 4, 86000}).state == "limit" && calls.executed.empty());
    Mock last;
    last.h.model = [&](const cJSON *req, int) {
        if (last.requests++ == 0)
            return actions({write1});
        assert(!field(req, "tools"));
        return answer();
    };
    assert(last.run_once({12, 1, 4, 86000}).state == "done" && field(last.body.get(), "tools"));
    Mock timeout;
    assert(timeout.run_once({12, 24, 4, 0}).state == "timeout" && timeout.requests == 0);
    Mock off;
    off.alive = false;
    assert(off.run_once().state == "cancelled" && off.requests == 0);
}
static void errors() {
    for (auto invalid :
         {invoke("a", "go_info"), invoke("b", "not_registered"),
          invoke("b", "go_info", R"({"_sid":"9"})"),
          invoke("b", "go_files", R"({"op":"read","op":"append"})"),
          invoke("b", "go_info", R"({"arg":"a\u0000b"})"), invoke("b", "go_info", R"("{}tail")")}) {
        Mock m;
        m.responses = {actions({write1, invalid})};
        assert(m.run_once().state == "failed" && m.executed.empty() && m.events.empty());
    }
    Mock short_output;
    short_output.responses = {
        R"({"choices":[{"finish_reason":"length","message":{"content":"partial"}}]})"};
    assert(short_output.run_once().state == "limit");
    Mock bad;
    bad.responses = {actions({write1, write2})};
    bad.h.tool = [](const Call &) -> string { throw std::runtime_error("private reason"); };
    auto lost = bad.run_once();
    assert(lost.state == "unknown" && lost.text.find("private") == string::npos);
    assert(bad.events.back() == "b:skipped" && cJSON_GetArraySize(bad.history()) == 5);
    assert(bad.run_once().state == "unknown" && bad.requests == 1);
    Mock journal;
    journal.responses = {actions({write1})};
    journal.h.event = [](const Call &, const string &, const string &) {
        throw std::runtime_error("db");
    };
    assert(journal.run_once().state == "unknown" && journal.executed.empty());
    Mock stop;
    stop.responses = {actions({write1, invoke("b", "go_code")})};
    stop.h.tool = [&](const Call &) {
        stop.alive = false;
        return R"({"ok":true})";
    };
    assert(stop.run_once().state == "cancelled" && stop.events.back() == "b:skipped");
}
static void recovery() {
    // Some providers restart short IDs for each response. Never confuse a
    // new payload with a committed write under an earlier tool_call_id.
    Mock repeated;
    repeated.responses = {
        actions({write1}),
        actions({invoke("a", "go_files", R"({"op":"append","name":"x.md","text":"y"})")}),
        actions({write1}), answer()};
    assert(repeated.run_once().state == "done");
    assert(repeated.executed.size() == 2 && repeated.events.back() == "a:reused");
    assert(repeated.run_once().state == "done" && repeated.executed.size() == 2);
    Mock m;
    m.responses = {actions({write1, invoke("q", "go_ask", R"({"question":"Which?"})")}),
                   actions({write2}), answer()};
    m.h.tool = [&](const Call &c) {
        m.executed.push_back(c.name);
        return c.name == "go_ask" ? R"({"state":"review"})" : R"({"state":"done"})";
    };
    const auto r = m.run_once();
    assert(r.state == "review" && r.text == "Which?" && m.requests == 1);
    assert(m.run_once().state == "review" && m.requests == 1);
    auto *question = cJSON_GetArrayItem(m.history(), 4);
    cJSON_DeleteItemFromObjectCaseSensitive(question, "content");
    put(question, "content", R"({"state":"done","answer":"first"})");
    assert(m.run_once().state == "done" && m.executed.size() == 2 && m.events.back() == "b:reused");
    Mock crash;
    crash.responses = {actions({write1}), answer()};
    assert(crash.run_once().state == "done");
    cJSON_DeleteItemFromArray(crash.history(), 4);
    cJSON_DeleteItemFromArray(crash.history(), 3);
    assert(crash.run_once().state == "unknown" && crash.executed.size() == 1 && crash.requests == 2);
}
static void add_window_tools(Mock &m) {
    for (string name : {"open_app", "read_screen", "tap_control", "return_home"})
        push(field(m.body.get(), "tools"),
             parse(R"({"type":"function","function":{"name":")" + name + "\"}}"));
}
static void release_window() {
    Mock m;
    add_window_tools(m);
    bool open = false;
    int checks = 0;
    m.h.releaseWindow = [&] {
        ++checks;
        return open;
    };
    m.h.tool = [&](const Call &c) {
        assert(m.events.back() == c.id + ":running");
        m.executed.push_back(c.name);
        if (c.name == "open_app")
            open = true;
        else {
            assert(open && c.name == "return_home" && c.id == "explicit");
            assert(encode(c.args) == "{}");
            open = false;
        }
        return R"({"state":"done"})";
    };
    std::vector<string> persisted;
    m.h.settle = [&](const Call &c, const string &state, const cJSON *history) {
        // A change of foreground must correspond to a real model call.
        auto last = cJSON_GetArrayItem(history, cJSON_GetArraySize(history) - 1);
        assert(str(last, "role") == "tool" && str(last, "tool_call_id") == c.id);
        assert(state == "done" && str(parse(str(last, "content")).get(), "state") == "done");
        persisted.push_back(c.id);
    };
    m.responses = {actions({invoke("app", "open_app")}), actions({invoke("explicit", "return_home")}),
                   answer("verified")};
    const auto r = m.run_once();
    assert(r.state == "done" && r.text == "verified" && r.calls == 2 && r.steps == 3);
    assert(!open && checks == 1 && m.requests == 3);
    assert((m.executed == std::vector<string>{"open_app", "return_home"}));
    assert((m.events == std::vector<string>{"app:running", "explicit:running"}));
    assert((persisted == std::vector<string>{"app", "explicit"}));
    assert(m.run_once().state == "done" && checks == 1 && m.executed.size() == 2 && m.requests == 3);

    Mock pending;
    add_window_tools(pending);
    pending.responses = {actions({invoke("app", "open_app")}), answer("premature")};
    pending.h.releaseWindow = [] { return true; };
    assert(pending.run_once().state == "failed" && pending.requests == 2 &&
           pending.executed.size() == 1);
    assert(encode(pending.history()).find("premature") == string::npos);
    assert(encode(pending.history()).find("return_home") == string::npos);

    Mock closed;
    add_window_tools(closed);
    closed.h.releaseWindow = [] { return false; };
    closed.responses = {answer()};
    assert(closed.run_once().state == "done" && closed.executed.empty());
    Mock unavailable;
    unavailable.h.releaseWindow = [] {
        assert(false);
        return true;
    };
    unavailable.responses = {answer()};
    assert(unavailable.run_once().state == "done" && unavailable.executed.empty());
    Mock exhausted;
    add_window_tools(exhausted);
    exhausted.h.releaseWindow = [] {
        assert(false);
        return true;
    };
    exhausted.responses = {answer()};
    assert(exhausted.run_once({3, 0, 1, 5000}).state == "done" && exhausted.executed.empty());
}
static void unknown_window_receipt() {
    for (bool home : {false, true}) {
        Mock m;
        add_window_tools(m);
        int checks = 0;
        m.h.releaseWindow = [&] {
            ++checks;
            return true;
        };
        m.responses = {home ? actions({invoke("leave", "return_home")})
                            : actions({invoke("tap", "tap_control"), invoke("extra", "return_home")})};
        m.h.tool = [&](const Call &c) {
            m.executed.push_back(c.name);
            return R"({"state":"unknown","error":"receipt missing"})";
        };
        const auto result = m.run_once();
        assert(result.state == "unknown" && result.text != "premature");
        assert(m.requests == 1 && checks == 0);
        assert(m.executed.size() == 1 && m.executed.front() == (home ? "return_home" : "tap_control"));
        assert(m.events[1] == (home ? "leave:unknown" : "tap:unknown"));
        if (!home)
            assert(m.events.back() == "extra:skipped");
        // Reloading the transcript cannot turn an ambiguous effect into an
        // automatically repeated UI operation or a fresh model round.
        assert(m.run_once().state == "unknown" && m.requests == 1 && m.executed.size() == 1);
    }
    Mock disk;
    add_window_tools(disk);
    disk.h.releaseWindow = [] { return true; };
    disk.responses = {actions({invoke("leave", "return_home")})};
    disk.h.settle = [](const Call &, const string &, const cJSON *) {
        throw std::runtime_error("disk");
    };
    assert(disk.run_once().state == "unknown" && disk.requests == 1 && disk.executed.size() == 1);
}
static void policy_barrier() {
    Mock m;
    m.h.blocked = [](const Call &c) { return c.id == "a" ? "先核对工作区" : ""; };
    m.responses = {actions({write1, invoke("skip", "go_info")}),
                   actions({invoke("ls", "go_files", R"({"op":"list"})")}), actions({write2}),
                   answer("repaired")};
    assert(m.run_once({2, 10, 4, 86000}).state == "limit");
    assert((m.executed == std::vector<string>{"go_files"}));
    assert((m.events == std::vector<string>{"a:running", "a:failed", "skip:running", "skip:skipped",
                                            "ls:running", "ls:done"}));
    auto denied = parse(str(cJSON_GetArrayItem(m.history(), 3), "content"));
    assert(cJSON_IsFalse(field(denied.get(), "dispatched")) &&
           str(denied.get(), "error") == "先核对工作区");
    // A preflight refusal is not a completed effect, even after a checkpoint.
    assert(m.run_once().state == "done" && m.executed.size() == 2 && m.events.back() == "b:done");
    assert(m.run_once().text == "repaired" && m.requests == 4);
    Mock blocked;
    blocked.responses = {actions({write1}), answer("invented")};
    blocked.h.blocked = [](const Call &) { return "unavailable"; };
    assert(blocked.run_once().state == "failed" && blocked.executed.empty());
    assert(encode(blocked.history()).find("invented") == string::npos);
    Mock spoofed;
    spoofed.responses = {actions({write1})};
    spoofed.h.tool = [](const Call &) {
        return R"({"state":"failed","error":"denied","dispatched":false})";
    };
    assert(spoofed.run_once().state == "failed" && spoofed.requests == 1);
    assert(encode(spoofed.history()).find("dispatched") == string::npos);
    assert(spoofed.run_once().state == "failed" && spoofed.requests == 1);
    Mock cancelled;
    cancelled.responses = {actions({write1})};
    cancelled.h.blocked = [&](const Call &) {
        cancelled.alive = false;
        return "";
    };
    assert(cancelled.run_once().state == "cancelled" && cancelled.executed.empty());
    Mock exception;
    exception.responses = {actions({write1})};
    exception.h.blocked = [](const Call &) -> string { throw std::runtime_error("private"); };
    assert(exception.run_once().state == "failed" && exception.executed.empty());
    assert(exception.events.back() == "a:failed" &&
           encode(exception.history()).find("private") == string::npos);
    for (auto invalid : {"{}", R"({"state":"skipped"})"}) {
        Mock missing;
        missing.responses = {actions({write1})};
        missing.h.tool = [&](const Call &) { return invalid; };
        assert(missing.run_once().state == "unknown" && missing.events.back() == "a:unknown");
        assert(missing.run_once().state == "unknown" && missing.requests == 1);
    }
}
static void no_progress() {
    auto read = actions({invoke("x", "go_files", R"({"op":"read","name":"x.md"})")});
    auto same = actions({invoke("y", "go_files", R"({"name":"x.md","op":"read"})")});
    auto another = actions({invoke("z", "go_files", R"({"name":"y.md","op":"read"})")});
    Mock m;
    m.responses = {read, same, read, another, answer()};
    m.h.tool = [&](const Call &c) {
        m.executed.push_back(c.id);
        return c.id == "x" ? R"({"ok":true,"value":7})" : R"({"value":7,"ok":true})";
    };
    assert(m.run_once({2, 10, 1, 86000}).state == "limit");
    assert(m.run_once().state == "done");
    assert((m.executed == std::vector<string>{"x", "y", "z"}));
    assert(m.events[5] == "x:failed" && m.events.back() == "z:done");
    Mock cyclic;
    cyclic.responses = {read, another, same, another, read, same};
    assert(cyclic.run_once({5, 10, 1, 86000}).state == "limit" && cyclic.executed.size() == 4);
    auto stopped = cyclic.run_once();
    assert(stopped.state == "failed" && stopped.text.find("没有新进展") != string::npos);
    assert(cyclic.requests == 6 && cyclic.executed.size() == 4);
    assert(cyclic.run_once().state == "failed" && cyclic.requests == 6);
    Mock changes;
    changes.responses = {read, same, read, same, answer()};
    changes.h.tool = [&](const Call &c) {
        changes.executed.push_back(c.name);
        return R"({"observation":)" + std::to_string(changes.executed.size()) + "}";
    };
    assert(changes.run_once().state == "done" && changes.executed.size() == 4);
    Mock denied;
    denied.responses = {read, same, same, read};
    denied.h.blocked = [](const Call &) { return "unavailable"; };
    assert(denied.run_once().state == "failed" && denied.requests == 4 && denied.executed.empty());

    // An old refusal cannot prevent a later *permitted* proposal from
    // obtaining its first receipt. Includes recovery from a checkpoint.
    Mock ready;
    ready.responses = {read, same, read, answer()};
    int checks = 0;
    ready.h.blocked = [&](const Call &) { return ++checks <= 2 ? "unavailable" : ""; };
    assert(ready.run_once({2, 10, 1, 86000}).state == "limit");
    assert(ready.run_once().state == "done" && checks == 3 && ready.executed.size() == 1);
    Mock changed;
    changed.responses = {read, same, read, answer()};
    checks = 0;
    changed.h.blocked = [&](const Call &) { return ++checks <= 2 ? "wait" : "revoked"; };
    assert(changed.run_once().state == "failed" && changed.executed.empty());
    assert(encode(changed.history()).find("revoked") != string::npos);
}
static void invalid_proposal() {
    auto unknown = actions({invoke("bad", "invented_tool", R"({"payload":"private"})")});
    auto malformed = actions({invoke("bad", "go_info", R"("{private")")});
    auto valid = actions({invoke("new", "go_info")});
    auto gate = [](const Call &) { return ""; };
    for (auto &bad : {unknown, malformed}) {
        Mock m;
        m.h.blocked = gate;
        m.responses = {actions({write1}), bad, valid, answer("corrected")};
        m.h.model = [&](const cJSON *req, int) {
            assert(m.requests < 4);
            assert((m.requests == 2) == !repairHint(req).empty());
            assert(encode(req).find("private") == string::npos);
            if (m.requests == 2) {
                assert(cJSON_GetArraySize(field(req, "messages")) == 4);
                assert(m.executed.size() == 1 && m.events.size() == 2);
                assert(cJSON_GetArraySize(field(req, "tools")) == 8);
            }
            return m.responses[m.requests++];
        };
        auto result = m.run_once();
        assert(result.state == "done" && result.steps == 3 && result.calls == 2);
        assert((m.executed == std::vector<string>{"go_files", "go_info"}));
        assert((m.events == std::vector<string>{"a:running", "a:done", "new:running", "new:done"}));
        assert(repairHint(m.body.get()).empty());
        assert(encode(m.history()).find("bad") == string::npos);
        assert(m.run_once().state == "done" && m.requests == 4 && m.executed.size() == 2);
    }
    // A direct answer, even a confident one, cannot repair a rejected tool.
    for (auto &replacement : {malformed, answer("pretend")}) {
        Mock m;
        m.h.blocked = gate;
        m.responses = {unknown, replacement};
        assert(m.run_once().state == "failed" && m.requests == 2);
        assert(m.events.empty() && m.executed.empty() && cJSON_GetArraySize(m.history()) == 2);
    }
    Mock revoked;
    revoked.h.blocked = [](const Call &) { return "not currently allowed"; };
    revoked.responses = {unknown, actions({write1}), answer()};
    assert(revoked.run_once().state == "failed" && revoked.executed.empty());
    assert(revoked.events.back() == "a:failed");
    Mock limit;
    limit.h.blocked = gate;
    limit.responses = {unknown};
    assert(limit.run_once({1, 1, 1, 5000}).state == "failed" && limit.requests == 1);
    Mock consumed;
    consumed.h.blocked = gate;
    consumed.responses = {malformed, valid};
    assert(consumed.run_once({2, 2, 1, 5000}).state == "limit" && consumed.requests == 2);
    Mock cancelled;
    cancelled.h.blocked = gate;
    cancelled.h.model = [&](const cJSON *, int) {
        if (++cancelled.requests == 1)
            return malformed;
        cancelled.alive = false;
        return actions({write1});
    };
    assert(cancelled.run_once().state == "cancelled" && cancelled.events.empty());
    for (auto &bad : {actions({write1, invoke("bad", "unknown")}),
                      actions({invoke("bad", "go_info", R"({"_sid":"privileged"})")}),
                      actions({invoke("", "go_info")})}) {
        Mock denied;
        denied.responses = {bad};
        denied.h.blocked = gate;
        assert(denied.run_once().state == "failed" && denied.requests == 1 && denied.events.empty());
    }
    Mock uncertain;
    uncertain.h.blocked = gate;
    uncertain.responses = {actions({write1})};
    uncertain.h.tool = [](const Call &) { return R"({"state":"unknown"})"; };
    assert(uncertain.run_once().state == "unknown" && uncertain.requests == 1);
    assert(uncertain.run_once().state == "unknown" && uncertain.requests == 1);
}
static void repair() {
    const auto run = actions({invoke("r", "bash", R"({"command":"python3 a.py"})")});
    Mock cut;
    push(field(cut.body.get(), "tools"), parse(R"({"type":"function","function":{"name":"bash"}})"));
    cut.responses = {run, answer()};
    cut.h.tool = [](const Call &) {
        return R"({"exit_code":0,"timed_out":false,"truncated":true,"stdout":"partial"})";
    };
    assert(cut.run_once().state == "failed");
    const auto edit = actions({invoke("w", "write_file", R"({"name":"a.py","content":"x=1"})")});
    Mock m;
    for (string name : {"bash", "write_file"})
        push(field(m.body.get(), "tools"),
             parse(R"({"type":"function","function":{"name":")" + name + "\"}}"));
    m.responses = {run, edit, run, run, answer()};
    m.h.tool = [&](const Call &c) -> string {
        m.executed.push_back(c.name);
        if (c.name == "write_file")
            return R"({"state":"done"})";
        if (m.executed.size() == 1)
            return R"({"exit_code":1,"stderr":"NameError","timed_out":false})";
        return R"({"exit_code":0,"timed_out":false})";
    };
    assert(m.run_once({3, 10, 1, 86000}).state == "limit");
    assert(m.events[1] == "r:nonzero" && m.events.back() == "r:done");
    assert(m.run_once().state == "done" && m.events.back() == "r:reused");
    assert((m.executed == std::vector<string>{"bash", "write_file", "bash"}));
    for (const auto bad :
         {R"({"state":"nonsense"})", R"({"state":null})", R"({"state":"unknown","error":"bad"})"}) {
        Mock broken;
        broken.responses = {actions({invoke("t", "go_info"), write1})};
        broken.h.tool = [&](const Call &c) {
            broken.executed.push_back(c.name);
            return bad;
        };
        assert(broken.run_once().state == "unknown" && broken.events.back() == "a:skipped");
        assert(broken.run_once().state == "unknown" && broken.requests == 1 &&
               broken.executed.size() == 1);
    }
}
static void oversized() {
    Mock m;
    m.responses = {actions({invoke("l", "go_log")}), answer()};
    m.h.tool = [](const Call &) { return "{\"id\":42,\"text\":\"" + string(19000, 'x') + "\"}"; };
    assert(m.run_once().state == "done");
    string value = str(cJSON_GetArrayItem(m.history(), 3), "content");
    assert(value.size() < 12000);
    auto result = parse(value);
    assert(cJSON_IsTrue(field(result.get(), "truncated")) && field(result.get(), "id")->valueint == 42);
}
int main() {
    Mock ready;
    ready.responses = {actions({invoke("s", "go_info")})};
    ready.h.verified = []() { return "verified"; };
    auto local = ready.run_once();
    assert(local.state == "done" && local.text == "verified" && ready.requests == 1);
    Mock pending;
    pending.responses = ready.responses;
    pending.h.verified = []() {
        assert(false);
        return "verified";
    };
    pending.h.tool = [](const Call &) { return R"({"state":"unknown"})"; };
    assert(pending.run_once().state == "unknown");
    conversation();
    declared_tools();
    map_messages();
    budgets();
    errors();
    recovery();
    oversized();
    release_window();
    unknown_window_receipt();
    policy_barrier();
    no_progress();
    repair();
    invalid_proposal();
    std::cout
        << "OK goagent: loop, tools, budgets, errors, recovery, truncation, foreground, unknown, barriers, cycles, repair\n";
}
