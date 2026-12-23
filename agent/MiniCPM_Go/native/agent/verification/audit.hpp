#pragma once
#include "../planning/constraints.hpp"

namespace native_agent {
namespace runtime68 {

// Rebuild a checklist from host receipts on every turn and after restore.
// Do not trust a persisted "done" bit: editing a source invalidates the run,
// replacing a file invalidates its readback, and a branch can exclude a visit.
struct Audit {
    struct Row {
        string requirement, proof;
    };
    vector<Row> rows;
    void add(const string &key, bool confirmed, const string &fact) {
        rows.push_back({key, confirmed ? fact : string()});
    }
    // Counts describe the current checks, not a predicted step total. On a
    // rewrite a prior check may become invalid, or a branch may add new ones.
    string progress(const string &phase) const {
        if (rows.size() < 2)
            return phase;
        const auto confirmed =
            count_if(rows.begin(), rows.end(), [](auto &row) { return !row.proof.empty(); });
        return "核实 " + to_string(confirmed) + "/" + to_string(rows.size()) + " · " + phase;
    }
    string text() const {
        string out;
        for (auto &r : rows) {
            if (!out.empty())
                out += "，";
            out += r.requirement + (r.proof.empty() ? "待核实" : "已核实(" + r.proof + ")");
        }
        return out;
    }
    // Never cut a requirement in half. If the full checklist is too long,
    // keep outstanding items first and retain their original relative order.
    string forModel(size_t limit = 1350) const {
        auto full = text();
        if (full.size() <= limit)
            return full;
        const string suffix = "（部分项目已省略，以核验结果为准）";
        if (limit < suffix.size())
            return {};
        string result;
        for (bool pending : {true, false})
            for (const auto &r : rows) {
                if (r.proof.empty() != pending)
                    continue;
                auto item =
                    (result.empty() ? "" : "，") + r.requirement + (pending ? "待核实" : "已核实");
                if (result.size() + item.size() + suffix.size() <= limit)
                    result += item;
            }
        return result + suffix;
    }
    template <class T> static Audit collect(const T &t) {
        Audit a;
        auto used = [&](const string &k) { return t.used.count(k) > 0; };
        auto &d = t.display;
        if (t.reproduce) {
            a.add("复现", used("reproduced65"), "stderr");
            a.add("修正", used("revised65"), "同一源文件");
        }
        if (t.requestedRun || t.goalState.has("program")) {
            if (!t.script.empty()) {
                auto source =
                    cJSON_GetObjectItemCaseSensitive(t.terminal.files.get(), t.script.c_str());
                a.add("指定源文件",
                      cJSON_IsString(source) && source->valuestring && *source->valuestring,
                      "当前版本");
            }
            a.add("运行", t.runOK && !t.terminal.pending, "执行回执");
        } else if (t.goalState.has("shell"))
            a.add("命令", t.goalState.executed && !t.terminal.pending, "退出状态");
        if (t.write) {
            auto outputs = runtime64::delivery::select(t);
            auto files = outputs.active;
            files.insert(outputs.scratch.begin(), outputs.scratch.end());
            for (const auto &name : files) {
                auto f = cJSON_GetObjectItemCaseSensitive(t.terminal.files.get(), name.c_str());
                a.add("暂存 " + name,
                      cJSON_IsString(f) &&
                          (!decimalFile(t.authority, name) || decimalValue(f->valuestring)),
                      "内容存在");
            }
        }
        for (auto &name : t.fileReads)
            a.add("回读 " + name, used("readback65:" + name), "与当前文件一致");
        if (t.policy.logs)
            a.add("日志", used("go_log"), "本机读取");
        if (t.policy.metrics)
            a.add("系统状态", used("go_info"), "本机读取");
        if (t.policy.workspace)
            a.add("工作区", used("go_files"), "本机访问");
        if (!t.image.empty())
            a.add("图像", !t.evidence.visual.empty(), "视觉回执");
        if (!t.audio.empty())
            a.add("音频", !t.evidence.duplex.empty(), "语音回执");
        if (d.intent.pet && d.permits("go_pet", t.used))
            a.add("宠物互动", used("go_pet"), "桌面反馈");
        if (d.wantPhoto(t.used)) {
            a.add("拍摄", d.photo.saved, "已保存");
            a.add("相册收录", d.photo.indexed, "同一照片");
            if (d.intent.view)
                a.add("查看", d.photo.shown, "单图显示");
        }
        if (d.intent.readLevel || d.intent.writeLevel)
            a.add("亮度", d.level >= 0 && d.intent.levelProblem(d.level, d.levelChanged).empty(),
                  "设备回读");
        // The active branch is chosen by the verifier. Do not demand both
        // destinations or guess which one before the predicate is known.
        if (!d.intent.conditional || d.branch(t.used) >= 0 || d.observedSide >= 0) {
            for (auto &kv : d.names) {
                if (!d.permits(kv.first, t.used))
                    continue;
                bool seen = d.visited.count(kv.first) > 0;
                a.add("访问" + kv.second, seen, "窗口");
                auto plan = d.windows.plans.find(kv.first);
                auto visit = find_if(d.windows.log.rbegin(), d.windows.log.rend(),
                                     [&](const auto &v) { return v.app == kv.first; });
                if (plan != d.windows.plans.end() && visit != d.windows.log.rend()) {
                    auto &rule = plan->second;
                    auto &events = visit->trail.events;
                    if (rule.list) {
                        auto menu = find_if(events.begin(), events.end(), [&](const auto &e) {
                            return e.op == "tap" && e.menu && e.title != events.front().title;
                        });
                        a.add(kv.second + "列表", menu != events.end(), "选中项可见");
                        if (rule.parent)
                            a.add(kv.second + "退回",
                                  menu != events.end() && events.back().rev > menu->rev &&
                                      events.back().title == events.front().title,
                                  "已回原页");
                    }
                }
                if (d.windows.changes.count(kv.first))
                    a.add(kv.second + "操作",
                          seen && d.windows.gap(kv.first, d.names).empty() &&
                              !(d.app == kv.first &&
                                (d.awaitingReceipt || d.refreshRequired || d.userTookOver)),
                          "状态变化");
                if (d.windows.images.count(kv.first))
                    a.add(kv.second + "画面", d.windows.has(kv.first, true), "视觉回执");
            }
        }
        return a;
    }
};
} // namespace runtime68
} // namespace native_agent
