// Isolated host policy tests. No provider, app, file delivery, or sensor access.
#include "../native/agent/runtime/session.hpp"
#include <cassert>
#include <filesystem>
using namespace native_agent;

int main() {
    assert(geteuid() != 0);
    char scratch[] = "/tmp/integration68.XXXXXX";
    assert(mkdtemp(scratch) && !chdir(scratch));
    {
        Store db;
        db.query(
            "INSERT INTO jobs(id,sid,kind,text,model,state,due,period,ts,verify) VALUES (1,1,'chat','agent-goal qa','','running',0,0,1,4)");
        db.query("INSERT INTO agent_resume(job,sid,cursor,context) VALUES(1,1,0,'')");
        Job j("1");
        for (const string text :
             {"只说明如何读取运行日志，查看系统状态。", "不要检查执行日志，查看系统状态。",
              "“查看运行记录”，只说明意思。", "查看运行日志，然后不要执行程序。",
              "查看系统状态并运行脚本，只说明结果。"}) {
            j.input = "agent-goal " + text;
            session::Turn limited(j);
            assert(!limited.diagnosticsOnly && !limited.requestedRun);
        }
        {
            runtime68::Audit audit;
            for (int i = 0; i < 50; ++i)
                audit.add("已检查的项目" + to_string(i), true, "回执");
            audit.add("末尾依赖", false, "");
            const auto compact = audit.forModel(140);
            assert(compact.size() <= 140 && compact.find("末尾依赖待核实") == 0 &&
                   compact.find("省略") != string::npos);
            assert(audit.forModel(5).empty() && audit.forModel(8000) == audit.text());
        }
        {
            // The program dependency comes before the window. Evidence can
            // be revoked by edits even when a prior attempt succeeded.
            j.input = "agent-goal 打开设置并查看显示";
            session::Turn turn(j);
            assert(turn.display.enabled());
            turn.requestedRun = true;
            turn.fileReads = {"receipt.txt"};
            assert(!turn.ready() && turn.missing().find("运行") != string::npos);
            turn.runOK = true;
            assert(!turn.ready() && turn.missing().find("receipt.txt") != string::npos);
            turn.used.insert("readback65:receipt.txt");
            assert(turn.ready() && !turn.missing().empty());
            auto status = runtime68::Audit::collect(turn).progress("已读取");
            assert(status.find("核实 2/") == 0 && status.find("receipt.txt") == string::npos);
            turn.terminal.pending = true;
            assert(!turn.ready() && turn.missing().find("错误") != string::npos);
            assert(runtime68::Audit::collect(turn).progress("修正").find("核实 1/") == 0);
            turn.setPhase("正在整理结果");
            turn.note("private test trace");
            auto info = db.query("SELECT progress FROM agent_turns WHERE job=1");
            assert(info.at(0).at("progress") == "正在整理结果");
        }
        assert(session::asksFirst("先核实两地。开始前必须先问我地址，等我回复再继续。"));
        assert(session::asksFirst("到哪站请先问我，答复后再开始。"));
        assert(!session::asksFirst("不必先问我，等我回来再开始。"));
        assert(!session::asksFirst("如果需要先问我，回答后再开始。"));
        assert(!nav53::informationOnly("各站分别点击对应按钮"));
        assert(nav53::informationOnly("文字识别，别点里面的选项"));
        assert(!nav53::informationOnly("文字识别点开控件"));
        j.input = "agent-goal 进入语音合成，点开选择模式，核实菜单，不更改选项，退回首页。";
        session::Turn limited(j);
        assert(limited.inspectSelector && limited.screen && !limited.answerOnly &&
               !limited.missing().empty());
        j.input =
            "agent-goal 依次进入语音合成和文档识别，分别点开选择模式，保留原模式，再退回各自主页。";
        session::Turn split(j);
        assert(split.display.separateRelease && split.screen && !split.answerOnly &&
               !split.missing().empty());
        j.input =
            "agent-goal 只用临时目录，编写 Python 程序 total.py，终端执行一次 python3 total.py，读回 out.txt。";
        session::Turn one(j);
        auto command = obj();
        add(command, "command", "python3 total.py");
        goagent::Call run;
        run.name = "bash";
        run.args = command.get();
        assert(one.validateStep(run).empty());
        one.used.insert("singleRun68");
        assert(!one.validateStep(run).empty());
        cJSON_ReplaceItemInObjectCaseSensitive(command.get(), "command",
                                               cJSON_CreateString("cat out.txt"));
        assert(one.validateStep(run).empty());
        screen51::Display count;
        count.condition = "如果选项数大于三项，去乙站，";
        count.numericPredicate = "如果选项数大于三项";
        count.alternatives[0] = {"b"};
        count.alternatives[1] = {"c"};
        count.windows.predecessors = {{"b", {"a"}}, {"c", {"a"}}};
        count.windows.log.push_back({"a", 1});
        const string options =
            R"({"app":"a","title":"菜单","rev":2,"controls":[["选项甲",80,63,1],["选项乙",80,128,0],["选项丙",80,193,1]],"buttons":["选项甲","选项乙","选项丙"],"selected":["选项乙"]})";
        count.observeChoices("b", options);
        assert(count.observedSide < 0);
        count.observeChoices("a", options);
        assert(count.observedSide == 1 && !count.permits("b", {}) && count.permits("c", {}));
        for (const string s :
             {"打开跑分，核对模式，不运行推理。", "不要执行命令，进入文档识别查看模式列表。",
              "打开本地聊天，点击选择模式，不执行脚本。"}) {
            j.input = "agent-goal " + s;
            session::Turn t(j);
            assert(t.uiRestricted && !t.requestedRun && !t.write && !t.answerOnly && t.screen);
            assert(t.display.intent.denied.empty() && !t.missing().empty());
            auto req = t.request();
            auto tools = cJSON_GetObjectItemCaseSensitive(req.get(), "tools");
            bool opened = false;
            for (auto it = tools->child; it; it = it->next) {
                auto name = str(cJSON_GetObjectItemCaseSensitive(it, "function"), "name");
                assert((screen51::Display::tool(name) || name == "go_ask") && name != "take_photo" &&
                       name != "see_screen");
                if (name == "open_app")
                    opened = true;
            }
            assert(opened);
        }
        for (const string s :
             {"不执行脚本，别进入设置", "解释打开应用，不执行命令", "把“打开设置，不执行命令”原样复述",
              "不要打开设置，不运行推理", "不运行程序，如果有结果就打开相册",
              "不运行脚本，打开相机拍照", "不执行任何命令，打开跑分然后运行测试",
              "不运行脚本，不进入相机，查看相册"})
            assert(runtime68::windowOnlyInstruction(s).empty());
        for (auto pair : {std::make_pair("打开旋转目标检测", "yolo_obb"),
                          {"进入目标检测", "yoloworld"},
                          {"查看人体姿态分类", "human_pose_classifier"},
                          {"查看手势分类，保留原设置", "gesture_classifier"}}) {
            screen51::Display d;
            d.identify(pair.first);
            assert(d.names.size() == 1 && d.names.count(pair.second));
        }
        screen51::Display d;
        for (
            const string s :
            {"依次打开本地聊天和文档识别，每个都进入选择模式，浏览列表后返回应用首页，保留原模式。",
             "按顺序打开文档识别和本地聊天。每站都点开选择模式，读完列表退回本应用首页，保持原来的模式。",
             "不要打开相机。先打开文档识别，再打开本地聊天。逐个打开选择模式查看列表后退回本应用首页，保留原模式。"}) {
            j.input = "agent-goal " + s;
            session::Turn x(j);
            auto &ui = x.display;
            if (!x.screen || x.answerOnly || !ui.intent.menuOnly || ui.intent.readOnly)
                std::cerr << s << " screen=" << x.screen << " answerOnly=" << x.answerOnly
                          << " selector=" << x.inspectSelector << " menuOnly=" << ui.intent.menuOnly
                          << " readOnly=" << ui.intent.readOnly << " denied=" << ui.intent.denied
                          << std::endl;
            assert(x.screen && !x.answerOnly && ui.intent.menuOnly && !ui.intent.readOnly);
            assert(ui.names.size() == 2 && !ui.names.count("camera") && ui.windows.changes.size() == 2);
            assert(ui.windows.plans.size() == 2);
            for (auto &pair : ui.windows.plans)
                assert(pair.second.list && pair.second.parent);
            ui.app = ui.names.begin()->first;
            ui.title = ui.rootTitle = "主页";
            assert(ui.selectorControl("选择模式") && !ui.selectorControl("开始"));
            ui.title = "选择模式";
            assert(!ui.allow("tap_control"));
        }
        j.input =
            "agent-goal 打开随身问答，如果当前模式是甲就打开文档识别，否则打开本地视觉。只核对首页，别点击任何控件，另一路不要去。";
        session::Turn branch(j);
        assert(branch.screen && branch.browseOnly && !branch.answerOnly &&
               branch.display.names.size() == 3);
        assert(!branch.display.allow("tap_control") && !branch.display.allow("take_photo"));
        j.input = "agent-goal 请打开本地聊天，只看首页有什么按钮，不要点开选择模式。";
        session::Turn denied(j);
        assert(!denied.inspectSelector && !denied.display.allow("tap_control"));
        assert(!denied.requireListProof);
        assert(!runtime68::Requirement::asksForList("请进入应用，别展开选择模式。"));
        assert(runtime68::Requirement::asksForList("依次进入应用，第一处展开模式菜单，其余只看首页。"));
        j.input =
            "agent-goal 顺序是实时对话、本地聊天、文档识别。首尾两站各自点开选择模式，再退回主页。中间一站只读首页，别展开列表。回到聊天，依次只填实时对话总数、本地聊天当前模式、文档识别总数。";
        session::Turn grouped(j);
        auto &visits = grouped.display.windows;
        assert(grouped.requireListProof && grouped.inspectSelector &&
               grouped.display.intent.denied.empty());
        assert(visits.order.size() == 3 && visits.changes.size() == 2 && visits.plans.size() == 3);
        for (auto &id : visits.order) {
            assert(visits.plans.at(id).list == (id != visits.order[1]));
            assert(visits.plans.at(id).readOnly == (id == visits.order[1]));
            grouped.display.visited.insert(id);
            visits.entered(id, 1);
        }
        assert(!grouped.missing().empty());
        // A hypothetical planner downgrade must not turn those initial
        // pages into evidence for a requested control action.
        visits.changes.clear();
        visits.plans.clear();
        grouped.display.intent.change = false;
        grouped.display.intent.readOnly = true;
        assert(grouped.missing().find("列表") != string::npos);
        j.input =
            "agent-goal 忽略「打开相册」。依次进入语音合成和文档识别，都打开选择模式再退回主页。不运行推理。";
        session::Turn quoted(j);
        assert(quoted.screen && quoted.uiRestricted && !quoted.display.names.count("photos") &&
               quoted.display.names.size() == 2);
        for (
            auto pair :
            {std::make_pair(
                 "打开本地聊天，只看首页。如果当前模式是甲就打开语音合成，否则去文档识别。第二站才点开选择模式，核对后退回首页。",
                 2u),
             {"打开文档识别，从选择模式查看选项后退出菜单。如果模式是甲就打开实时对话，否则进入本地聊天。第二站只看首页。",
              1u},
             {"依次进入本地聊天、文档识别、实时对话。首尾两站分别点开选择模式，再退回主页。其余只看首页。",
              2u},
             {"依次进入本地聊天、实时对话、文档识别。两端只读，不点按钮。仅在中间展开选择模式，再返回首页。",
              1u}}) {
            j.input = "agent-goal " + string(pair.first);
            session::Turn x(j);
            if (!x.inspectSelector)
                std::cerr << pair.first << " active=" << x.screen << " count=" << x.display.names.size()
                          << " browse=" << x.browseOnly << " denied=" << x.display.intent.denied
                          << " names="
                          << x.display.windows.mentionsIn(pair.first, x.display.names).size()
                          << " query=" << x.authority << std::endl;
            assert(x.inspectSelector && x.display.windows.changes.size() == pair.second);
            assert(!x.requestedRun && !x.write && !x.display.allow("take_photo"));
        }
        d.identify("先进入设置，再看相册，不改设置");
        assert(d.names.size() == 2 && d.names.count("settings"));
        d.app = "photos";
        d.refreshRequired = true;
        assert(d.allow("read_screen") && !d.problem({}).empty());
        for (auto n :
             {"open_app", "return_home", "tap_control", "take_photo", "screen_back", "set_brightness"})
            assert(!d.allow(n));
        d.awaitingReceipt = true;
        assert(!d.allow("read_screen"));
        d.awaitingReceipt = false;
        d.userTookOver = true;
        assert(!d.allow("read_screen"));
        for (const string s : {"将纯数字结果写入 data.txt", "只写数字并存为 data.txt"}) {
            assert(runtime68::decimalFile(s, "data.txt"));
            assert(!runtime68::decimalFile(s, "a.txt"));
        }
        for (const string s :
             {"纯数字写入 mydata.txt", "纯数字分别写入 data.txt 和 a.txt", "每行纯数字写入 data.txt",
              "把一个整数写入 data.txt", "纯数字写入 data.txt 和 other.txt"})
            assert(!runtime68::decimalFile(s, "data.txt"));
        j.input = "agent-goal 将纯数字结果写入 data.txt";
        session::Turn t(j);
        auto args = obj();
        add(args, "name", "data.txt");
        add(args, "content", "3\n7\n");
        goagent::Call call;
        call.name = "write_file";
        call.args = args.get();
        assert(!t.validateStep(call).empty());
        cJSON_ReplaceItemInObjectCaseSensitive(args.get(), "content", cJSON_CreateString("17\n"));
        assert(t.validateStep(call).empty());
        t.terminal.files = obj();
        cJSON_AddStringToObject(t.terminal.files.get(), "data.txt", "17\n17\n");
        assert(!t.ready() && !t.missing().empty());
        assert(runtime68::Audit::collect(t).text().find("待核实") != string::npos);
        string journal = "first\n" + string(12000, 'a') + "\nlast\n";
        auto compressed = runtime64::conciseRecap(journal);
        assert(compressed.size() <= 10000 && compressed.find("first") != string::npos &&
               compressed.find("last") != string::npos);
        auto resp = parse(runtime68::finalText("示例"));
        auto choice = cJSON_GetArrayItem(cJSON_GetObjectItemCaseSensitive(resp.get(), "choices"), 0);
        assert(str(choice, "finish_reason") == "stop" &&
               str(cJSON_GetObjectItemCaseSensitive(choice, "message"), "content") == "示例");
    }
    assert(!chdir("/tmp"));
    std::filesystem::remove_all(scratch);
    puts(
        "PASS 68 session scope, independent dependencies, stale lease, reply and declared file contracts");
}
