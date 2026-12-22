#pragma once
#include "run.hpp"
#include "../tools/foreground.hpp"
#include "../models/media/stages.hpp"
#include "../models/media/coordinate.hpp"
namespace native_agent {
struct Step {
    string op, name, value;
};
inline vector<Step> compile_plan(const string &input) {
    check(!input.empty() && input.size() <= 12000, "任务为空或过长");
    vector<Step> plan;
    unsigned cloud = 0, screens = 0;
    for (size_t pos = 0; pos <= input.size();) {
        size_t next = string::npos, width = 0;
        for (const string &sep : vector<string>{"然后", " -> ", "；", ";", "\n"}) {
            size_t p = input.find(sep, pos);
            if (p < next) {
                next = p;
                width = sep.size();
            }
        }
        string line = trim(input.substr(pos, next - pos));
        auto is = [&](const string &prefix) { return line.rfind(prefix, 0) == 0; };
        auto rest = [&](const string &prefix) { return trim(line.substr(prefix.size())); };
        Step s;
        if (is("创建 ") || is("新建 ") || is("追加 ") || is("保存 ")) {
            s.op = is("追加 ") ? "append" : "create";
            string values = rest("创建 ");
            size_t i = values.find(' ');
            s.name = values.substr(0, i);
            if (i != string::npos)
                s.value = trim(values.substr(i + 1));
            if (s.value.rfind("内容为", 0) == 0)
                s.value = trim(s.value.substr(string("内容为").size()));
            if (is("保存 ") && i == string::npos)
                s.value = "$result";
            check(!s.value.empty(), "新建或追加需要正文");
            // Only decode literal backslash-n within data, after parsing the action list.
            for (size_t p = 0; (p = s.value.find("\\n", p)) != string::npos; p++)
                s.value.replace(p, 2, "\n");
        } else if (is("读取 ") || is("运行 ")) {
            s.op = is("运行 ") ? "run" : "read";
            s.name = rest("读取 ");
        } else if (is("执行 ") || is("终端 ")) {
            s.op = "exec";
            s.value = rest("执行 ");
        } else if (is("计算 ") || is("代码 ")) {
            s.op = "code";
            s.value = rest("计算 ");
            if (is("计算 "))
                s.value = "print(" + s.value + ")";
        } else if (is("Lua ") || is("lua ")) {
            s.op = "lua";
            s.value = rest("Lua ");
        } else if (is("屏幕 ")) {
            s.op = "screen";
            s.value = rest("屏幕 ");
            foreground::actions(s.value);
            ++screens;
        } else if (is("若 ")) {
            s.op = "branch";
            s.value = rest("若 ");
            foreground::branch(s.value);
            ++screens;
        } else if (is("视觉 ") || is("双工 ") || is("编程 ") || is("协作 ")) {
            s.op = is("视觉 ")   ? "vision"
                   : is("双工 ") ? "duplex"
                   : is("协作 ") ? "coordinate"
                                 : "generate";
            auto values = rest("视觉 ");
            auto at = values.find(' ');
            check(at != string::npos, "缺少附件名或模型要求");
            s.name = values.substr(0, at);
            s.value = trim(values.substr(at + 1));
            if (s.op == "vision")
                check(media::asset(s.name, ".jpg"), "请指定 JPEG 附件");
            if (s.op == "generate")
                check(sandbox::detail::validName(s.name) && media::asset(s.name, ".py"),
                      "请指定新的算术脚本名");
            if (s.op == "duplex" || s.op == "coordinate") {
                at = s.value.find(' ');
                auto image = s.value.substr(0, at);
                check(at != string::npos && media::asset(s.name, ".pcm") &&
                          (image == "-" || media::asset(image, ".jpg")),
                      "用法为 双工 音频.pcm 图片.jpg 要求");
                check(s.op != "coordinate" || image != "-", "多模型协作需要图像");
                s.name += " " + image;
                s.value = trim(s.value.substr(at + 1));
            }
            check(!s.value.empty(), "缺少模型要求");
            ++cloud;
        } else if (is("推理 ")) {
            s.op = "reason";
            s.value = rest("推理 ");
            ++cloud;
        } else if (line == "核验数字")
            s.op = "agree";
        else if (is("询问 ")) {
            s.op = "ask";
            s.value = rest("询问 ");
        } else if (is("等待 ")) {
            s.op = "wait";
            s.value = rest("等待 ");
            check(!s.value.empty() && s.value.size() < 6 &&
                      s.value.find_first_not_of("0123456789") == string::npos && stol(s.value) > 0 &&
                      stol(s.value) <= 86400,
                  "等待时间应为 1 至 86400 秒");
        } else if (is("核对 ")) {
            s.op = "check";
            s.value = rest("核对 ");
        } else if (line == "系统状态" || line == "查看系统状态" || line == "板子状态")
            s.op = "info";
        else if (line == "日志" || line == "查看执行日志" || line == "运行日志")
            s.op = "logs";
        else if (line == "本次日志" || line == "本次执行日志")
            s.op = "joblog";
        else if (line == "列出文件")
            s.op = "list";
        else
            throw invalid_argument("无法识别第 " + to_string(plan.size() + 1) + " 步，未执行计划");
        if (s.op == "create" || s.op == "append" || s.op == "run" || s.op == "read")
            check(sandbox::detail::validName(s.name), "文件名无效或不在工作区");
        if (s.op == "ask" || s.op == "check" || s.op == "exec" || s.op == "code" || s.op == "lua")
            check(!s.value.empty(), "缺少步骤参数");
        plan.push_back(std::move(s));
        check(plan.size() <= 64, "最多 64 步");
        if (next == string::npos)
            break;
        pos = next + width;
    }
    check(cloud <= 6 && screens <= 4, "单任务最多 6 个模型步骤、4 段前台操作");
    return plan;
}
inline string exec_step(Job &j, const Step &s, const string &prev, const string &answer) {
    if (s.op == "joblog") {
        auto rows = j.db.query(
            "SELECT seq,ord,tool,state,elapsed FROM agent_steps WHERE job=? AND sid=? AND state!='running' ORDER BY seq,ord LIMIT 128",
            {j.id, j.sid});
        string text;
        for (const auto &r : rows)
            text += "#" + j.id + " · " + r.at("seq") + "." + r.at("ord") + " " + r.at("tool") + " " +
                    r.at("state") + " " + r.at("elapsed") + " ms\n";
        return text.empty() ? "暂无已完成步骤" : text;
    }
    if (s.op == "logs")
        return get(agent_queue::report(j.db, j.sid, "0"), "text");
    if (s.op == "info")
        return pack(metrics());
    if (s.op == "lua")
        return sandbox::detail::lua(s.value, prev);
    if (s.op == "check") {
        check(trim(prev) == s.value, "核对不符，后续步骤未执行");
        return prev;
    }
    auto args = obj();
    string tool;
    if (s.op == "exec") {
        tool = "exec";
        add(args, "command", s.value);
    } else if (s.op == "code" || s.op == "run") {
        tool = "code";
        if (s.op == "run")
            add(args, "name", s.name);
        else
            add(args, "code", s.value);
    } else {
        tool = "files";
        add(args, "op", s.op);
        if (!s.name.empty())
            add(args, "name", s.name);
        if (s.op == "append" || s.op == "create") {
            const auto &value = s.value == "$result" ? prev : s.value == "$answer" ? answer : s.value;
            check(!value.empty(), "没有可用的上一步结果或用户回答");
            add(args, "text", value);
        }
    }
    return fieldText(own(sandbox::run(j.fd, tool, args.get())));
}
inline void local(Job &j) {
    auto plan = compile_plan(j.input);
    media::Evidence evidence;
    string prev, trace, answer;
    if (!j.context.empty()) {
        auto saved = parse(j.context);
        evidence.restore(saved);
        prev = get(saved, "prev");
        trace = get(saved, "trace");
        answer = get(saved, "answer");
    }
    if (!j.answer.empty()) {
        answer = j.answer;
        prev = j.answer;
    }
    check(j.cursor >= 0 && size_t(j.cursor) <= plan.size(), "断点异常");
    auto begin = Clock::now();
    for (int i = j.cursor; i < int(plan.size()); ++i) {
        auto &s = plan.at(i);
        auto start = Clock::now();
        check(elapsed(begin) < 70000, "本轮时间不足");
        j.journal(i + 1, 1, s.op, "running", 0);
        try {
            if (s.op == "branch") {
                auto b = foreground::branch(s.value);
                bool yes = foreground::compare(b.condition, prev);
                auto test = trim(prev) + " " + b.condition + (yes ? " 成立" : " 不成立");
                prev = test + " → " + foreground::run(j, i + 1, yes ? b.yes : b.no);
            } else if (s.op == "screen")
                prev = foreground::run(j, i + 1, s.value);
            else if (s.op == "coordinate")
                prev = media::coordinate(j, i + 1, s.name, s.value, evidence,
                                         i + 1 < int(plan.size()) && plan[i + 1].op == "agree");
            else if (s.op == "vision" || s.op == "duplex" || s.op == "reason" || s.op == "agree" ||
                     s.op == "generate") {
                try {
                    prev = evidence.step(j, s.op, s.name, s.value, i + 1);
                } catch (const exception &e) {
                    throw invalid_argument(string("模型步骤失败，") + clip(e.what(), 120));
                }
            } else if (s.op != "ask" && s.op != "wait")
                prev = exec_step(j, s, prev, answer);
            trace += to_string(i + 1) + ". " + s.op + " " + (s.name.empty() ? "" : s.name + " ") +
                     (s.op == "wait"  ? "延时 " + s.value + " 秒"
                      : s.op == "ask" ? "已询问"
                                      : clip(trim(prev), 500)) +
                     "\n";
            if (trace.size() > 6400)
                trace = trace.substr(trace.find('\n') + 1);
            auto checkpoint = obj();
            add(checkpoint, "prev", prev);
            add(checkpoint, "trace", trace);
            add(checkpoint, "answer", answer);
            evidence.save(checkpoint);
            Tx tx(j.db);
            j.journal(i + 1, 1, s.op, "done", elapsed(start));
            if (s.op == "ask" || s.op == "wait") {
                j.suspend(s.op == "ask" ? s.value : "", pack(checkpoint), i + 1,
                          s.op == "ask" ? -1 : stol(s.value));
                tx.commit();
                return;
            }
            if (i + 1 < int(plan.size()) &&
                (elapsed(begin) > 18000 || plan[i + 1].op == "coordinate")) {
                // Release the worker before the next potentially long request.
                j.suspend("", pack(checkpoint), i + 1, 0);
                tx.commit();
                return;
            }
            j.db.query(
                "UPDATE agent_resume SET cursor=?,question='',answer='',context=? WHERE job=? AND sid=?",
                {to_string(i + 1), pack(checkpoint), j.id, j.sid});
            j.db.query(
                "UPDATE jobs SET output=? WHERE id=? AND state='running'",
                {"已完成 " + to_string(i + 1) + "/" + to_string(plan.size()) + " 步\n" + trace, j.id});
            tx.commit();
        } catch (const exception &e) {
            if (!j.active())
                return;
            j.journal(i + 1, 1, s.op, "failed", elapsed(start));
            j.complete("failed", "第 " + to_string(i + 1) + " 步未完成，后续已停止。" +
                                     string(e.what()) + "\n" + trace);
            return;
        }
    }
    j.complete("done", "完成 " + to_string(plan.size()) + " 步\n" + trace +
                           (prev.size() > 500 ? "\n最终输出\n" + clip(prev, 4600) : ""));
}
} // namespace native_agent
