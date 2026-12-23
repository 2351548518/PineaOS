#pragma once
#include "../planning/objective.hpp"
#include "../tools/navigation.hpp"
namespace native_agent {
namespace runtime64 {

// Derived exclusively from the user's request. These checks narrow permissions;
// they do not choose a workflow, a result or a target for the model.
struct Policy {
    bool logs = false, metrics = false, workspace = false, desktop = false;
    bool needMediaFirst = true;
    // Log names contain execution verbs. Never let them establish script
    // intent. A remaining verb (including one in a prohibition) still counts.
    static bool mentionsExecution(string text) {
        for (const string noun : {"运行日志", "执行日志", "运行记录"})
            for (auto at = text.find(noun); at != string::npos; at = text.find(noun))
                text.replace(at, noun.size(), " ");
        return contains(text, {"终端", "执行", "运行", "命令", "脚本", ".py", ".sh"});
    }
    void bind(const string &user, bool describe, bool screen) {
        if (describe)
            return;
        desktop = screen && contains(user, {"读屏", "查看桌面", "读取桌面"});
        const auto first = user.substr(0, min(user.find("如果"), user.find("若")));
        const bool inspect = contains(first, {"查看", "读取", "检查", "查询", "核对", "列出", "获取",
                                              "看看", "显示", "报告", "查一下", "告诉我"});
        logs = inspect && contains(first, {"运行日志", "执行日志", "运行记录", "会话日志"});
        // Installed RAM is a property of the board, distinct from current
        // memory pressure. A live measurement still requires its own receipt.
        const bool capacity =
            contains(first, {"总内存", "物理内存", "内存规格", "内存容量", "内存多大", "内存有多大",
                             "板载内存", "内存配置", "配了多少内存", "多大内存"});
        const bool live = contains(first, {"占用", "剩余", "可用", "空闲", "负载", "压力", "使用率",
                                           "实时", "还剩", "用了多少"});
        metrics = inspect && (contains(first, {"可用存储", "系统状态", "系统时间", "存储空间"}) ||
                              (contains(first, {"内存"}) && (!capacity || live)));
        workspace =
            inspect && contains(first, {"已有文件", "读取已有", "工作区中", "工作区里", "列出工作区"});
        // A request for an *independent* first operation can explicitly put
        // attachment interpretation later. Default to waiting for the data.
        auto next = user.find("再");
        if (next != string::npos && user.find("先") < next) {
            auto before = user.substr(0, next), after = user.substr(next);
            if (!nav53::mediaIntent(before, true) && !nav53::mediaIntent(before, false) &&
                !contains(before, {"根据", "如果", "取决于", "依据", "若", "按照"}) &&
                (nav53::mediaIntent(after, true) || nav53::mediaIntent(after, false)))
                needMediaFirst = false;
        }
    }
    bool waitMedia(bool imageBound, bool audioBound, bool imageOK, bool audioOK) const {
        return needMediaFirst && ((imageBound && !imageOK) || (audioBound && !audioOK));
    }
    string missing(const set<string> &used) const {
        if (logs && !used.count("go_log"))
            return "缺少运行记录的读取回执";
        if (metrics && !used.count("go_info"))
            return "缺少系统状态的读取回执";
        if (workspace && !used.count("go_files"))
            return "缺少已有文件的读取回执";
        return {};
    }
    bool requiresRead() const {
        return logs || metrics || workspace;
    }
};

// Only rejected model generations may be retried. No retry of actions or
// ambiguous deliveries. Bound the delay by the current turn and live lease.
inline long backoff(int retry, long retryAfter, int ms, int elapsed, bool leased) {
    if (retry >= 2)
        return 0;
    long delay = max<long>(retry ? 5 : 2, retryAfter);
    if (delay > (leased ? 6 : 12) || elapsed + delay * 1000 > min(leased ? 12400 : 19500, ms - 2000))
        return 0;
    return delay;
}
} // namespace runtime64
} // namespace native_agent
