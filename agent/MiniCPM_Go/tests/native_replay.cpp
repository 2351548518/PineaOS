// Regression only. These two failed inputs were collected AFTER the blind
// comparison. No provider, IPC, foreground, personal database or camera.
#include "../native/agent/runtime/session.hpp"
#include <cassert>
#include <filesystem>
using namespace native_agent;
static void menuRequest(Job &j) {
    const string text =
        "先进入文档识别，查看选择模式的列表，保留当前选择并返回首页。如果列表的第一项是文档解析，"
        "第二站就打开本地视觉，否则就去实时对话。第二站只看首页，不点击。结束回到对话。"
        "只答实际第二站的首页标题原文。";
    j.input = "agent-goal " + text;
    const string first = "map_ocr_cam2", a = "local_vlm", b = "map_omni_cam2";
    for (int y : {10, 40})
        for (string selected : {"文档解析", "正文章节"}) {
            session::Turn t(j);
            auto &d = t.display;
            assert(t.inspectSelector && d.selectorGrant && t.used.empty());
            assert(d.needsListEvidence() && d.names.size() == 3);
            assert(d.permits(first, {}) && !d.permits(a, {}) && !d.permits(b, {}));
            d.windows.entered(first, 1);
            d.visited.insert(first);
            d.app = first;
            d.title = d.rootTitle = "文档识别";
            const string root =
                R"({"app":"map_ocr_cam2","title":"文档识别","buttons":["选择模式"],"controls":[["选择模式",535,47,1]],"mode":"文档解析","rev":1})";
            d.windows.observe(first, "open", "", parse(root).get());
            d.observeChoices(first, root);
            assert(!d.allow("return_home") && d.allow("tap_control"));
            assert(!d.permits(a, {}) && !d.permits(b, {}) && !t.missing().empty());
            assert(!d.selectorControl("文档解析") && d.selectorControl("选择模式"));
            const string options =
                R"({"app":"map_ocr_cam2","title":"选择模式","rev":2,"buttons":["文档解析","正文章节"],"controls":[["文档解析",20,)" +
                to_string(y) + "," + (selected == "文档解析" ? "0" : "1") + "],[\"正文章节\",20,25," +
                (selected == "文档解析" ? "1" : "0") + "]],\"selected\":[\"" + selected + "\"]}";
            d.title = "选择模式";
            d.windows.record(first, 2);
            d.windows.observe(first, "tap", "选择模式", parse(options).get());
            d.observeChoices(first, options);
            assert(d.observedSide == (y == 10 ? 0 : 1));
            assert(d.permits(a, {}) == (y == 10) && d.permits(b, {}) == (y == 40));
            assert(!d.allow("tap_control") && !d.allow("return_home") && d.allow("screen_back"));
            assert(!t.missing().empty());
            auto frame = obj();
            d.save(frame.get());
            assert(evidence63::yes(frame.get(), "selectorGrant70") &&
                   evidence63::yes(frame.get(), "listChecked70"));
        }
    j.context = "{}";
    session::Turn old(j);
    assert(!old.display.selectorGrant && !old.inspectSelector);
    j.context.clear();
}
static void lookup(Job &j) {
    j.input =
        "agent-goal 要找的是把说的话转成文字的应用，帮我实际进去一趟。只读首页，不点击，结束回到对话。只报右上角当前的模式名。";
    if (!board_env::current().browseCandidates().count("speech")) {
        puts("SKIP discovery on missing speech registry");
        return;
    }
    session::Turn t(j);
    assert(t.screen && t.browseOnly && t.discovery.choosing && t.display.names.count("speech"));
    auto request = t.request();
    auto tools = cJSON_GetObjectItemCaseSensitive(request.get(), "tools");
    bool open = false, ask = false;
    for (auto decl = tools->child; decl; decl = decl->next) {
        auto name = str(cJSON_GetObjectItemCaseSensitive(decl, "function"), "name");
        open |= name == "open_app";
        ask |= name == "go_ask";
        assert(t.browseTool(name));
    }
    assert(open && ask && !t.missing().empty());
    auto f = obj();
    t.display.save(f.get());
    assert(evidence63::yes(f.get(), "browseGrant70"));
    t.discovery.bind(t.display, "speech");
    auto bound = obj();
    t.display.save(bound.get());
    j.context = pack(bound);
    session::Turn resume(j);
    assert(resume.display.names.size() == 1 && resume.display.names.count("speech"));
    j.context = "{}";
    session::Turn legacy(j);
    assert(!legacy.discovery.choosing);
    j.context.clear();
    puts("PASS routing, single-target narrowing and legacy grant isolation");
}
int main() {
    assert(geteuid() != 0);
    char scratch[] = "/tmp/replay70.XXXXXX";
    assert(mkdtemp(scratch) && !chdir(scratch));
    {
        Store db;
        db.query(
            "INSERT INTO jobs(id,sid,kind,text,model,state,due,period,ts,verify) VALUES (1,1,'chat','agent-goal qa','','running',0,0,1,4)");
        db.query("INSERT INTO agent_resume(job,sid,cursor,context) VALUES(1,1,0,'')");
        Job j("1");
        lookup(j);
        menuRequest(j);
    }
    assert(!chdir("/tmp"));
    std::filesystem::remove_all(scratch);
    puts("PASS no menu, two possible row orders x two independent selected values");
}
