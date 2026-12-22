// Offline, unprivileged, in a new private scratch directory only.
#include "../native/agent/runtime/session.hpp"
#include <cassert>
using namespace native_agent;
int main() {
    assert(geteuid() != 0);
    char tmp[] = "/tmp/qa51recover.XXXXXX";
    assert(mkdtemp(tmp) && !chdir(tmp));
    {
        Store db;
        db.query(
            "INSERT INTO jobs(id,sid,kind,text,model,state,due,period,ts,verify) VALUES (1,1,'chat','agent-goal test','','running',0,0,1,4)");
        db.query("INSERT INTO agent_resume(job,sid,cursor,context) VALUES(1,1,1,?)",
                 {R"({"cp":"v51","step":"1","job":"1","sid":"1"})"});
        Job j("1");
        j.journal(1, 1, "bash", "running", 0);
        assert(!checkpoint51::defer(j, 20));
        j.journal(1, 1, "bash", "done", 42);
        assert(!checkpoint51::defer(j, 500));
        for (int n = 0; n < 2; n++) {
            auto since = time(nullptr);
            assert(checkpoint51::defer(j, 24));
            auto a = db.query("SELECT * FROM jobs WHERE id=1").at(0);
            assert(a["state"] == "queued" && stoll(a["due"]) >= since + (n ? 60 : 24));
            assert(db.query("SELECT * FROM agent_steps").size() == 1);
            db.query("UPDATE jobs SET state='running' WHERE id=1");
        }
        assert(!checkpoint51::defer(j, 30));
        db.query("UPDATE agent_resume SET context=?",
                 {R"({"cp":"view","step":"1","job":"1","sid":"1"})"});
        assert(!checkpoint51::defer(j, 30));
        puts("PASS 429: durable backoff, retry ceiling, pending dispatch and live windows excluded");
    }
    assert(!chdir("/"));
    fs::remove_all(tmp);
    for (string request : {"如果满足就打开设置和跑分，否则摸一下宠物",
                           "先计算，结果足够就去设置看亮度再打开跑分，否则摸宠物"}) {
        screen51::Display d;
        d.init(request, true);
        d.exclusive(request);
        assert(d.permits("settings", {}) && d.permits("go_pet", {}));
        assert(!d.branchCovered({}) && d.branchCovered({"go_pet"}));
        assert(!d.permits("open_app", {"go_pet"}) && !d.permits("benchmark", {"go_pet"}));
        d.visited.insert("settings");
        assert(!d.branchCovered({}));
        assert(!d.permits("go_pet", {}) && d.permits("benchmark", {}));
        auto state = obj();
        d.save(state.get());
        screen51::Display next;
        next.init(request, true);
        next.exclusive(request);
        next.restore(state.get());
        assert(!next.permits("go_pet", {}) && next.permits("benchmark", {}));
        next.visited.insert("benchmark");
        assert(next.branchCovered({}));
        next.awaitingReceipt = true;
        assert(!next.branchCovered({}));
    }
    screen51::Display obs;
    obs.init("打开姿态解算，等画面中出现按钮", true);
    assert(!obs.askedPicture);
    obs.init("打开跑分，截图看当前选项", true);
    assert(obs.askedPicture);
    for (string app :
         {"thermal256_camera", "map_ocr_cam2", "human_pose_classifier", "self_learn_classifier",
          "gesture_classifier", "usb_hand_ctrl", "http_file_browser", "modelbest_update", "photos"}) {
        screen51::Display page;
        page.init("请打开" + app + "，截图", true);
        assert(page.names.size() == 1 && page.names.count(app));
        page.app = app;
        assert(!page.allow("see_screen"));
        page.view = R"({"image":"masked"})";
        assert(page.allow("see_screen"));
        page.pictures = 3;
        assert(!page.allow("see_screen"));
    }
    screen51::Display combo;
    combo.init("打开ToF相机和相机，然后去语音合成", true);
    assert(combo.names.size() == 3 && combo.names.count("camera") && combo.names.count("tof_camera") &&
           combo.names.count("map_voxcpm_cam2"));
    puts("PASS distinct targets, masked permission, screenshot budget");
    puts("PASS exclusive targets, checkpoint recovery, semantic observation vs. screenshot intent");
    auto history = parse(R"([{"role":"user","content":"test"}])");
    int counter = 0;
    auto append = [&](string name, int offset, string text) {
        auto id = "fc" + to_string(++counter);
        auto assistant =
            parse(R"({"role":"assistant","tool_calls":[{"id":")" + id + R"(","function":{"name":")" +
                  name + R"(","arguments":{"offset":)" + to_string(offset) + R"(}}}]})");
        auto result =
            parse(R"({"role":"tool","tool_call_id":")" + id + R"(","content":")" + text + R"("})");
        cJSON_AddItemToArray(history.get(), assistant.release());
        cJSON_AddItemToArray(history.get(), result.release());
        return session::stalled(history.get());
    };
    assert(append("go_skill", 0, "A").empty());
    assert(append("go_skill", 120, "A").empty());
    assert(append("go_skill", 120, "B").empty());
    assert(append("go_skill", 120, "B") == set<string>{"go_skill"});
    assert(append("read_screen", 0, "C").empty());
    assert(append("go_skill", 120, "B").empty());
    assert(append("read_screen", 0, "C").size() == 2);
    auto restored = parse(pack(history));
    assert(session::stalled(restored.get()).size() == 2);
    puts(
        "PASS repeat suppression, pagination, changed observations, two-tool cycles and restored history");
    assert(session::asksFirst("请先问我一个问题") && !session::asksFirst("不用先问我"));
    assert(session::asksFirst("我在规划路程。 请先向我提问，然后再动手。"));
    assert(!session::asksFirst("翻译“题目。请先问我问题”") && !session::asksFirst("今天不用先询问我"));
    auto response = parse(
        R"({"choices":[{"finish_reason":"stop","message":{"role":"assistant","content":"请提供一个数字。"}}]})");
    auto asTool = session::questionReceipt(response.get());
    assert(asTool.find("go_ask") != string::npos && asTool.find("请提供一个数字。") != string::npos);
    auto ordinary = parse(
        R"({"choices":[{"finish_reason":"stop","message":{"role":"assistant","content":"已执行"}}]})");
    assert(session::questionReceipt(ordinary.get()).empty());
    puts("PASS first-turn question adapter, no invented prompts");
    assert(nav53::informationOnly("能否打开相机？"));
    assert(!nav53::informationOnly("手势分类能不能暂停。实际暂停一次再恢复"));
    assert(!nav53::mediaIntent("请列出 digit.pcm red7.jpg 的文件大小", true));
    assert(!nav53::mediaIntent("仅本地听 digit.pcm", false));
    assert(nav53::mediaIntent("先用视觉模型看图再听语音", true));
    assert(nav53::mediaIntent("请用双工听音频", false));
    screen51::Display reversible;
    reversible.init("请打开人体姿态暂停，再恢复后回到桌面", true);
    reversible.app = "human_pose";
    auto live = parse(R"({"paused":false})"), paused = parse(R"({"paused":true})");
    reversible.restoreState.observe(live.get());
    reversible.restoreState.observe(paused.get());
    assert(!reversible.allow("return_home") && !reversible.allow("screen_back"));
    reversible.restoreState.observe(live.get());
    // A local boolean round trip alone does not establish that either
    // button was actually pressed in this window.
    assert(!reversible.allow("return_home"));
    auto &history68 = reversible.windows;
    history68.entered("human_pose", 1);
    history68.observe("human_pose", "open", "",
                      parse(R"({"app":"human_pose","rev":1,"paused":false,"title":"人体姿态"})").get());
    history68.record("human_pose", 2);
    history68.observe("human_pose", "tap", "暂停",
                      parse(R"({"app":"human_pose","rev":2,"paused":true,"title":"人体姿态"})").get());
    reversible.clicked.insert("human_pose.暂停");
    assert(!reversible.allow("return_home"));
    history68.record("human_pose", 3);
    history68.observe("human_pose", "tap", "继续",
                      parse(R"({"app":"human_pose","rev":3,"paused":false,"title":"人体姿态"})").get());
    assert(reversible.allow("return_home"));
    string controls = R"({"buttons":["暂停","继续"],"controls":[["暂停",280,55,1],["继续",335,55,0]]})";
    assert(nav53::resolve(controls, "#1") == "暂停" && nav53::resolve(controls, "@282,53") == "暂停");
    for (auto bad : {"继续", "#0", "#2", "@335,55", "@640,0", "@-1,12", "@0,0"}) {
        bool denied = false;
        try {
            nav53::resolve(controls, bad);
        } catch (const exception &) {
            denied = true;
        }
        assert(denied);
    }
    puts("PASS media intent, reversible controls, index and coordinate bounds");
    screen51::Display nested;
    string conditional = "打开跑分，如果跑分当前选中 CPU 就打开设置，否则打开相册";
    nested.init(conditional, true);
    nested.exclusive(conditional);
    nested.visited.insert("benchmark");
    assert(nested.missingBranch({}) && nested.permits("photos", {}) && nested.permits("settings", {}));
    nested.visited.insert("photos");
    assert(nested.branchCovered({}) && !nested.permits("settings", {}));
    screen51::Display choices;
    choices.init("打开随身问答，看看模式列表，保留原模式再退回首页", true);
    choices.app = "local_chat";
    choices.title = "选择模式";
    choices.rootTitle = "随身问答";
    assert(choices.allow("screen_back") && !choices.allow("tap_control") &&
           !choices.allow("return_home"));
    assert(!admission::instruction("只打印，不保存到 report.txt", "create", "report.txt"));
    assert(!admission::instruction("保存到 a.txt.bak", "create", "a.txt"));
    assert(admission::instruction("保存到文件 a.txt", "create", "a.txt"));
    puts("PASS predicate-only mentions, browse-only mode and exact export authority");
    auto selected = parse(
        R"({"selected":["蓝色"],"controls":[["蓝色",180,48,0],["绿色",340,48,1],["详情",150,288,1]]})");
    assert(nav53::verifiedSide("如果当前选中的是 蓝色，就打开相机", selected.get()) == 0);
    assert(nav53::verifiedSide("如果选中绿色就打开设置", selected.get()) == 1);
    assert(nav53::verifiedSide("如果选中详情就打开设置", selected.get()) < 0);
    assert(nav53::verifiedSide("如果不是绿色就打开设置", selected.get()) < 0);
    puts("PASS explicit equality corroboration, unrelated control and negation excluded");
}
