// No board, external services or API key. Run as nobody in the offline VM.
#include "../native/agent/runtime/session.hpp"
#include <cassert>
#include <filesystem>
#include <fstream>
#include <sys/wait.h>

using namespace native_agent;
using goagent::loop_detail::field;
namespace {
template <class Test> bool rejected(Test test) {
    try {
        test();
    } catch (const invalid_argument &) {
        return true;
    }
    return false;
}
Json command(int status, const string &out, const string &err, const string &code) {
    auto r = parse(R"({"timed_out":false,"truncated":false,"files":{}})");
    cJSON_AddNumberToObject(r.get(), "exit_code", status);
    add(r, "stdout", out);
    add(r, "stderr", err);
    cJSON_AddStringToObject(field(r.get(), "files"), "unit.sh", code.c_str());
    return r;
}
void debug() {
    const string script = "set -eu\nn=92\necho $((n / 0))\n";
    const string fixed = "set -eu\nn=92\necho $((n / 4))\n";
    const string cmd = "sh unit.sh";
    terminal::Workspace ws;
    terminal::Repair repair;
    auto attempt = [&](const string &code) {
        std::ofstream("unit.sh") << code;
        cJSON_DeleteItemFromObjectCaseSensitive(ws.files.get(), "unit.sh");
        add(ws.files, "unit.sh", code);
        auto key = terminal::Repair::before(cmd, ws.files.get());
        // Fixed test script in a fresh VM directory. No model-provided code.
        auto pipe = popen("/bin/sh unit.sh 2>&1", "r");
        assert(pipe);
        string text;
        char buffer[512];
        while (fgets(buffer, sizeof buffer, pipe))
            text += buffer;
        int status = pclose(pipe);
        assert(status >= 0 && WIFEXITED(status));
        int rc = WEXITSTATUS(status);
        auto result = parse(ws.accept(command(rc, rc ? "" : text, rc ? text : "", code)));
        repair.record(key, result.get(), ws.files.get());
        return result;
    };
    auto failed = attempt(script);
    assert(ws.pending && !get(failed, "stderr").empty() && !runtime64::confirmedCommand(failed.get()));
    assert(repair.repeats(cmd, ws.files.get()) && !repair.repeats("sh -n unit.sh", ws.files.get()));
    auto checkpoint = obj();
    repair.save(checkpoint);
    assert(pack(checkpoint).find("unit.sh") == string::npos);
    terminal::Repair recovered;
    recovered.restore(checkpoint);
    assert(recovered.repeats(cmd, ws.files.get()));
    auto rewritten = parse(R"({"unit.sh":"changed"})");
    assert(!recovered.repeats(cmd, rewritten.get()));
    const auto files = ws.files.get();
    for (auto trace : {"File \"/work/unit.sh\", line 3, in task", "unit.sh: line 3: error",
                       "./unit.sh:3:2: error", "unit.sh: 3: bad"})
        assert(terminal::Repair::locate(trace, files) == "unit.sh 第3行");
    for (auto trace : {"unit.sh:0:", "unit.sh:4:", "xunit.sh:2:", "/tmp/unit.sh:1:",
                       "unit.sh:999999999999999999999:", "other.sh:3:", "unit.sh:2x"})
        assert(terminal::Repair::locate(trace, files).empty());
    auto ok = attempt(fixed);
    assert(!ws.pending && runtime64::confirmedCommand(ok.get()) && trim(get(ok, "stdout")) == "23");
    assert(!repair.repeats(cmd, ws.files.get()));
    auto results = parse(ws.accept(command(0, string(3260, 'A'), "", fixed)));
    assert(ws.pending && cJSON_IsTrue(field(results.get(), "truncated")));
    assert(!runtime64::confirmedCommand(results.get()));
    for (int code : {0, 1, 126, 127, 124}) {
        auto input = command(code, "fake", "unit.sh:3: untrusted-message", fixed);
        if (code == 124)
            cJSON_ReplaceItemInObjectCaseSensitive(input.get(), "timed_out", cJSON_CreateTrue());
        if (!code)
            cJSON_ReplaceItemInObjectCaseSensitive(input.get(), "truncated", cJSON_CreateTrue());
        auto data = parse(ws.accept(move(input)));
        repair.record(terminal::Repair::before(cmd, ws.files.get()), data.get(), ws.files.get());
        assert(ws.pending && repair.recent.size() <= 4);
        assert(repair.guidance(ws.files.get()).find("untrusted-message") == string::npos);
    }
    auto prior = pack(ws.files);
    assert(rejected([&] { ws.write("limit.txt", string(48000, 'A') + "\n"); }));
    assert(pack(ws.files) == prior);
    add(ws.files, "first.txt", string(48000, 'A'));
    add(ws.files, "second.txt", string(48000, 'B'));
    prior = pack(ws.files);
    assert(rejected([&] { ws.write("unit.sh", string(4000, 'Z')); }));
    assert(pack(ws.files) == prior);
    puts("PASS real sh failure, correction and output, diagnostics and input versions");
}

Json proposal(const string &ref, bool object) {
    auto m =
        parse(R"({"role":"assistant","tool_calls":[{"id":"q","function":{"name":"tap_control"}}]})");
    auto fn = field(field(m.get(), "tool_calls")->child, "function");
    auto a = obj();
    add(a, "label", ref);
    if (object)
        cJSON_AddItemToObject(fn, "arguments", a.release());
    else
        cJSON_AddStringToObject(fn, "arguments", pack(a).c_str());
    return m;
}
void sources() {
    for (bool joint : {false, true})
        for (bool imageFirst : {true, false})
            for (size_t frameSize : {7359u, 131072u, 131073u, 2097152u}) {
                string bytes(frameSize, 'm');
                string image = "test_photo.jpg", speech = "test_voice.pcm";
                auto load = [&](const string &name, const string &ext, size_t cap) {
                    if (name == image) {
                        assert(ext == ".jpg" && cap >= bytes.size());
                        return bytes;
                    }
                    assert(name == speech && ext == ".pcm");
                    return string("synthetic-input");
                };
                int calls = 0;
                auto infer = [&](const string &frame, const string &pcm) {
                    ++calls;
                    if (pcm.empty()) {
                        assert(frame == bytes);
                        return string("shape-") + string(1330, 'T') + "-visible";
                    }
                    assert(pcm == "synthetic-input");
                    assert(frame == (joint && frameSize <= 131072 ? bytes : string()));
                    return string("voice-") + string(1190, 'U') + "-audible";
                };
                media::Handoff source;
                auto history = own(cJSON_CreateArray());
                message(history.get(), "user", "previous");
                message(history.get(), "assistant", "Do not reuse me");
                message(history.get(), "user", "bound combined request");
                set<string> used;
                auto addInput = [&](bool vision, int step) {
                    string name = vision ? "go_vision" : "go_duplex";
                    string output = source.observe(vision, step, image, speech, load, infer, joint);
                    auto m = parse(
                        R"({"role":"assistant","tool_calls":[{"id":"repeated","function":{"arguments":"{}"}}]})");
                    cJSON_AddStringToObject(field(field(m.get(), "tool_calls")->child, "function"),
                                            "name", name.c_str());
                    if (!vision && joint)
                        cJSON_SetValuestring(
                            field(field(field(m.get(), "tool_calls")->child, "function"), "arguments"),
                            R"({"with_image":true})");
                    cJSON_AddItemToArray(history.get(), m.release());
                    goagent::loop_detail::respond(history.get(), "repeated", output);
                    used.insert(name);
                };
                auto save = [&] {
                    auto checkpoint = obj();
                    source.save(checkpoint);
                    cJSON_AddItemToObject(checkpoint.get(), "messages",
                                          cJSON_Duplicate(history.get(), 1));
                    return checkpoint;
                };
                addInput(imageFirst, 1);
                auto first = save();
                source = {};
                source.restore(first, true, true, used);
                assert(rejected([&] { source.observe(imageFirst, 2, image, speech, load, infer); }));
                bytes.back() = 'z';
                assert(rejected([&] { source.observe(!imageFirst, 2, image, speech, load, infer); }));
                assert(calls == 1);
                bytes.back() = 'm';
                addInput(!imageFirst, 2);
                auto both = save();
                media::Handoff replay;
                replay.restore(both, true, true, used);
                assert(replay.visual == source.visual && replay.duplex == source.duplex && calls == 2);
                assert(replay.sharedFrame == (joint && frameSize <= 131072));
                assert(replay.voiceStep == (imageFirst ? 2 : 1) &&
                       replay.visionStep != replay.voiceStep);
                const auto hints = replay.guidance();
                assert(hints.find("synthetic") == string::npos && hints.find("shape-") == string::npos);
                string goal;
                const auto report = runtime64::recap(history.get(), goal);
                for (const auto &hidden :
                     {image, speech, source.frameDigest, string("synthetic-input")})
                    assert(report.find(hidden) == string::npos);
                assert(report.find("-visible") != string::npos &&
                       report.find("-audible") != string::npos);
                assert(rejected([&] { replay.restore(both, true, false, used); }));
                cJSON_ReplaceItemInObjectCaseSensitive(both.get(), "vision",
                                                       cJSON_CreateString("forged"));
                assert(rejected([&] { replay.restore(both, true, true, used); }));
                auto missing = save();
                auto tail = field(missing.get(), "messages")->child->prev;
                cJSON_SetValuestring(field(tail, "tool_call_id"), "wrong");
                assert(rejected([&] { replay.restore(missing, true, true, used); }));
                message(history.get(), "user", "unrelated");
                assert(rejected([&] { replay.restore(save(), true, true, used); }));
                media::Handoff empty;
                for (const auto &bad : {string("  \n"), string(2420, 'p')}) {
                    assert(rejected([&] {
                        empty.observe(true, 1, image, speech, load,
                                      [&](const auto &, const auto &) { return bad; });
                    }));
                    assert(empty.visual.empty() && empty.visionStep == 0);
                }
            }
    puts(
        "PASS 16 media mode/order/size combinations, replay, changed inputs and incomplete observations");
}
void changes() {
    using runtime64::report68::delta;
    const string a =
        R"({"app":"k","title":"Alpha","rev":1,"mode":"left","buttons":["a","b"],"local":"hidden","image":"private"})";
    const string b =
        R"({"app":"k","title":"Alpha","rev":2,"mode":"right","buttons":["a","c"],"unrelated":"hidden"})";
    const string c = R"({"app":"m","title":"Beta","rev":1,"mode":"top","buttons":["c"]})";
    auto change = delta("tap_control", a, b);
    auto mode = field(change.get(), "mode");
    assert(str(mode, "before") == "left" && str(mode, "after") == "right");
    assert(!contains(pack(change), {"hidden", "private"}));
    assert(cJSON_GetArraySize(field(change.get(), "appeared")) == 1);
    auto visit = delta("open_app", b, c);
    assert(get(visit, "kind") == "new_visit" && !field(visit.get(), "mode"));
    assert(!delta("tap_control", a, c) && !delta("read_screen", b, a));
    assert(!delta("read_screen", b, b) && !delta("go_memory", b, c));
    puts("PASS verified same-window changes and independent visit baselines");
}
void controls() {
    int count = 0;
    for (const auto *id : {"opaque_x", "example_y", "zeta"}) {
        vector<string> names{"A", "Q", "中", "流"};
        sort(names.begin(), names.end());
        do {
            auto page = obj();
            add(page, "app", id);
            cJSON_AddNumberToObject(page.get(), "rev", 3);
            auto buttons = cJSON_AddArrayToObject(page.get(), "buttons");
            auto items = cJSON_AddArrayToObject(page.get(), "controls");
            for (int i : {2, 0, 3, 1}) {
                cJSON_AddItemToArray(buttons, cJSON_CreateString(names[i].c_str()));
                auto row = cJSON_CreateArray();
                cJSON_AddItemToArray(items, row);
                cJSON_AddItemToArray(row, cJSON_CreateString(names[i].c_str()));
                cJSON_AddItemToArray(row, cJSON_CreateNumber(50 + i % 2 * 150));
                cJSON_AddItemToArray(row, cJSON_CreateNumber(80 + i / 2 * 99));
                cJSON_AddItemToArray(row, cJSON_CreateNumber(i == 1 ? 0 : 1));
            }
            auto tools = own(cJSON_CreateArray());
            expose(tools.get(), "tap_control", "tap", R"("label":{"type":"string"})", R"("label")");
            auto fn = field(tools->child, "function");
            assert(nav53::constrain(fn, pack(page)));
            auto values = field(field(field(field(fn, "parameters"), "properties"), "label"), "enum");
            // Policy excludes one enabled target before aliases are formed.
            cJSON_DeleteItemFromArray(values, 0);
            runtime64::Dispatch gate;
            gate.bind(tools.get());
            nav53::ControlRefs refs;
            auto hint = refs.offer(tools.get(), id, 3, pack(page), 9);
            assert(hint.find("#9.3.1") != string::npos && hint.find("#9.3.4") != string::npos);
            for (bool object : {true, false}) {
                for (auto invalid : {"#8.3.1", "#9.2.1", "#9.3.2", "#9.3.3", "#9.3.5", "@50,80"}) {
                    auto bad = proposal(invalid, object);
                    assert(!refs.canonicalize(bad.get(), id, 3));
                    auto row =
                        goagent::loop_detail::decode(field(bad.get(), "tool_calls")->child, 1, 1);
                    assert(!gate.deny(row.call).empty());
                }
                auto m = proposal("#9.3.4", object);
                assert(!refs.canonicalize(m.get(), "different", 3));
                assert(!refs.canonicalize(m.get(), id, 4));
                assert(refs.canonicalize(m.get(), id, 3));
                auto row = goagent::loop_detail::decode(field(m.get(), "tool_calls")->child, 1, 1);
                assert(gate.deny(row.call).empty() && str(row.call.args, "label") == names[3]);
                assert(row.wire.find("#9.") == string::npos);
                ++count;
            }
        } while (next_permutation(names.begin(), names.end()));
    }
    assert(count == 144);
    puts("PASS 144 scoped target bindings, reordered controls, stale and withheld actions");
}
void projections() {
    assert(session::boundInput("请根据 sky.jpg 中的图案回答", true) == "sky.jpg");
    assert(session::boundInput("结合 abc.pcm 的内容翻译", false) == "abc.pcm");
    for (const string &verb :
         {"别提取", "不读取", "避免分析", "仅在本机听取", "先创建", "删除", "列出"}) {
        assert(session::boundInput(verb + " draft.pcm 里的内容", false).empty());
        assert(session::boundInput(verb + " draft.jpg 的内容", true).empty());
    }
    for (const string goal : {"请列出 sky.jpg 的大小", "不要根据 sky.jpg 中的信息回答",
                              "举例说明「根据 sky.jpg 的内容回答」", "仅本地结合 sky.jpg 的内容判断",
                              "请查看 ../sky.jpg 的内容", "先写入 sky.jpg"})
        assert(session::boundInput(goal, true).empty());
    auto tools = parse(
        R"([{"function":{"name":"go_skill"}},{"function":{"name":"bash"}},{"function":{"name":"go_log"}}])");
    assert(runtime64::requestedProofs(tools.get(), "检查会话日志").count("context") == 0);
    assert(runtime64::requestedProofs(tools.get(), "列出Skills").count("context") == 1);
    assert(runtime64::producible(tools.get()).count("context") == 1);
    auto req = parse(R"({"messages":[{"role":"system","content":""}]})");
    auto scratch = runtime64::route(req.get(), "bash", {"program"}, true);
    const auto props = field(
        field(field(field(scratch.get(), "tools")->child, "function"), "parameters"), "properties");
    assert(field(props, "checks") && !field(props, "outputs"));

    using namespace runtime64::report68;
    Journal j;
    for (auto n : {4, 1, 4, 3}) {
        Frame list;
        list.title = "Synthetic";
        list.optionGroup = true;
        for (int i = 0; i < n; ++i)
            list.visible.push_back(to_string(i));
        j.visits.push_back({list});
    }
    auto data = parse(listSummary(j));
    assert(field(data.get(), "range")->valueint == 3 && field(data.get(), "sum")->valueint == 12);
    auto items = field(data.get(), "visits");
    assert(cJSON_GetArraySize(items) == 4);
    for (int i = 0; i < 4; ++i) {
        auto item = cJSON_GetArrayItem(items, i);
        assert(bool(field(item, "min")) == (i == 1));
        assert(bool(field(item, "max")) == (i == 0 || i == 2));
    }
    j.exact = false;
    assert(listSummary(j).empty());
    j.exact = true;
    j.visits[0].front().values["page"] = "2/3";
    assert(listSummary(j).empty());
    j.visits[0].front().values.clear();
    j.visits[0].push_back(j.visits[1][0]);
    assert(listSummary(j).empty());
    j.visits[0].clear();
    assert(listSummary(j).empty());
    puts("PASS optional context, scratch plan, aggregate order, ties and incomplete groups");
}
} // namespace
int main() {
    char tmp[] = "/tmp/agent.XXXXXX";
    assert(geteuid() != 0 && mkdtemp(tmp) && !chdir(tmp));
    controls();
    debug();
    sources();
    projections();
    changes();
    assert(!chdir("/tmp"));
    std::filesystem::remove_all(tmp);
}
