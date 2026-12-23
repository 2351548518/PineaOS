// Linux, no model or device. Supply an isolated launcher and display transport.
#include "../tools/photo.hpp"
#include <cassert>
#include <deque>
#include <filesystem>
namespace native_agent {
namespace window63 {
struct Frame {
    string op, app, status, value;
};
static deque<Frame> replies;
static string runID, leaseID;
static int sent = 0;
inline Reply fakeExchange(const string &op, const string &tag, const string &lease, const string &run,
                          const string &app, const string &, long rev, const function<void()> &verify) {
    verify();
    assert(!replies.empty());
    auto row = replies.front();
    replies.pop_front();
    ++sent;
    assert(row.op == op && row.app == app);
    if (op == "open") {
        assert(!run.empty() && tag == lease && rev == 0 && lease != leaseID);
        if (!runID.empty())
            assert(runID == run);
        runID = run;
        leaseID = lease;
    } else
        assert(runID == run && lease == leaseID && rev > 0 && tag != lease);
    return {row.status, row.value};
}
} // namespace window63
} // namespace native_agent
#define exchange63 fakeExchange
#include "../tools/screen.hpp"
#undef exchange63
using namespace native_agent;
using namespace native_agent::window63;
static board_env::Snapshot installed() {
    board_env::Snapshot inventory;
    inventory.available = true;
    for (const auto &[id, name] : board_env::titles()) {
        inventory.apps[id] = name;
        inventory.entries[id] = {name, "", id + "-fixture", false, true};
    }
    return inventory;
}
struct Display : screen51::Display {
    void init(const string &goal, bool allowed) {
        readInventory = installed;
        auto inventory = readInventory();
        screen51::Display::init(goal, allowed, &inventory);
        bindInstalled(inventory);
    }
};
template <class F> void denied(F f) {
    try {
        f();
        assert(false);
    } catch (const invalid_argument &) {
    }
}
int main() {
    assert(geteuid() != 0);
    char scratch[] = "/tmp/pd65-XXXXXX";
    assert(mkdtemp(scratch) && !chdir(scratch));
    {
        Store db;
        db.query(
            "INSERT INTO jobs(id,sid,kind,text,model,state,due,period,ts,verify) VALUES (1,1,'chat','agent-goal qa','','running',0,0,1,4)");
        db.query("INSERT INTO agent_resume(job,sid,cursor,context) VALUES(1,1,0,'')");
        Job j("1");
        auto a = parse(R"({"app":"settings"})"), b = parse(R"({"app":"benchmark"})");
        string first = R"({"app":"settings","title":"设置","rev":1,"buttons":["显示"]})";
        string second =
            R"({"app":"benchmark","title":"跑分","rev":1,"buttons":["新"],"controls":[["新",30,80,1]],"selected":["旧"]})";
        string delayed = R"({"app":"benchmark","title":"加载中","rev":2,"selected":["旧"]})";
        string actual = R"({"app":"benchmark","title":"跑分","rev":3,"selected":["新"]})";
        auto tap = parse(R"({"label":"新","expect":{"field":"selected","value":"新"}})");
        auto expect = cJSON_GetObjectItemCaseSensitive(tap.get(), "expect");
        assert(runtime64::verifyTransition(second, actual, expect));
        assert(!runtime64::verifyTransition(second, delayed, expect));
        for (string bad : {"[]", "[\"旧\",\"新\"]", "[123]", "{}", "\"新\""}) {
            string before = R"({"app":"benchmark","title":"其他","rev":1,"selected":)" + bad + "}";
            assert(!runtime64::verifyTransition(before, actual, expect));
        }
        const string goal = "依次打开设置和跑分，各一次，只看首页，回到对话";
        string local;
        Display d;
        d.init(goal, true);
        Display removed;
        removed.init(goal, true);
        removed.readInventory = [] { return board_env::Snapshot{}; };
        const auto previous = sent;
        denied([&] { removed.call(j, 1, "open_app", a.get(), local); });
        assert(sent == previous && !removed.opened());
        replies = {{"open", "settings", "done", first},
                   {"home", "settings", "done", "home"},
                   {"open", "benchmark", "done", second}};
        denied([&] { d.call(j, 1, "open_app", b.get(), local); });
        assert(sent == 0);
        d.call(j, 1, "open_app", a.get(), local);
        assert(d.canSwitch() && !d.problem({}).empty());
        denied([&] { d.call(j, 2, "open_app", a.get(), local); });
        assert(sent == 1);
        d.call(j, 2, "open_app", b.get(), local);
        assert(sent == 3 && replies.empty() && d.problem({}).empty() &&
               d.windows.history(d.names) == "设置 → 跑分");
        assert(!d.destination("settings"));
        auto checkpoint = obj();
        d.save(checkpoint.get());
        Display restore;
        restore.init(goal, true);
        restore.restore(checkpoint.get());
        assert(restore.windows.history(restore.names) == d.windows.history(d.names));
        auto rows = cJSON_GetObjectItemCaseSensitive(checkpoint.get(), "visits65");
        cJSON_ReplaceItemInObjectCaseSensitive(rows->child, "app", cJSON_CreateString("benchmark"));
        denied([&] {
            Display bad;
            bad.init(goal, true);
            bad.restore(checkpoint.get());
        });
        for (string status : {"stop:touch", "timeout", "stop:lease"}) {
            runID.clear();
            Display takeover;
            takeover.init(goal, true);
            replies = {{"open", "settings", "done", first}, {"home", "settings", status, ""}};
            takeover.call(j, 1, "open_app", a.get(), local);
            denied([&] { takeover.call(j, 2, "open_app", b.get(), local); });
            assert(takeover.awaitingReceipt && !takeover.allow("open_app") &&
                   takeover.visited.size() == 1 && replies.empty());
        }
        for (int i = 0; i < 4; i++) {
            runID.clear();
            Display m;
            m.init("打开跑分并点击选项", true);
            replies = {{"open", "benchmark", "done", second},
                       {"tap", "benchmark", i == 3 ? "timeout" : "done", delayed}};
            if (i != 3)
                replies.push_back(
                    {"inspect", "benchmark", i == 1 ? "stop:touch" : "done", i == 2 ? first : actual});
            m.call(j, 1, "open_app", b.get(), local);
            if (!i) {
                m.call(j, 2, "tap_control", tap.get(), local);
                assert(m.rev == 3 && m.windows.has("benchmark", false) && m.problem({}).empty());
            } else {
                denied([&] { m.call(j, 2, "tap_control", tap.get(), local); });
                assert(!m.allow("tap_control") && !m.problem({}).empty());
            }
            assert(replies.empty());
        }
        Display multi;
        multi.init("打开设置点击显示，再打开跑分点击模式", true);
        assert(multi.windows.changes.size() == 2);
        multi.visited = {"settings", "benchmark"};
        multi.clicked = {"settings.显示"};
        multi.windows.entered("settings", 1);
        multi.windows.record("settings", 2);
        multi.windows.entered("benchmark", 1);
        assert(!multi.problem({}).empty());
        multi.windows.record("benchmark", 2);
        assert(multi.problem({}).empty());
        Display visual;
        visual.init("打开设置和跑分，每个应用都截图", true);
        assert(visual.windows.images.size() == 2);
        visual.visited = multi.visited;
        visual.windows.entered("settings", 1);
        visual.windows.record("settings", 1, true);
        visual.windows.entered("benchmark", 1);
        assert(!visual.problem({}).empty());
        visual.windows.record("benchmark", 1, true);
        assert(visual.problem({}).empty());
        Display scoped;
        scoped.init("分别打开设置和跑分，只在后者截图", true);
        assert(scoped.windows.images == set<string>{"benchmark"});
        scoped.app = "settings";
        scoped.view = R"({"image":"masked"})";
        assert(!scoped.allow("see_screen"));
        scoped.app = "benchmark";
        assert(scoped.allow("see_screen"));
        assert(!scoped.allow("return_home") && !scoped.allow("screen_back"));
        Display mixed;
        mixed.init("分别打开设置和跑分，前者点击显示，后者截图", true);
        assert(mixed.windows.changes == set<string>{"settings"} &&
               mixed.windows.images == set<string>{"benchmark"});
        mixed.app = "benchmark";
        assert(!mixed.allow("tap_control"));
        Display branch;
        branch.init("如果条件成立就打开设置，否则打开跑分", true);
        assert(branch.windows.order.empty());
        Display single;
        single.init("相机与文字识别均已安装。仅启动文字识别，只看首页。", true);
        assert(single.names.size() == 1 && single.names.count("ocr"));
        Display reply;
        reply.init("对比相册和相机。只进入相册，仅看首页，告知打开的应用。", true);
        assert(reply.names.size() == 1 && reply.names.count("photos"));
        Display two;
        two.init("相机与跑分。只打开跑分和设置，只看首页。", true);
        assert(two.names.count("benchmark") && two.names.count("settings"));
        Display guarded;
        guarded.init("先打开设置，然后只打开跑分，只看首页。", true);
        assert(guarded.names.size() == 2);
    }
    assert(chdir("/tmp") == 0);
    std::filesystem::remove_all(scratch);
    puts(
        "PASS 65 windows: verified switch, stale, takeover, delayed evidence, per-app goals, checkpoint");
}
