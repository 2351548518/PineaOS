#pragma once
#include "snapshot.hpp"

namespace goctx51 {
using std::string;
namespace ctx = goctx::detail;
namespace detail {
// Word matches for Latin identifiers and Unicode scalar bigrams for Chinese.
// Bound the query independently of a long embedded script.  No embeddings,
// network request or persistent index. Ignore generic conversational terms.
using Terms = std::set<string>;
inline Terms terms(const string &text) {
    Terms result;
    string word, previous;
    auto finish = [&]() {
        if (word.size() >= 2 && word.size() <= 40)
            result.insert(word);
        word.clear();
    };
    for (size_t i = 0; i < text.size() && result.size() < 128;) {
        const auto c = static_cast<unsigned char>(text[i]);
        if (c < 128) {
            previous.clear();
            if (c >= 'A' && c <= 'Z')
                word += char(c + 32);
            else if ((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9'))
                word += char(c);
            else
                finish();
            ++i;
        } else {
            finish();
            auto next = ctx::boundary(text, 1, i);
            const string token = text.substr(i, next - i);
            // CJK/general punctuation, and the fullwidth punctuation block.
            if ((token < "\u2000" || token > "\u206f") && (token < "\u3000" || token > "\u303f") &&
                (token < "\uff01" || token > "\uff65")) {
                if (!previous.empty())
                    result.insert(previous + token);
                previous = token;
            } else
                previous.clear();
            i = next;
        }
    }
    finish();
    for (const char *stop : {"一下", "帮我", "我的", "请用", "这个", "怎么", "可以", "需要", "时候",
                             "一个", "不要", "如果", "什么", "还是", "使用", "现在", "如何"})
        result.erase(stop);
    return result;
}
inline int relevance(const Terms &query, const string &item) {
    int n = 0;
    for (const auto &term : terms(item))
        if (query.count(term))
            ++n;
    return n;
}
} // namespace detail
} // namespace goctx51
