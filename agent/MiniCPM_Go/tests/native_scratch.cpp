// Exercise real request binding with an isolated, unprivileged job.
// No model, daemon, network or user workspace required.
#include "../native/agent/runtime/session.hpp"
#include <cassert>
#include <filesystem>
using namespace native_agent;
int main() {
    assert(geteuid() != 0);
    char directory[] = "/tmp/scope65.XXXXXX";
    assert(mkdtemp(directory) && !chdir(directory));
    {
        Store db;
        db.query(
            "INSERT INTO jobs(id,sid,kind,text,model,state,due,period,ts,verify) VALUES (1,1,'chat','agent-goal scope','','running',0,0,1,4)");
        db.query("INSERT INTO agent_resume(job,sid,cursor,context) VALUES(1,1,0,'')");
        Job job("1");
        job.input =
            "agent-goal 请在沙盒用终端运行程序 example.py 复现错误并修正，不允许写死结果。\nprint('sample')";
        session::Turn repair(job);
        assert(repair.sandboxRun && repair.requestedRun && repair.scratchOnly && repair.reproduce);
        assert(!repair.write && !repair.screen && !repair.ready());
        assert(repair.goalState.sealed && repair.goalState.has("program"));
        repair.runOK = true;
        assert(!repair.ready());
        repair.used.insert("reproduced65");
        assert(!repair.ready());
        repair.used.insert("revised65");
        assert(repair.ready());
        assert(!repair.repairTool("go_files") && !repair.repairTool("open_app"));
        job.input =
            "agent-goal 请在临时目录运行程序。生成 daily.json。执行 cat daily.json 核对。禁止编造结果。";
        session::Turn combined(job);
        assert(combined.sandboxRun && combined.write && combined.fileReads.count("daily.json"));
        combined.runOK = true;
        assert(!combined.ready());
        assert(runtime64::delivery::select(combined).active.empty());
        assert(session::qualityLimitedRun("只用本次临时沙盒。请用命令行运行程序。禁止硬编码答案。"));
        assert(session::outputConstraints("预设答案、猜测输出或者编造返回值", false));
        assert(!session::outputConstraints("猜测输出或写文件", false));
        assert(!session::outputConstraints("事先改写", false));
        assert(!session::outputConstraints("提前修改或执行", true));
        assert(session::qualityLimitedRun(
            "请在临时目录原样写入程序 fix.py。不能预先改写。用终端运行再修正，重现报错。禁止预设结果与猜测答案。\nprint(3)"));
        assert(!session::qualityLimitedRun("请在临时目录执行程序。不能预先改写。禁止编造结果。"));
        for (const string deny : {"不要执行", "也禁止运行", "不用运行", "不执行", "先问我", "仅解释",
                                  "禁止打开相机", "请勿实际运行", "不许执行", "等我确认后再执行"}) {
            job.input = "agent-goal 在临时目录运行程序。不要编造输出。" + deny;
            session::Turn t(job);
            assert(!t.sandboxRun && !t.requestedRun);
        }
        assert(!session::qualityLimitedRun("请用终端执行代码。不要写死答案。"));
        assert(!session::qualityLimitedRun("没有要求你在临时目录执行脚本。不要写死答案。"));
        assert(!session::qualityLimitedRun("引用“请在临时目录运行程序”。禁止编造结果。"));
        assert(!session::qualityLimitedRun("请在临时目录运行程序。不要写死结果或执行。"));
        assert(!session::qualityLimitedRun("请在临时目录运行程序。不要写死结果。\n不要执行程序。"));
        assert(!session::qualityLimitedRun("请在临时目录运行程序。\n原样输出。"));
        for (const string where :
             {"仅限于临时目录", "仅用临时文件夹", "只在 沙盒 里", "放在临时工作目录"}) {
            job.input = "agent-goal " + where + "生成 daily.json。执行 cat daily.json 核对。";
            session::Turn t(job);
            assert(t.scratchOnly && t.write && t.fileReads.count("daily.json") && !t.ready());
            const auto plan = runtime64::delivery::select(t);
            assert(plan.active.empty() && plan.scratch.count("daily.json"));
            add(t.terminal.files, "daily.json", "{}");
            // A preceding successful script cannot prove a later read.
            t.runOK = t.goalState.executed = true;
            t.used.insert("bash");
            assert(!t.ready() && !t.missing().empty());
            t.used.insert("readback65:daily.json");
            assert(t.ready() && t.missing().empty());
            assert(runtime64::deliver(t).empty() && t.created.empty());
            cJSON_DeleteItemFromObjectCaseSensitive(t.terminal.files.get(), "daily.json");
            assert(!t.missing().empty());
        }
        job.input = "agent-goal 请在工作区创建 daily.json";
        session::Turn kept(job);
        assert(!kept.scratchOnly && kept.write && kept.fileReads.empty());
        assert(runtime64::delivery::select(kept).active.count("daily.json"));
    }
    assert(chdir("/tmp") == 0);
    std::filesystem::remove_all(directory);
    puts(
        "PASS scratch65: request binding, separate read, no export, missing evidence and retained output");
}
