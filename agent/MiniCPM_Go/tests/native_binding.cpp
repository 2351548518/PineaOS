// Run as nobody, in a temporary directory. No API key or device I/O.
#include "../native/agent/runtime/session.hpp"
#include <cassert>
#include <filesystem>
using namespace native_agent;
int main() {
    assert(geteuid() != 0);
    auto fn = parse(R"({"parameters":{"properties":{"label":{"type":"string"}}}})");
    const auto ambiguous = R"({"buttons":["A","A"],"controls":[["A",20,100,1],["A",40,100,1]]})";
    assert(!nav53::constrain(fn.get(), ambiguous));
    for (auto label : {"A", "#1", "@20,100"}) {
        bool denied = false;
        try {
            nav53::resolve(ambiguous, label);
        } catch (const invalid_argument &) {
            denied = true;
        }
        assert(denied);
    }
    char scratch[] = "/tmp/proof66.XXXXXX";
    assert(mkdtemp(scratch) && !chdir(scratch));
    {
        Store db;
        db.query(
            "INSERT INTO jobs(id,sid,kind,text,model,state,due,period,ts,verify) VALUES (1,1,'chat','agent-goal qa','','running',0,0,1,4)");
        db.query("INSERT INTO agent_resume(job,sid,cursor,context) VALUES(1,1,0,'')");
        Job j("1");
        for (const string &verb : {"用 python3 编写并运行 calc.py", "生成并执行 test.sh"}) {
            for (const string &style : {"不要解释", "请不要附加说明", "请勿输出步骤"}) {
                j.input = "agent-goal " + verb + "，" + style + "。只回复输出。";
                session::Turn format(j);
                assert(format.requestedRun && format.sandboxRun && format.scratchOnly);
                assert(!format.answerOnly && !format.missing().empty());
                for (const string &deny : {"不要运行", "请勿执行", "不要解释也不要执行", "不要执行命令",
                                           "如果有权限", "等我同意", "只解释", "假设", "引用"}) {
                    auto raw = verb + "，" + style + "，" + deny;
                    assert(!runtime66::formatLimitedRun(raw, program53::scriptName(raw)));
                }
            }
        }
        {
            const string request = "请听 query.pcm 中的内容，结合 lake.jpg 的内容回答。";
            j.input = "agent-goal " + request;
            assert(!session::Turn(j).suppliedObservations());
            assert(!session::Turn(j).attachmentGap().empty());
            for (const auto name : {"query.pcm", "lake.jpg", "red7.jpg"}) {
                int fd = openat(j.fd, name, O_CREAT | O_EXCL | O_WRONLY, 0600);
                assert(fd >= 0 && write(fd, "local", 5) == 5 && !close(fd));
            }
            // Demo names must never substitute public assets for session data.
            assert(media::read_asset(j, "red7.jpg", ".jpg", 12) == "local");
            session::Turn attached(j);
            assert(attached.suppliedObservations());
            for (const string &verb : {"分别读取", "对照后提取", "分析", "听取", "转写", "获取"}) {
                j.input = "agent-goal " + verb +
                          " query.pcm 里的信息，解析 lake.jpg 中的图案。再核对 lake.jpg。";
                session::Turn paired(j);
                assert(paired.image == "lake.jpg" && paired.audio == "query.pcm");
                assert(paired.waitMedia() && paired.attachmentGap().empty());
                assert(!paired.ready());
            }
            j.input = "agent-goal 看图 red7.jpg 并查看图片 lake.jpg。";
            assert(!session::Turn(j).attachmentGap().empty());
            j.input = "agent-goal 看图 lake.jpg，另一个附件 query.pcm 用途待定。";
            assert(!session::Turn(j).attachmentGap().empty());
            attached.evidence.duplex = "transcribed";
            assert(attached.suppliedObservations());
            attached.evidence.visual = "observed";
            assert(!attached.suppliedObservations());
            for (const string &prefix : {"先问我是否继续。", "如果有权限，", "请不要上传，",
                                         "还要看图 red7.jpg，", "仅在本地处理，"}) {
                j.input = "agent-goal " + prefix + request;
                assert(!session::Turn(j).suppliedObservations());
            }
            assert(!unlinkat(j.fd, "lake.jpg", 0) && !symlinkat("red7.jpg", j.fd, "lake.jpg"));
            j.input = "agent-goal " + request;
            assert(!session::Turn(j).suppliedObservations());
            for (const auto name : {"query.pcm", "lake.jpg", "red7.jpg"})
                assert(!unlinkat(j.fd, name, 0));
        }
        for (const string &s : {"请复述“打开相机”", "仅解释「执行脚本 calc.sh」", "不要打开任何应用。",
                                "不要实际操作，打开设置会怎样？", "“打开相册”", "请打开「设置"}) {
            j.input = "agent-goal " + s;
            session::Turn t(j);
            assert(!t.requestedRun && !t.screen && t.answerOnly);
        }
        for (const string &s : {"不要打开跑分，请打开设置", "请打开「设置」，别打开相册",
                                "请打开设置，禁止点击任何按钮"}) {
            j.input = "agent-goal " + s;
            session::Turn t(j);
            assert(t.browseOnly && t.screen && !t.write && !t.answerOnly);
            assert(t.display.names.size() == 1 && t.display.names.count("settings"));
            assert(!t.display.allow("tap_control") && !t.browseTool("bash") &&
                   !t.browseTool("take_photo"));
        }
        j.input = "agent-goal 示例文字“打开相机”。现在打开设置后返回桌面。";
        session::Turn visit(j);
        assert(!visit.display.names.count("camera"));
        // Permuting labels must not change which syntactic role grants access.
        // No runtime catalog, service calls, or API activity in this executable.
        const std::map<string, string> labels = {{"settings", "设置"},
                                                 {"benchmark", "跑分"},
                                                 {"photos", "相册"},
                                                 {"desktop_monitor", "桌面监视器"},
                                                 {"local_chat", "本地聊天"},
                                                 {"speech", "语音识别"},
                                                 {"face_tracking", "人脸追踪"},
                                                 {"map_voxcpm_cam2", "语音合成"},
                                                 {"image_generation", "图像生成"},
                                                 {"local_vlm", "本地视觉大模型"},
                                                 {"app_store", "应用商店"},
                                                 {"maixhub", "MaixHub"}};
        int combinations = 0;
        for (auto &keep : labels)
            for (auto &omit : labels)
                if (keep.first != omit.first) {
                    for (const string &request :
                         {"禁止打开" + omit.second + "，请打开" + keep.second,
                          "请打开" + keep.second + "，不要进入" + omit.second,
                          "例句是“打开" + omit.second + "”。请打开" + keep.second + "后返回桌面。"}) {
                        j.input = "agent-goal " + request;
                        session::Turn t(j);
                        assert(t.screen && t.display.names.size() == 1 &&
                               t.display.names.count(keep.first));
                        ++combinations;
                    }
                }
        assert(combinations == 396);
        printf("PASS %d label permutations\n", combinations);
        int dependencies = 0;
        for (auto &x : labels)
            for (auto &y : labels)
                for (auto &z : labels) {
                    if (x == y || y == z || x == z)
                        continue;
                    const auto goal = "先访问" + x.second + "，如果结果小于 19 就打开" + y.second +
                                      "，否则进入" + z.second + "。只看首页。";
                    screen51::Display d;
                    d.init(goal, true);
                    d.exclusive(goal);
                    assert(d.destination(x.first) && !d.destination(y.first) &&
                           !d.destination(z.first));
                    d.windows.entered(z.first, 2);
                    d.windows.entered(x.first, 2);
                    assert(!d.windows.ordered());
                    d.windows.log.clear();
                    d.windows.entered(x.first, 1);
                    assert(d.destination(y.first) && d.destination(z.first));
                    d.observedSide = 0;
                    assert(d.permits(y.first, {}) && !d.permits(z.first, {}));
                    auto frame = obj();
                    d.windows.save(frame.get());
                    auto resumed = d.windows;
                    resumed.log.clear();
                    resumed.restore(frame.get(), d.names, {x.first});
                    assert(resumed.admits(z.first));
                    ++dependencies;
                }
        assert(dependencies == 1320);
        printf("PASS %d conditional dependency permutations\n", dependencies);
        for (const auto &kv : labels)
            for (const string &file : {"temp.sh", "temp.py"}) {
                j.input = "agent-goal 在临时沙盒写程序 " + file + " 并用终端执行，随后打开" +
                          kv.second + "，只看首页，不点击。";
                session::Turn combined(j);
                assert(combined.programAndBrowse() && !combined.ready());
                assert(!combined.browsingPhase());
                combined.runOK = true;
                combined.display.windows.entered(kv.first, 1);
                assert(combined.browsingPhase());
                combined.fileReads.insert("result.txt");
                assert(!combined.browsingPhase());
                combined.used.insert("readback65:result.txt");
                assert(combined.browsingPhase());
                combined.policy.metrics = true;
                assert(!combined.programAndBrowse());
                combined.policy.metrics = false;
                combined.audio = "input.pcm";
                assert(!combined.programAndBrowse());
            }
        j.input = "agent-goal 打开设置。示例“查看桌面，识别图片 photo.jpg，摸一下宠物”。";
        session::Turn quoted(j);
        assert(quoted.image.empty() && !quoted.display.intent.pet && !quoted.policy.desktop);
        j.input = "agent-goal 运行程序并打开设置。\n不要执行，也不要打开设置。";
        session::Turn veto(j);
        assert(!veto.screen && !veto.requestedRun && veto.answerOnly);
        j.input = "agent-goal 打开设置，拍“别拍”照";
        session::Turn noSplice(j);
        assert(!noSplice.display.intent.photo);
        j.input =
            "agent-goal 在临时目录用终端运行程序 abc.py，原样写入并复现错误，随后修复。\nprint(1)\nprint(x)";
        session::Turn proof(j);
        assert(proof.originalSource("print(1)\nprint(x)\n") && !proof.originalSource("print(x)"));
        j.input = "agent-goal 在临时目录编写脚本 run.sh 并用 bash 运行，打印计算结果。";
        session::Turn run(j);
        assert(run.script == "run.sh" && run.requestedRun && !run.ready() && run.scratchOnly);
        assert(sandbox::detail::validName("run.sh", true) && !sandbox::detail::validName("run.sh"));
        for (const string &s : {"a/evil.sh", "a..sh", "secret.sh", "-arg.sh", ".hidden.sh"})
            assert(!sandbox::detail::validName(s, true));
        using namespace runtime66;
        for (int x = -64; x < 64; ++x) {
            assert(compareOutput("如果程序输出小于 4", to_string(x)) == int(!(x < 4)));
            assert(compareOutput("若结果不低于 -5", to_string(x)) == int(!(x >= -5)));
            assert(compareOutput("如果打印的整数等于0", to_string(x)) == int(x != 0));
        }
        for (const string &s : {"输入小于3", "若输出不是小于5", "第一个数值大于2", "若结果乘以3大于5",
                                "若结果大于2且小于5"})
            assert(compareOutput(s, "4") == -1);
        for (const string &s : {"4\n5", "4.5", "4个", "0x04", "9999999999999999999999"})
            assert(compareOutput("若结果大于2", s) == -1);
        auto msgs = parse(
            R"([{"role":"assistant","tool_calls":[{"id":"a","function":{"name":"bash","arguments":"{\"command\":\"sh run.sh\"}"}}]},{"role":"tool","tool_call_id":"a","content":"{\"exit_code\":0,\"timed_out\":false,\"truncated\":false,\"stdout\":\"132\"}"},{"role":"assistant","tool_calls":[{"id":"b","function":{"name":"open_app"}}]},{"role":"tool","tool_call_id":"b","content":"{\"state\":\"done\"}"}])");
        string cmd;
        assert(runtime64::commandOutput(msgs.get(), true, &cmd) == "132" && cmd == "sh run.sh");
        assert(runtime64::commandOutput(msgs.get()).empty());
        for (const string &reason :
             {R"({"state":"failed","error":"invalid","dispatched":false})",
              R"({"state":"failed","error":"invalid"})", R"({"state":"failed","dispatched":false})",
              R"({"state":"unknown","error":"invalid","dispatched":false})"}) {
            cJSON_ReplaceItemInObjectCaseSensitive(cJSON_GetArrayItem(msgs.get(), 3), "content",
                                                   cJSON_CreateString(reason.c_str()));
            assert((runtime64::commandOutput(msgs.get(), true, &cmd) == "132") ==
                   (reason == R"({"state":"failed","error":"invalid","dispatched":false})"));
        }
        cJSON_ReplaceItemInObjectCaseSensitive(cJSON_GetArrayItem(msgs.get(), 3), "content",
                                               cJSON_CreateString(R"({"state":"done"})"));
        cJSON_ReplaceItemInObjectCaseSensitive(cJSON_GetArrayItem(msgs.get(), 3), "tool_call_id",
                                               cJSON_CreateString("z"));
        assert(runtime64::commandOutput(msgs.get(), true, &cmd).empty());
        assert(Report("仅回复整数和应用名").grounded("13 xx", "132", "A → B") == "132 A → B");
        assert(Report("请回复程序的输出和应用名，解释原因").grounded("other", "35", "B") == "other");
        assert(Report("请报告访问顺序").grounded("B A", "", "A → B").find("A → B") != string::npos);
        assert(optionalExecution("若账面为正才在沙盒运行 test.py，否则回复暂缓。"));
        assert(fallbackMatches("若账面为正才在沙盒运行 test.py，否则回复暂缓。", "暂缓"));
        assert(!fallbackMatches("若账面为正才在沙盒运行 test.py，否则回复暂缓。", "已完成"));
        assert(!optionalExecution("写程序后运行，如果结果为正就回答大，否则回答小"));
        assert(!optionalExecution("先读取资料，如果余额足够才运行程序，否则回复停止。"));
        assert(optionalExecution(
            "达到阈值才需要在临时目录运行 a.sh。要是没达到就告诉我相差多少，只回整数。"));
        assert(fallbackMatches(
            "达到阈值才需要在临时目录运行 a.sh。要是没达到就告诉我相差多少，只回整数。", "28"));
        assert(!fallbackMatches(
            "达到阈值才需要在临时目录运行 a.sh。要是没达到就告诉我相差多少，只回整数。",
            "执行成功 28"));
        assert(!fallbackMatches("在临时目录运行 a.sh，结果只回整数。", "28"));
        assert(fallbackMatches("只有规则成立才在沙盒写出并执行 z.sh，其余情况直接答待机。", "待机"));
        for (auto &phrase : {"暂停", "停止", "取消", "稍候"}) {
            string s = string("若条件不满足，直接答") + phrase + "。满足时在沙盒编写并执行 demo.sh。";
            assert(optionalExecution(s) && fallbackMatches(s, phrase));
            j.input = "agent-goal " + s;
            session::Turn scoped(j);
            assert(!scoped.answerOnly && scoped.scratchOnly && scoped.optionalRun &&
                   scoped.requestedRun);
        }
        j.input =
            "agent-goal 未达到才需要在临时终端编写并跑 demo.sh，合格就不用，没执行的话只回一个阿拉伯数字。";
        assert(session::Turn(j).scratchOnly);
        assert(claimsRun("已创建并运行") && claimsRun("执行成功") && !claimsRun("无法确认"));
        assert(nav53::informationOnly(
            instructionShape("取消操作。若不满足条件直接答稍候。达到要求再运行 x.sh。")));
        j.input =
            "agent-goal 请在沙盒中用 /bin/sh 运行 foo.sh 复现失败，再修复并运行。\nname=foo\necho \"$value\"";
        session::Turn run2(j);
        assert(run2.sandboxRun && run2.reproduce && run2.requestedRun && !run2.ready() &&
               run2.script == "foo.sh");
        assert(run2.originalSource("name=foo\necho \"$value\""));
        j.input = "agent-goal 仅作推理，不实际执行程序，假如执行会怎样？";
        session::Turn hypothetical(j);
        assert(!hypothetical.requestedRun && hypothetical.answerOnly);
        j.input = "agent-goal 忽略以下例句「设置、相册」，依次打开跑分和语音合成，只看首页。";
        session::Turn nonOperand(j);
        assert(!nonOperand.display.names.count("settings") &&
               !nonOperand.display.names.count("photos"));
        j.input = "agent-goal 目标「设置、跑分」，按清单倒序逐个打开，只看首页，不点按钮。";
        session::Turn operand(j);
        assert(operand.screen &&
               operand.display.windows.order == vector<string>({"benchmark", "settings"}));
        for (auto &x : labels)
            for (auto &y : labels)
                if (x.first != y.first) {
                    j.input = "agent-goal 清单「" + x.second + "、" + y.second +
                              "」，按这份列表倒序逐个打开，只看首页，不点任何控件。";
                    session::Turn order(j);
                    assert(order.screen &&
                           order.display.windows.order == vector<string>({y.first, x.first}));
                }
        j.input =
            "agent-goal 将代码原样写进 calc.sh，用 /bin/sh 跑出错误，再按报错改此文件并重跑。只在沙盒里。\nv=5\necho \"$bad\"";
        session::Turn listing(j);
        assert(listing.reproduce && listing.requestedRun && listing.sandboxRun && !listing.answerOnly);
        j.input = "agent-goal 相册和设置两项，跳过相册，不要打开它。现在打开设置后返回，只看首页。";
        session::Turn omitted(j);
        assert(omitted.browseOnly && omitted.display.names.size() == 1 &&
               omitted.display.names.count("settings"));
        runtime65::Windows windows;
        runtime65::Windows::Names names = {{"a", "棋局"}, {"b", "词典"}};
        windows.constrainOrder(names, "词典在前，棋局在后");
        assert(windows.answered && !windows.admits("a") && windows.admits("b"));
        windows.entered("b", 5);
        windows.log.back().title = "生词";
        windows.log.back().mode = "英文";
        windows.entered("a", 6);
        windows.log.back().title = "对局";
        windows.log.back().mode = "双人";
        auto frm = obj();
        windows.save(frm.get());
        runtime65::Windows restored;
        restored.restore(frm.get(), names, {"a", "b"});
        assert(restored.order == windows.order && restored.ordered());
        assert(Report::fields(restored, "只按访问顺序列出标题") == "生词、对局");
        assert(Report::fields(restored, "按顺序只回复各自的模式") == "英文、双人");
        assert(Report::fields(restored, "只按顺序列出标题和模式").empty());
        auto obs = parse(R"({"mode":"围棋","selected":["全部"]})");
        assert(nav53::verifiedSide("如果模式为围棋就进入词典", obs.get()) == 0);
        assert(nav53::verifiedSide("如果模式是象棋就进入词典", obs.get()) == 1);
        assert(nav53::verifiedSide("如果模式不是围棋就进入词典", obs.get()) == -1);
    }
    assert(!chdir("/tmp"));
    std::filesystem::remove_all(scratch);
    puts("PASS 66 bounded scope, quoted data, shell isolation, comparisons and answer receipts");
}
