// Script only the provider boundary. The real turn, admission policy,
// SQLite journal and local read-only tools run inside a disposable VM.
#include "../native/agent/runtime/session.hpp"
#include <cassert>
#include <filesystem>
using namespace native_agent;

namespace {
struct Script {
    static inline vector<string> replies, sent;
    string error;
    int retryAfter = 0;
    string operator()(const cJSON *request, int ms) {
        assert(ms > 0 && sent.size() < replies.size());
        auto copy = own(cJSON_Duplicate(request, 1));
        sent.push_back(pack(copy));
        return replies[sent.size() - 1];
    }
};
string call(const string &name, const string &args) {
    auto root = parse(
        R"({"choices":[{"finish_reason":"tool_calls","message":{"role":"assistant","tool_calls":[{"id":"turn","type":"function","function":{}}]}}]})");
    auto f = cJSON_GetObjectItemCaseSensitive(root.get(), "choices")->child;
    f = cJSON_GetObjectItemCaseSensitive(f, "message");
    f = cJSON_GetObjectItemCaseSensitive(f, "tool_calls")->child;
    f = cJSON_GetObjectItemCaseSensitive(f, "function");
    cJSON_AddStringToObject(f, "name", name.c_str());
    cJSON_AddStringToObject(f, "arguments", args.c_str());
    return pack(root);
}
const string goal = "agent-goal 先查看系统状态，再检查本次会话的运行日志。";
const string route = call("begin_task", R"({"checks":["system"]})");
const string invalidPlan = call("begin_task", R"({"checks":["unexpected_capability"]})");
const string answer = runtime68::finalText("已检查两项。");

void exercise(int number, vector<string> replies, bool done, vector<string> tools,
              const string &instruction = goal) {
    const string id = to_string(number);
    Script::replies = move(replies);
    Script::sent.clear();
    Store db;
    db.query(
        "INSERT INTO jobs(id,sid,kind,text,model,state,due,period,ts,verify) VALUES (?,1,'chat',?,'','running',0,0,1,4)",
        {id, instruction});
    db.query("INSERT INTO agent_resume(job,sid,cursor,context) VALUES(?,1,0,'')", {id});
    Job j(id);
    session::Turn turn(j);
    assert(turn.policy.logs && turn.policy.metrics);
    if (instruction != goal) {
        assert(turn.diagnosticsOnly);
        auto request = turn.request();
        const auto declared = cJSON_GetObjectItemCaseSensitive(request.get(), "tools");
        assert(cJSON_GetArraySize(declared) == 3);
        for (auto f = declared->child; f; f = f->next) {
            auto name = str(cJSON_GetObjectItemCaseSensitive(f, "function"), "name");
            assert(name == "go_info" || name == "go_log" || name == "go_ask");
        }
    }
    turn.execute<Script>();
    auto result = db.query("SELECT state,output FROM jobs WHERE id=?", {id})[0];
    auto steps = db.query("SELECT tool,state FROM agent_steps WHERE job=? ORDER BY seq,ord", {id});
    if (result["state"] != (done ? "done" : "failed") || steps.size() != tools.size())
        fprintf(stderr, "scenario %d: %s, %s, %zu requests, %zu steps\n", number,
                result["state"].c_str(), result["output"].c_str(), Script::sent.size(), steps.size());
    assert(result["state"] == (done ? "done" : "failed"));
    assert(steps.size() == tools.size() && Script::sent.size() == Script::replies.size());
    for (size_t i = 0; i < tools.size(); ++i)
        assert(steps[i]["tool"] == tools[i] && steps[i]["state"] == "done");
}
} // namespace

int main() {
    char tmp[] = "/tmp/repair.XXXXXX";
    assert(geteuid() != 0 && mkdtemp(tmp) && !chdir(tmp));
    const auto status = call("go_info", "{}"), logs = call("go_log", "{}");
    exercise(1, {route, status, logs, answer}, true, {"go_info", "go_log"});
    exercise(2, {invalidPlan, route, status, answer, logs, answer}, true, {"go_info", "go_log"});
    assert(Script::sent[1].find("checks 只能") != string::npos);
    assert(Script::sent[1].find("unexpected_capability") == string::npos);
    assert(Script::sent[4].find("日志") != string::npos);
    exercise(3, {invalidPlan, invalidPlan}, false, {});
    for (const string reason : {"length", "content_filter"}) {
        auto cut = R"({"choices":[{"finish_reason":")" + reason +
                   R"(","message":{"role":"assistant","content":"检查完成"}}]})";
        exercise(4 + (reason == "length"), {route, status, cut}, false, {"go_info"});
    }
    exercise(6, {route, status, answer, answer}, false, {"go_info"});
    exercise(7, {route, status, logs, answer}, true, {"go_info", "go_log"},
             goal + "只说明检查是否成功。");
    exercise(8, {route, logs, status, answer}, true, {"go_log", "go_info"},
             "agent-goal 请读取执行日志并查询可用存储；只说明结论。");
    exercise(9, {route, status, call("go_log", R"({"unexpected_private":"secret"})"), logs, answer},
             true, {"go_info", "go_log"});
    assert(Script::sent[3].find("未声明") != string::npos);
    assert(Script::sent[3].find("unexpected_private") == string::npos);
    assert(!chdir("/tmp"));
    std::filesystem::remove_all(tmp);
    puts("PASS 9 sessions: plan and tool repairs, missing proof, local checks, incomplete replies");
}
