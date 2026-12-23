#include "../runtime/session.hpp"
#include <cassert>
#include <filesystem>
using namespace native_agent;
static void liveBinding() {
    auto inventory = board_env::Snapshot{};
    auto addApp = [&](string id, string label, bool ready) {
        inventory.available = true;
        inventory.apps[id] = label;
        inventory.entries[id] = {label, "", id + "-revision", false, ready};
    };
    auto identify = [&](string text) {
        screen51::Display result;
        result.identify(text, &inventory);
        result.bindInstalled(inventory);
        return result;
    };
    addApp("cloud_dial", "日晷时钟", true);
    addApp("paper", "纸上相机", false);
    addApp("camera", "相机", true);
    auto target = identify("请打开日晷时钟");
    assert(target.names.size() == 1 && target.names.count("cloud_dial") &&
           target.intent.denied.empty());
    target.verifyInstalled("cloud_dial", inventory);
    {
        auto branchApps = inventory;
        for (string id : {"west_dial", "east_dial"}) {
            const string label = id == "west_dial" ? "西边时钟" : "东边时钟";
            branchApps.apps[id] = label;
            branchApps.entries[id] = {label, "", id + "-revision", false, true};
        }
        const string goal = "先打开日晷时钟，如果有两个选项就打开东边时钟否则打开西边时钟";
        screen51::Display choice;
        choice.init(goal, true, &branchApps);
        choice.exclusive(goal, &branchApps);
        assert(choice.names.size() == 3);
        assert(choice.alternatives[0] == set<string>{"east_dial"});
        assert(choice.alternatives[1] == set<string>{"west_dial"});
        for (string id : {"west_dial", "east_dial"})
            assert(choice.windows.predecessors.at(id) == set<string>{"cloud_dial"});
    }
    assert(!identify("打开纸上相机").names.count("camera"));
    assert(!identify("打开纸上相机").intent.denied.empty());
    assert(!identify("打开纸上相机的参数页面").intent.denied.empty());
    assert(identify("打开日晷时钟.txt").names.empty());
    assert(identify("打开 /tmp/cloud_dial").names.empty());
    auto literal = [&](const string &text) { return identify(text).names; };
    runtime66::Scope quoted("请打开「日晷时钟」", literal);
    assert(!quoted.ambiguous && literal(quoted.text).count("cloud_dial"));
    runtime66::Scope sample("复述“打开日晷时钟”", literal);
    assert(literal(sample.text).empty());
    auto frame = obj();
    target.save(frame.get());
    auto before = inventory;
    addApp("cloud_dial", "远方时钟", true);
    auto removed = identify("打开日晷时钟");
    assert(!removed.enabled());
    try {
        removed.restore(frame.get());
        assert(false);
    } catch (const invalid_argument &) {
    }
    auto renamed = identify("打开远方时钟");
    assert(renamed.names.count("cloud_dial"));
    bool stopped = false;
    try {
        renamed.restore(frame.get());
    } catch (const invalid_argument &) {
        stopped = true;
    }
    assert(stopped);
    for (int i = 0; i < 4; ++i) {
        auto changed = before;
        switch (i) {
            case 0:
                changed = inventory;
                break;
            case 1:
                changed.entries.at("cloud_dial").identity = "new-file";
                break;
            case 2:
                changed.entries.at("cloud_dial").sdk = false;
                break;
            case 3:
                changed.entries.erase("cloud_dial");
                break;
        }
        stopped = false;
        try {
            target.verifyInstalled("cloud_dial", changed);
        } catch (const invalid_argument &) {
            stopped = true;
        }
        assert(stopped);
    }
    addApp("another_clock", "远方时钟", true);
    assert(!identify("打开远方时钟").intent.denied.empty());
    assert(identify("打开 cloud_dial").intent.denied.empty());
    assert(identify("打开 cloud_dial").names.size() == 1);
    assert(inventory.browseCandidates().empty());
    assert(inventory.facts(false, {}, "cloud_dial", 7).find("cloud_dial") != string::npos);
    assert(inventory.facts(false, {}, "cloud_dial", 0).find("cloud_dial") == string::npos);
}
// Exercise the same native API as the foreground and voice callers, with an
// isolated store. A positive result is a handoff request, never an actual launch.
static void serviceBinding(Store &db, const board_env::Snapshot &inventory) {
    const auto rows = action(db, "apps", parse(R"({"op":"list"})"), false, false);
    auto apps = cJSON_GetObjectItemCaseSensitive(rows.get(), "apps");
    assert(cJSON_IsArray(apps));
    for (auto row = apps->child; row; row = row->next) {
        const auto id = str(row, "id");
        assert(inventory.canRequest(id) && str(row, "name") == inventory.apps.at(id));
    }
    if (!inventory.canRequest("settings"))
        return;
    auto ticket = [&] {
        auto job = action(db, "apps", parse(R"({"op":"open","app":"settings"})"), false, false);
        return get(job, "id");
    };
    auto approve = [&](const string &id) {
        auto req = parse(R"({"op":"approve","app":"settings"})");
        add(req, "id", id);
        return action(db, "tasks", req, true, false);
    };
    auto denied = [&](const string &id) {
        try {
            approve(id);
            assert(false);
        } catch (const invalid_argument &) {
        }
    };
    auto id = ticket();
    db.query("UPDATE app_review SET stamp='old' WHERE job=?", {id});
    denied(id);
    db.query("DELETE FROM jobs WHERE id=?", {id});
    assert(db.query("SELECT 1 FROM app_review").empty());
    id = ticket();
    assert(get(approve(id), "launch") == "settings");
    denied(id);
    assert(db.query("SELECT 1 FROM app_review").empty());
}
int main() {
    assert(geteuid() != 0);
    liveBinding();
    char root[] = "/tmp/discovery70.XXXXXX";
    assert(mkdtemp(root) && !chdir(root));
    {
        Store db;
        db.query(
            "INSERT INTO jobs(id,sid,kind,text,model,state,due,period,ts,verify) VALUES (1,1,'chat','agent-goal qa','','running',0,0,1,4)");
        db.query("INSERT INTO agent_resume(job,sid,cursor,context) VALUES(1,1,0,'')");
        Job j("1");
        const auto &snapshot = board_env::current();
        serviceBinding(db, snapshot);
        for (const auto &t : board_env::targets) {
            screen51::Display exact;
            exact.identify(board_env::packageName(t.first));
            assert(exact.names.size() == 1 && exact.names.count(t.first));
        }
        for (auto s : {"不要打开任何一个应用", "你能打开哪个工具？", "告诉我如何进入能朗读的工具",
                       "翻译一下“打开能朗读的应用”", "假如我说打开视频应用", "如果有应用就进入它",
                       "先问我打开哪个应用", "打开能力是什么意思", "已经打开了应用",
                       "不要执行任何操作，打开应用看看", "仅举例，假设打开能生成音频的工具",
                       "帮我写个程序，保存成 run.sh"}) {
            j.input = "agent-goal " + string(s);
            session::Turn t(j);
            assert(!t.discovery.choosing);
        }
        evidence63::Goal neutral;
        for (auto text :
             {"明天再打开朗读应用", "句子打开朗读应用的主语是什么", "请稍等十分钟再进入画图工具",
              "请问怎么打开绘画应用", "我说打开绘图应用只是举个例子", "不执行，打开这个应用"})
            assert(!runtime70::Discovery::requested(text, neutral));
        for (auto text : {"想找能让我做画的应用。请帮我进去看看", "请帮我打开能朗读文章的软件",
                          "调出能看性能的工具"})
            assert(runtime70::Discovery::requested(text, neutral));
        runtime64::Policy checks;
        checks.bind("告诉我设备的物理内存多大", false, false);
        assert(!checks.metrics);
        checks.bind("查询总内存和剩余可用内存", false, false);
        assert(checks.metrics && !checks.missing({}).empty());
        assert(board_env::current().facts(false).find(board_catalog::hardware()) != string::npos);
        const string nav =
            "先打开语音识别，查看选择模式里的选项，返回首页。若列表中倒数第二项是北，就进入灵感画室，否则进入随身问答。";
        j.input = "agent-goal " + nav + "第二站只读首页，不点击。";
        {
            session::Turn turn(j);
            auto &d = turn.display;
            assert(turn.inspectSelector && d.needsListEvidence());
            assert(d.permits("speech", {}) && !d.permits("local_chat", {}) &&
                   !d.permits("image_generation", {}));
            d.windows.entered("speech", 1);
            d.visited.insert("speech");
            d.observeChoices(
                "speech",
                R"({"app":"speech","title":"首页","rev":1,"mode":"北","buttons":[],"controls":[]})");
            assert(d.needsListEvidence() && !d.problem({}).empty());
            const string menu =
                R"({"app":"speech","title":"选择模式","rev":2,"selected":["北"],"buttons":["西","北","南"],"controls":[["西",2,90,1],["北",2,50,0],["南",2,10,1]]})";
            d.observeChoices("local_chat", menu);
            assert(d.needsListEvidence());
            auto stale = menu;
            stale.replace(stale.find("\"rev\":2"), 7, "\"rev\":1");
            d.observeChoices("speech", stale);
            assert(d.needsListEvidence());
            assert(d.directedMenu("浏览模式菜单。若模式菜单第一项为白") != string::npos);
            assert(d.directedMenu("模式菜单里有显示亮度吗") == string::npos);
            assert(d.directedMenu("打开模式列表，再展开选择列表") == string::npos);
            d.observeChoices("speech", menu);
            assert(!d.needsListEvidence() && d.observedSide == 0);
            assert(d.permits("image_generation", {}) && !d.permits("local_chat", {}));
        }
        for (auto forbid : {"全程不点击。", "不点击。第二站只读首页。", "第二站只看首页。都不点击。"}) {
            j.input = "agent-goal " + nav + forbid;
            session::Turn veto(j);
            assert(!veto.inspectSelector);
        }
        j.input = "agent-goal 板载有哪些传感器和软件？";
        session::Turn ask(j);
        auto req = ask.request();
        auto before = pack(req);
        auto route = runtime64::route(req.get(), "", {});
        auto msgs = cJSON_GetObjectItemCaseSensitive(route.get(), "messages");
        auto sys = str(msgs->child, "content");
        assert(sys.find(board_catalog::hardware()) != string::npos);
        assert(!ask.screen && before == pack(req));
        if (snapshot.available && !snapshot.browseCandidates().empty()) {
            for (const auto &p : snapshot.apps)
                assert(sys.find(board_env::label(p.first)) != string::npos);
            for (auto s : {"请打开一个用来写字转语音的应用，查看首页",
                           "进入用于生成图像的软件，只看主页，不点击其他内容"}) {
                j.input = "agent-goal " + string(s);
                session::Turn t(j);
                assert(t.screen && t.browseOnly && !t.answerOnly && t.discovery.choosing);
                assert(!t.missing().empty() && t.display.intent.readOnly);
                assert(t.display.names == snapshot.browseCandidates());
                auto request = t.request();
                auto tools = cJSON_GetObjectItemCaseSensitive(request.get(), "tools");
                for (auto item = tools->child; item; item = item->next)
                    assert(
                        t.browseTool(str(cJSON_GetObjectItemCaseSensitive(item, "function"), "name")));
                bool denied = false;
                try {
                    t.discovery.bind(t.display, "camera");
                } catch (const std::invalid_argument &) {
                    denied = true;
                }
                assert(denied && t.discovery.choosing);
                auto dest = t.display.names.begin()->first;
                t.discovery.bind(t.display, dest);
                assert(!t.discovery.choosing && t.display.names.size() == 1 &&
                       t.display.names.count(dest));
                assert(!t.missing().empty());
                denied = false;
                try {
                    t.discovery.bind(t.display, dest);
                } catch (const std::invalid_argument &) {
                    denied = true;
                }
                assert(denied);
            }
        }
    }
    assert(!chdir("/tmp"));
    std::filesystem::remove_all(root);
    std::cout
        << "PASS board routing, public inventory, metadata boundaries and single read-only selection\n";
}
