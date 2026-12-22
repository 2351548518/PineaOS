#pragma once
#include "predicate.hpp"
#include <set>
#include <vector>

namespace native_agent {
namespace runtime70 {
namespace list_detail {
using namespace runtime68::count_detail;
inline View trim(View s) {
    auto i = s.find_first_not_of(" \t\r");
    if (i == View::npos)
        return {};
    return s.substr(i, 1 + s.find_last_not_of(" \t\r") - i);
}
inline View clause(View s) {
    auto end = View::npos;
    for (View w : {"就", "则", "便", "，", ",", "。", "；", ";", "\n", "否则"}) {
        auto i = s.find(w);
        while (w == "就" && i != View::npos && s.substr(i, 6) == "就是")
            i = s.find(w, i + w.size());
        if (i < end)
            end = i;
    }
    return trim(s.substr(0, end));
}
inline bool unsafe(View s) {
    return has(s, {"“",        "”",        "「",     "」",     "『",   "』",   "《",         "》",
                   "‘",        "’",        "\"",     "'",      "\x60", "举例", "例如",       "示例",
                   "假设",     "不是如果", "并非",   "不是若", "除非", "除外", "排除",       "不计",
                   "去掉",     "扣除",     "不算",   "不包括", "忽略", "跳过", "不包含已选", "不含已选",
                   "只看可选", "只算",     "可点击", "只计",   "且",   "或者", "或是",       "并满足",
                   "同时满足", "还要满足", "以及",   "前提",   "&&",   "||"});
}
inline bool clean(View s) {
    return !s.empty() && s.size() <= 128 &&
           !has(s, {"或",   "并",     "而",   "还有", "同时", "也要",   "和第", "和最", "、",   "等于",
                    "不是", "不为",   "不叫", "的话", "之一", "开头",   "结尾", "包含", "带有", "相同",
                    "一样", "不一样", "相反", "其他", "其它", "还是",   "大于", "小于", "超过", "至少",
                    "以上", "以下",   "多于", "少于", "至多", "不超过", "那么", "?",    "？",   "!",
                    "！",   "=",      "≠",    "<",    ">",    "\n"});
}
inline bool group(View &s) {
    bool matched = eat(s, {"模式选择列表", "模式选项列表", "模式列表", "选项列表", "选择列表",
                           "模式菜单", "下拉菜单", "选项菜单", "列表", "菜单"});
    if (matched)
        eat(s, {"中的", "里的", "上的", "内的", "里面的", "中", "里", "内", "上", "的"});
    s = trim(s);
    return matched;
}
inline bool ordinal(View &s, int &index, bool &reverse) {
    reverse = eat(s, {"倒数", "倒着数"});
    if (!reverse && eat(s, {"最后"})) {
        reverse = true;
        eat(s, {"一", "1"});
        index = 1;
    } else if (!reverse && eat(s, {"首项", "首行", "首个选项", "首个模式"})) {
        index = 1;
        return true;
    } else {
        if (!eat(s, {"第"}))
            return false;
        s = trim(s);
        index = number(s);
        if (index <= 0)
            return false;
    }
    s = trim(s);
    return eat(s, {"个模式选项", "个选项", "个条目", "个项目", "个模式", "项模式", "项", "行", "条",
                   "种模式", "个"});
}
} // namespace list_detail

// A positive result requests proof only. Never use this shape detector to
// grant a click or name a destination. Count predicates have a separate gate.
inline bool asksListBranch(const std::string &instruction) {
    using namespace list_detail;
    View s(instruction);
    for (View marker : {"如果", "若", "假如"}) {
        for (auto at = s.find(marker); at != View::npos; at = s.find(marker, at + marker.size())) {
            auto part = clause(s.substr(at + marker.size()));
            bool list = has(part, {"列表", "菜单", "可选项", "选项中", "选项里", "选项内"});
            if (has(part, {"第", "首项", "首行", "首个", "末项", "末行", "倒数", "最后"}) &&
                (list || has(part, {"项", "行", "条", "模式", "个是", "个为", "个不", "个叫", "个等"})))
                return true;
            if (list && has(part, {"有", "含", "出现", "存在", "找得到", "找到"}) &&
                !has(part, {"数量", "总数", "至少", "至多", "超过", "最多", "正好有", "恰好有"}))
                return true;
        }
    }
    return false;
}

// Caller binds exactly one complete predecessor menu in visual order,
// including the selected row. A malformed condition is never a false result.
inline int listBranch(const std::string &instruction, const std::vector<std::string> &ordered) {
    using namespace list_detail;
    View all(instruction);
    if (all.empty() || all.size() > 32768 || ordered.empty() || ordered.size() > 256 ||
        all.find('\0') != View::npos || unsafe(all))
        return -1;
    std::set<View> unique;
    for (auto &row : ordered)
        if (trim(row).empty() || row.size() > 128 || row.find('\0') != std::string::npos ||
            row.find_first_of("\t\r\n") != std::string::npos || !unique.insert(row).second)
            return -1;
    size_t start = View::npos;
    for (View marker : {"若", "如果", "假如"}) {
        auto at = all.find(marker);
        if (at == View::npos)
            continue;
        if (start != View::npos || all.find(marker, at + marker.size()) != View::npos)
            return -1;
        start = at + marker.size();
    }
    if (start == View::npos)
        return -1;
    auto rest = trim(all.substr(start));
    auto s = clause(rest);
    auto tail = rest.substr(s.size());
    eat(tail, {"，", ",", "；", ";", "。", "\n"});
    tail = trim(tail);
    if (eat(tail, {"或", "和", "并", "但", "还", "同时", "再看是否", "且", "另需", "又", "其中", "也",
                   "排除", "否则", "则否则", "其他条件", "另外", "还需"}))
        return -1;
    auto following = tail;
    int nextIndex = 0;
    bool inverse = false;
    group(following);
    if (ordinal(following, nextIndex, inverse))
        return -1;
    eat(s, {"刚才", "当前", "这个", "该"});
    eat(s, {"看到的", "读到的", "显示的", "打开的"});
    bool menu = group(s), reverse = false, negative = false;
    int index = 0;
    auto operand = s;
    if (ordinal(operand, index, reverse)) {
        s = operand;
        if (static_cast<size_t>(index) > ordered.size())
            return -1;
        s = trim(s);
        eat(s, {"的名称", "的名字", "的文字", "的标签", "名称", "名字", "文字", "标签"});
        s = trim(s);
        negative = eat(s, {"不等于", "不是", "不叫", "不为", "!=", "≠"});
        if (!negative &&
            !eat(s, {"等于", "正好是", "恰好是", "就是", "名为", "叫做", "叫", "为", "是", "==", "="}))
            return -1;
    } else {
        if (!menu || index != 0 || reverse)
            return -1;
        negative = eat(s, {"没有", "不包含", "不含", "不存在"});
        if (!negative && !eat(s, {"包含", "含有", "出现了", "出现", "存在", "有"}))
            return -1;
    }
    s = trim(s);
    if (s.size() >= 6 && s.substr(s.size() - 6) == "的话")
        s = trim(s.substr(0, s.size() - 6));
    if (!clean(s))
        return -1;
    // A name absent from the menu can be an incomplete or unparsed clause.
    // Never infer a destination from a partial match or a missing label.
    if (!unique.count(s))
        return -1;
    bool equal = !index || ordered[reverse ? ordered.size() - index : index - 1] == s;
    return equal != negative ? 0 : 1;
}
} // namespace runtime70
} // namespace native_agent
