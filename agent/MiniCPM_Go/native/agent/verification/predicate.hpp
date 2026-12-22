#pragma once
#include <climits>
#include <initializer_list>
#include <string>
#include <string_view>

namespace native_agent {
namespace runtime68 {
namespace count_detail {
using View = std::string_view;
inline bool eat(View &s, std::initializer_list<View> words) {
    for (auto w : words)
        if (s.substr(0, w.size()) == w) {
            s.remove_prefix(w.size());
            return true;
        }
    return false;
}
inline bool has(View s, std::initializer_list<View> words) {
    for (auto w : words)
        if (s.find(w) != View::npos)
            return true;
    return false;
}
inline int digit(View &s) {
    int i = 0;
    for (View w : {"零", "一", "二", "三", "四", "五", "六", "七", "八", "九"}) {
        if (eat(s, {w}))
            return i;
        ++i;
    }
    return -1;
}
// Canonical nonnegative decimal or common Chinese quantities through 99.
inline int number(View &s) {
    if (!s.empty() && s.front() >= '0' && s.front() <= '9') {
        int n = 0;
        const bool zero = s.front() == '0';
        const auto start = s.size();
        while (!s.empty() && s.front() >= '0' && s.front() <= '9') {
            int d = s.front() - '0';
            if (n > (INT_MAX - d) / 10)
                return -1;
            n = 10 * n + d;
            s.remove_prefix(1);
        }
        return zero && start - s.size() > 1 ? -1 : n;
    }
    if (eat(s, {"两"}))
        return 2;
    int n = digit(s);
    if (!eat(s, {"十"}))
        return n;
    if (n == 0 || n == 1)
        return -1;
    int ones = digit(s);
    if (ones == 0)
        return -1;
    return (n < 0 ? 1 : n) * 10 + (ones < 0 ? 0 : ones);
}
} // namespace count_detail
} // namespace runtime68
} // namespace native_agent

namespace native_agent {
namespace runtime68 {
// Caller must bind a single complete observed list. Zero selects then, one else.
inline int compareCount(const std::string &goal, int visibleCount) {
    using namespace count_detail;
    if (visibleCount <= 0 || goal.empty() || goal.size() > 32768)
        return -1;
    std::string compact;
    bool gap = false;
    for (char c : goal) {
        if (c == ' ' || c == '\t' || c == '\r') {
            gap = true;
            continue;
        }
        if (gap && c >= '0' && c <= '9' && !compact.empty() && compact.back() >= '0' &&
            compact.back() <= '9')
            return -1;
        gap = false;
        compact += c;
    }
    View s(compact);
    if (has(s, {"排除", "不含", "去掉",   "除去",   "除了",   "除外", "扣除",     "不算",
                "不计", "忽略", "跳过",   "不包括", "不包含", "别算", "只算",     "只计",
                "仅算", "仅计", "不统计", "不要算", "不要计", "并非", "不是如果", "不是若",
                "“",    "”",    "「",     "」",     "『",     "』",   "\"",       "'",
                "\x60", "示例", "举例",   "例如",   "？",     "?"}))
        return -1;
    std::size_t start = View::npos;
    for (View marker : {"如果", "假如", "若"}) {
        auto p = s.find(marker);
        if (p == View::npos)
            continue;
        if (start != View::npos || s.find(marker, p + marker.size()) != View::npos)
            return -1;
        start = p + marker.size();
    }
    if (start == View::npos)
        return -1;
    s.remove_prefix(start);
    eat(s, {"刚才", "当前"});
    eat(s, {"数到的", "看到的", "读到的", "显示的"});
    eat(s, {"列表中的", "列表里的", "菜单中的", "菜单里的", "页面上的", "列表中", "列表里", "菜单中",
            "菜单里"});
    eat(s, {"全部", "所有"});
    eat(s, {"可见的", "可见"});
    if (!eat(s, {"模式选项", "选项", "模式", "条目", "列表项", "菜单项", "项目", "行数", "项数"}))
        return -1;
    eat(s, {"的总数量", "的数量", "的总数", "的个数", "总数量", "总数", "数量", "个数", "数"});
    enum Op { gt, ge, lt, le, eq, ne };
    Op op;
    if (eat(s, {"大于等于", "不少于", "不低于", "不小于", "至少有", "至少", ">=", "≥"}))
        op = ge;
    else if (eat(s, {"小于等于", "不多于", "不高于", "不大于", "不超过", "至多有", "至多", "最多有",
                     "最多", "<=", "≤"}))
        op = le;
    else if (eat(s, {"大于", "高于", "多于", "超过", ">"}))
        op = gt;
    else if (eat(s, {"小于", "低于", "少于", "不足", "不到", "<"}))
        op = lt;
    else if (eat(s, {"不等于", "不是", "!=", "≠"}))
        op = ne;
    else if (eat(s, {"等于", "恰好是", "正好是", "恰好有", "正好有", "恰好", "正好", "为", "是",
                     "==", "="}))
        op = eq;
    else
        return -1;
    const int n = number(s);
    if (n < 0)
        return -1;
    eat(s, {"个选项", "个模式", "个条目", "个", "项", "种", "条", "行"});
    eat(s, {"的话"});
    if (!s.empty() && !eat(s, {"就", "则", "便", "，", ",", "。", "；", ";", "\n"}))
        return -1;
    if (has(s, {"且",       "或者", "或是", "同时满足", "还要满足", "并满足", "还得", "以及", "前提",
                "满足条件", "大于", "小于", "多于",     "少于",     "至少",   "至多", "超过", "等于",
                "高于",     "低于", "不足", "不到",     "<",        ">",      "=",    "≥",    "≤"}))
        return -1;
    if (eat(s, {"或", "和", "并", "但", "同时", "还", "再加上", "其中", "即", "也", "再看是否"}))
        return -1;
    if (!s.empty() && ((s.front() >= '0' && s.front() <= '9') || digit(s) >= 0 || eat(s, {"十", "两"})))
        return -1;
    bool yes = op == gt   ? visibleCount > n
               : op == ge ? visibleCount >= n
               : op == lt ? visibleCount < n
               : op == le ? visibleCount <= n
               : op == eq ? visibleCount == n
                          : visibleCount != n;
    return yes ? 0 : 1;
}
} // namespace runtime68
} // namespace native_agent
