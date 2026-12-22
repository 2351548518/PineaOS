// Metamorphic tests of the two execution boundaries. No hardware or cloud calls.
#include "../tools/screen.hpp"
#include "../runtime/dispatch.hpp"
#include <cassert>
using namespace native_agent;
int main() {
    unsigned scopes = 0, transitions = 0, outputs = 0;
    for (const string app : {"设置", "跑分", "人体姿态", "相机", "相册", "桌面监视器"}) {
        for (const string qualifier : {"只看首页", "不点击控件", "仅浏览首屏", "不碰任何按钮"}) {
            screen51::Display d;
            d.init("进入" + app + "，" + qualifier + "，然后回到对话", true);
            assert(d.enabled() && d.intent.readOnly && !d.intent.change);
            auto tools = own(cJSON_CreateArray());
            d.offer(tools.get());
            runtime64::Dispatch snapshot;
            snapshot.bind(tools.get());
            d.app = d.names.begin()->first;
            assert(d.allow("read_screen"));
            for (auto tool : {"take_photo", "tap_control", "set_brightness"}) {
                assert(!d.allow(tool));
                goagent::Call c;
                auto arg = parse(R"({"label":"X"})");
                c.name = tool;
                c.args = arg.get();
                assert(!snapshot.deny(c).empty());
            }
            ++scopes;
        }
    }
    for (auto field : {"title", "mode", "selected", "tab", "page", "axes"}) {
        auto expectation = obj();
        add(expectation, "field", field);
        add(expectation, "value", "new");
        auto receipt = [&](const string &app, int rev, const string &value) {
            auto r = obj();
            add(r, "app", app);
            cJSON_AddNumberToObject(r.get(), "rev", rev);
            add(r, field, value);
            return pack(r);
        };
        for (auto app : {"A", "B"})
            for (int rev : {3, 4, 5})
                for (auto before : {"old", "new"})
                    for (auto after : {"other", "old", "new"}) {
                        const bool ok = string(app) == "A" && rev > 4 && string(before) != "new" &&
                                        string(after) == "new";
                        assert(runtime64::verifyTransition(receipt("A", 4, before),
                                                           receipt(app, rev, after),
                                                           expectation.get()) == ok);
                        ++transitions;
                    }
    }
    for (auto id : {"one", "two"})
        for (int status : {0, 7})
            for (bool cutoff : {false, true})
                for (bool late : {false, true}) {
                    auto messages = parse(
                        R"([{"role":"assistant","tool_calls":[{"id":"one","function":{"name":"bash"}}]}])");
                    auto receipt = obj();
                    add(receipt, "stdout", "real");
                    cJSON_AddNumberToObject(receipt.get(), "exit_code", status);
                    cJSON_AddBoolToObject(receipt.get(), "timed_out", late);
                    cJSON_AddBoolToObject(receipt.get(), "truncated", cutoff);
                    goagent::loop_detail::respond(messages.get(), id, pack(receipt));
                    bool ok = string(id) == "one" && !status && !cutoff && !late;
                    assert(runtime64::commandOutput(messages.get()) == (ok ? "real" : ""));
                    message(messages.get(), "user", "new turn");
                    assert(runtime64::commandOutput(messages.get()).empty());
                    ++outputs;
                }
    std::cout << "PASS scopes=" << scopes << " transitions=" << transitions
              << " command receipts=" << outputs << "\n";
}
