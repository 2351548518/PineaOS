#pragma once
#include "packages.hpp"
#include "../context/terms.hpp"
#include <tuple>

namespace goctx51::detail {
inline ctx::Json catalog(const Terms &query, const string &sid, bool &authorized) {
    // Reuse the same visibility, Unicode and snapshot validation as go_skill.
    // Never include any body text until go_skill explicitly loads it.
    auto list = ctx::object();
    ctx::add(list, "op", string("list"));
    auto response = ctx::parsed(ctx::skills(sid, list.get(), "list"));
    const auto *rows = ctx::at(response.get(), "skills");
    ctx::check(cJSON_IsArray(rows));
    authorized = rows->child != nullptr;
    const bool discover = query.count("技能") || query.count("skill") || query.count("skills");
    struct Entry {
        int score;
        string name, description;
    };
    std::vector<Entry> candidates;
    for (auto *item = rows->child; item; item = item->next) {
        auto name = ctx::value(ctx::at(item, "name"));
        auto desc = ctx::value(ctx::at(item, "description"));
        int score = relevance(query, name) * 3 + relevance(query, desc);
        if (!score && !discover)
            continue;
        candidates.push_back({score, std::move(name), std::move(desc)});
    }
    std::stable_sort(candidates.begin(), candidates.end(),
                     [](const Entry &a, const Entry &b) { return a.score > b.score; });
    auto result = ctx::array();
    int n = 0;
    for (const auto &item : candidates) {
        auto entry = ctx::object();
        ctx::add(entry, "name", item.name);
        // Only explicit discovery includes unrelated authorized skills.
        if (n < 6)
            ctx::add(entry, "description", ctx::first(item.description, item.score ? 64 : 32));
        ctx::push(result, std::move(entry));
        ++n;
    }
    return result;
}
} // namespace goctx51::detail
