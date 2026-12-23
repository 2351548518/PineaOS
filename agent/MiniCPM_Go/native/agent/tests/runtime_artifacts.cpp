// Test invariant behaviour without a device, model, service or live credentials.
#include "../planning/objective.hpp"
#include "../runtime/dispatch.hpp"
#include "../runtime/policy.hpp"
#include "../verification/receipts.hpp"
#include "../tools/program_tools.hpp"
#include <cassert>
using namespace native_agent;
using namespace native_agent::runtime64;

static Json from(const std::string &s) {
    return native_agent::parse(s);
}
template <typename F> static bool rejects(F f) {
    try {
        f();
    } catch (const std::invalid_argument &) {
        return true;
    }
    return false;
}
int main() {
    auto exec = from(
        R"([{"role":"assistant","tool_calls":[{"id":"a","function":{"name":"bash"}}]},{"role":"tool","tool_call_id":"a","content":"{\"stdout\":\"actual\\n\",\"exit_code\":0,\"timed_out\":false,\"truncated\":false}"}])");
    assert(commandOutput(exec.get()) == "actual");
    string original;
    auto request = cJSON_GetArrayItem(exec.get(), 0);
    cJSON_AddStringToObject(request, "content", "invented");
    auto records = recap(exec.get(), original);
    assert(records.find("actual") != string::npos && records.find("invented") == string::npos);
    auto response = cJSON_GetArrayItem(exec.get(), 1);
    const auto before = str(response, "content");
    for (const string wrong : {R"("ok":false)", R"("dispatched":false)", R"("state":"failed")"}) {
        const auto contradictory = "{" + wrong + "," + before.substr(1);
        cJSON_ReplaceItemInObjectCaseSensitive(response, "content",
                                               cJSON_CreateString(contradictory.c_str()));
        assert(commandOutput(exec.get()).empty());
        assert(recap(exec.get(), original).find("actual") == string::npos);
    }
    cJSON_ReplaceItemInObjectCaseSensitive(response, "content", cJSON_CreateString(before.c_str()));
    cJSON_ReplaceItemInObjectCaseSensitive(response, "tool_call_id", cJSON_CreateString("z"));
    assert(commandOutput(exec.get()).empty());
    assert(rejects([&] { recap(exec.get(), original); }));
    cJSON_ReplaceItemInObjectCaseSensitive(response, "tool_call_id", cJSON_CreateString("a"));
    for (auto bad : {R"({"stdout":"partial","exit_code":0,"timed_out":false,"truncated":true})",
                     R"({"stdout":"stale","exit_code":1,"timed_out":false,"truncated":false})"}) {
        cJSON_ReplaceItemInObjectCaseSensitive(response, "content", cJSON_CreateString(bad));
        assert(commandOutput(exec.get()).empty());
    }
    auto expected = from(R"({"field":"mode","value":"B"})");
    auto prior = R"({"app":"t","rev":2,"mode":"A"})";
    assert(verifyTransition(prior, R"({"app":"t","rev":3,"mode":"B"})", expected.get()));
    for (auto bad : {R"({"app":"y","rev":3,"mode":"B"})", R"({"app":"t","rev":2,"mode":"B"})",
                     R"({"app":"t","rev":3,"mode":"A","page":4})"})
        assert(!verifyTransition(prior, bad, expected.get()));
    Policy local, describe, reverse;
    local.bind("读取本会话运行日志并检查系统状态", false, false);
    describe.bind("如何读取运行日志", true, false);
    assert(!local.missing({}).empty() && !local.missing({"go_info"}).empty());
    assert(!local.missing({"go_log"}).empty() && local.missing({"go_info", "go_log"}).empty());
    assert(describe.missing({}).empty());
    assert(local.waitMedia(true, true, true, false) && local.waitMedia(true, false, false, false));
    assert(!local.waitMedia(true, true, true, true));
    reverse.bind("先打开设置，再查看图片 a.jpg", false, true);
    assert(!reverse.waitMedia(true, false, false, false));
    assert(!backoff(2, 1, 10000, 0, false) && !backoff(0, 30, 60000, 0, false));
    assert(backoff(0, 4, 20000, 10, true) == 4 && !backoff(1, 3, 2000, 1, false));
    auto req = from(
        R"({"model":"MiniCPM5-2B","tools":[],"messages":[{"role":"system","content":"stub"},{"role":"user","content":"test"}]})");
    auto limited = from(
        R"([{"function":{"name":"open_app","description":"go_files go_duplex"}},{"function":{"name":"bash"}},{"function":{"name":"go_ask"}}])");
    auto allowed = producible(limited.get());
    assert(allowed == set<string>({"window", "device", "program", "shell", "artifact"}));
    auto restricted = route(req.get(), "open_app bash go_ask", allowed);
    Dispatch gate;
    gate.bind(cJSON_GetObjectItemCaseSensitive(restricted.get(), "tools"));
    for (auto &k : kinds()) {
        auto item = from("{\"checks\":[\"" + k.first + "\"]}");
        goagent::Call proposal;
        proposal.name = "begin_task";
        proposal.args = item.get();
        assert(gate.deny(proposal).empty() == bool(allowed.count(k.first)));
    }
    auto producers = from(
        R"([{"function":{"name":"go_files"}},{"function":{"name":"go_duplex"}},{"function":{"name":"go_vision"}},{"function":{"name":"go_skill"}},{"function":{"name":"go_log"}},{"function":{"name":"tap_control"}},{"function":{"name":"mcp_weather"}}])");
    auto extra = producible(producers.get());
    allowed.insert(extra.begin(), extra.end());
    assert(allowed.size() == kinds().size());
    auto routeRequest = route(req.get(), "shell", allowed);
    auto list = cJSON_GetObjectItemCaseSensitive(routeRequest.get(), "tools");
    assert(cJSON_GetArraySize(list) == 2);
    assert(cJSON_GetArraySize(cJSON_GetObjectItemCaseSensitive(req.get(), "tools")) == 0);
    Dispatch dispatch;
    dispatch.bind(list);
    // Validation must be independent of the lifetime of the temporary request.
    routeRequest.reset();
    auto data = from(
        R"({"checks":["program","shell","artifact","window","control","system","context","image","audio","workspace","extension"],"outputs":["result.csv"]})");
    goagent::Call choice;
    choice.name = "begin_task";
    choice.args = data.get();
    assert(dispatch.deny(choice).empty());
    choice.name = "go_ask";
    assert(!dispatch.deny(choice).empty());
    choice.name = "begin_task";
    for (auto [bad, reason] :
         vector<pair<string, string>>{{R"({"checks":["invent"]})", "checks 只能"},
                                      {R"({"checks":"shell"})", "checks 需要 array"},
                                      {R"({"checks":["program"],"extra_private":"ls"})", "未声明"},
                                      {R"({})", "checks 为必填项"}}) {
        auto raw = from(bad);
        choice.args = raw.get();
        auto why = dispatch.deny(choice);
        assert(why.find(reason) != string::npos);
        assert(why.find("invent") == string::npos && why.find("extra_private") == string::npos);
    }
    Objective o;
    assert(rejects([&] { o.accept(data.get(), "no such file"); }));
    o.accept(data.get(), "result.csv");
    assert(rejects([&] { o.accept(data.get(), "result.csv"); }));
    auto files = from(R"json({"x.py":"print(42)"})json");
    set<string> used;
    auto missing = [&](bool ran, bool opened, bool plugin, bool image, bool audio) {
        return o.missing(used, files.get(), ran, opened, plugin, image, audio);
    };
    assert(!missing(true, true, true, true, true).empty());
    o.executed = true;
    assert(!missing(true, true, true, true, true).empty());
    add(files, "result.csv", "a,b\n1,2");
    used = {"go_log", "go_files", "go_skill"};
    assert(!missing(true, true, true, true, true).empty());
    o.changed = true;
    assert(missing(true, true, true, true, true).empty());
    for (int i = 0; i < 5; i++)
        assert(!missing(i != 0, i != 1, i != 2, i != 3, i != 4).empty());
    for (const auto key : {"go_log", "go_files", "go_skill"}) {
        used.erase(key);
        assert(!missing(true, true, true, true, true).empty());
        used.insert(key);
    }
    cJSON_DeleteItemFromObjectCaseSensitive(files.get(), "result.csv");
    assert(!missing(true, true, true, true, true).empty());
    Objective restored;
    restored.restore(o.snapshot(), "result.csv");
    assert(restored.sealed && restored.changed && restored.executed && restored.needs == o.needs &&
           o.outputs == restored.outputs);
    assert(!restored.missing(used, files.get(), true, true, true, true, true).empty());
    assert(rejects([&] {
        Objective other;
        other.restore(o.snapshot(), "different.csv");
    }));
    assert(!program53::executed("do it", "true", "", files.get(), true));
    assert(program53::executed("do it", "python3 x.py", "", files.get(), true));
    auto old = R"({"app":"A","rev":3,"selected":"X"})";
    assert(!stateChanged(old, R"({"selected":"X","rev":4,"app":"A"})"));
    assert(!stateChanged(old, R"({"app":"B","rev":4,"selected":"Y"})"));
    assert(stateChanged(old, R"({"app":"A","rev":4,"selected":"Y"})"));
    dispatch.bind(nullptr);
    choice.args = data.get();
    assert(!dispatch.deny(choice).empty());
    for (const auto &check : kinds()) {
        auto spec = from("{\"checks\":[\"" + check.first + "\"]}");
        Objective each;
        each.accept(spec.get(), "");
        assert(!each.missing({}, nullptr, false, false, false, false, false).empty());
    }
    puts(
        "PASS objective admission, missing evidence, stale file, resume, real command, changed state and per-step tool schema");
}
