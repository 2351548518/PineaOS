// Script only the provider boundary. The real turn, admission policy,
// SQLite journal and local read-only tools run inside a disposable VM.
#include "../native/agent/runtime/session.hpp"
#include <cassert>
#include <filesystem>
#include <fstream>
#include <sys/wait.h>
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

// Replace only the socket boundary. Under the VM's nobody account execute
// the fixed in-tree test programs, never arbitrary input or model commands.
const vector<string> code = {"n=92\nd=0\necho $((n/d))\n", "n=92\nd=0+0\necho $((n/d))\n",
                             "n=92\nd=4\necho $((n/d))\n"};
int runs = 0;
Json shell(const string &wire) {
    auto input = parse(wire);
    const auto cmd = get(input, "command");
    const auto files = cJSON_GetObjectItemCaseSensitive(input.get(), "files");
    const auto body = str(files, "batch.sh");
    assert(find(code.begin(), code.end(), body) != code.end());
    assert(cmd == "wc -c < batch.sh" || cmd == "sh batch.sh");
    auto result = parse(R"({"timed_out":false,"truncated":false})");
    std::ofstream("batch.sh") << body;
    std::ifstream file("batch.sh", std::ios::binary | std::ios::ate);
    assert(file && file.tellg() == std::streamoff(body.size()));
    string text = to_string(body.size());
    int rc = 0;
    if (cmd == "sh batch.sh") {
        ++runs;
        auto pipe = popen("/bin/sh batch.sh 2>&1", "r");
        assert(pipe);
        text.clear();
        char b[256];
        while (fgets(b, sizeof b, pipe))
            text += b;
        int s = pclose(pipe);
        assert(s >= 0 && WIFEXITED(s));
        rc = WEXITSTATUS(s);
    }
    cJSON_AddNumberToObject(result.get(), "exit_code", rc);
    add(result, "stdout", rc ? "" : text);
    add(result, "stderr", rc ? text : "");
    cJSON_AddItemToObject(result.get(), "files", cJSON_Duplicate(files, 1));
    return result;
}
void segment() {
    Store db;
    const string prompt =
        "agent-goal 在临时目录编写脚本 batch.sh 并用 sh 运行，计算 92 除以 4，打印结果。再查看系统状态，检查会话日志。";
    db.query(
        "INSERT INTO jobs(id,sid,kind,text,model,state,due,period,ts,verify) VALUES (12,1,'chat',?,'','running',0,0,1,4)",
        {prompt});
    db.query("INSERT INTO agent_resume(job,sid,cursor,context) VALUES(12,1,0,'')");
    const auto run = call("bash", R"({"command":"sh batch.sh"})");
    auto edit = [](size_t i) {
        auto args = obj();
        add(args, "name", "batch.sh");
        add(args, "content", code.at(i));
        return call("write_file", pack(args));
    };
    Script::sent.clear();
    Script::replies = {edit(0),
                       run,
                       run,
                       edit(0),
                       run,
                       edit(1),
                       run,
                       edit(2),
                       run,
                       call("go_info", "{}"),
                       call("go_log", "{}"),
                       runtime68::finalText("23")};
    {
        Job j("12");
        session::Turn turn(j);
        assert(turn.script == "batch.sh" && turn.requestedRun && turn.policy.metrics &&
               turn.policy.logs);
        if (!turn.goalState.sealed)
            Script::replies.insert(Script::replies.begin(),
                                   call("begin_task", R"({"checks":["program","system"]})"));
        turn.execute<Script, shell>();
    }
    auto state = db.query("SELECT state,output FROM jobs WHERE id=12")[0];
    if (state["state"] != "queued")
        fprintf(stderr, "segment state %s: %s, runs %d, calls %zu\n", state["state"].c_str(),
                state["output"].c_str(), runs, Script::sent.size());
    assert(state["state"] == "queued" && runs == 3);
    db.query("UPDATE jobs SET state='running' WHERE id=12 AND state='queued'");
    {
        Job next("12");
        assert(next.cursor == 8 && next.round == 1);
        session::Turn restored(next);
        restored.execute<Script, shell>();
        assert(restored.runOK && restored.observedOutput == "23");
    }
    auto done = db.query("SELECT state,output FROM jobs WHERE id=12")[0];
    assert(done["state"] == "done" && done["output"].find("23") != string::npos);
    auto actions = db.query("SELECT tool,state FROM agent_steps WHERE job=12 ORDER BY seq,ord");
    assert(actions.size() == 9 && runs == 3 && Script::sent.size() == Script::replies.size());
    for (size_t i = 0; i < actions.size(); ++i)
        assert(actions[i]["state"] == (i == 1 || i == 4 ? "nonzero" : "done"));
    assert(actions[7]["tool"] == "go_info" && actions[8]["tool"] == "go_log");
    for (const auto &request : Script::sent)
        assert(!contains(request, {"failed_inputs", "frame_digest", "failure_kind"}));
    puts("PASS 9 steps across two workers, 3 real sh runs, 2 rejected repeats, output preserved");
}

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
    // An unchanged completed check should yield to the missing sibling.
    exercise(10, {route, status, status, logs, answer}, true, {"go_info", "go_log"});
    exercise(11, {route, logs, logs, status, answer}, true, {"go_log", "go_info"});
    const auto invented =
        call("begin_task", R"({"checks":["system"],"outputs":["/tmp/untrusted.dat"]})");
    exercise(13, {invented, route, logs, status, answer}, true, {"go_log", "go_info"});
    assert(Script::sent[1].find("untrusted.dat") == string::npos);
    exercise(14, {invented, invented}, false, {});
    segment();
    assert(!chdir("/tmp"));
    std::filesystem::remove_all(tmp);
    puts(
        "PASS 13 sessions: plan and tool repairs, missing proof, duplicate checks, incomplete replies");
}
