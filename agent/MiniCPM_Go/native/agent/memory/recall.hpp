#pragma once
#include "records.hpp"
#include "../context/terms.hpp"
#include <tuple>

namespace goctx51::detail {
inline bool preference(const string &value) {
    // Explicitly shared, durable forms of address and output preferences
    // remain useful even when the next question does not repeat their words.
    for (const char *indicator : {"叫我", "称呼我", "称我", "我的名字", "回答", "答复", "回复", "简洁",
                                  "简短", "中文", "英文", "表格", "分点", "格式", "输出风格", "分条"})
        if (value.find(indicator) != string::npos)
            return true;
    return false;
}
inline ctx::Json recall(const Terms &query, const std::map<int, string> &rows) {
    struct Item {
        int score, id;
        const string *value;
    };
    std::vector<Item> candidates;
    for (const auto &row : rows) {
        const int score = relevance(query, row.second);
        if (score || preference(row.second))
            candidates.push_back({score, row.first, &row.second});
    }
    std::sort(candidates.begin(), candidates.end(), [](const Item &a, const Item &b) {
        return std::tie(a.score, a.id) > std::tie(b.score, b.id);
    });
    auto result = ctx::array();
    size_t remaining = 480;
    int count = 0, defaults = 0;
    std::set<string> selected;
    for (const auto &item : candidates) {
        size_t length = ctx::count(*item.value);
        if (length > remaining || (!item.score && defaults == 2) ||
            !selected.emplace(*item.value).second)
            continue;
        auto entry = ctx::object();
        ctx::add(entry, "id", item.id);
        ctx::add(entry, "text", *item.value);
        ctx::push(result, std::move(entry));
        if (!item.score)
            ++defaults;
        remaining -= length;
        if (++count == 4 || !remaining)
            break;
    }
    return result;
}

} // namespace goctx51::detail
