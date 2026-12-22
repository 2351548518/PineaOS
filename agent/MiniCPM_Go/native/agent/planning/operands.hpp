#pragma once
#include "../context/environment.hpp"
#include <algorithm>
#include <initializer_list>
#include <string>
#include <string_view>
#include <vector>

namespace native_agent {
namespace runtime70 {
// Project only the string used by the local app-name matcher. Never rewrite
// the model's request or concatenate words across an omitted operand.
inline std::string appOperands(const std::string &text) {
    using View = std::string_view;
    const View input = text;
    auto out = text;
    auto mask = [&](size_t first, size_t last) {
        std::fill(out.begin() + first, out.begin() + last, ' ');
    };
    auto match = [&](size_t at, std::initializer_list<View> choices) -> size_t {
        for (auto word : choices)
            if (input.substr(at, word.size()) == word)
                return word.size();
        return 0;
    };
    // File/URL operands are data even when the basename or a directory
    // is the exact ID, display name or alias of a registered application.
    // Keep adjacent independent commands, including a path followed by
    // an unspaced Chinese conjunction and another launch.
    const bool paths = input.find_first_of("./\\") != View::npos;
    const bool descriptions = input.find("的") != View::npos;
    if (!paths && !descriptions)
        return out;
    auto launch = [&](size_t at) {
        return match(at, {"打开", "启动", "进入", "点开", "前往", "访问", "切换到", "切到"});
    };
    size_t word = 0, phrase = 0;
    bool file = false;
    auto finish = [&](size_t at) {
        if (file)
            mask(word, at);
        file = false;
    };
    for (size_t p = 0; p < input.size();) {
        const unsigned char c = input[p];
        if (c >= 0x80 && c < 0xc0) {
            ++p;
            continue;
        }
        size_t sep = 0;
        if (c < 0x80) {
            if (View(",;!\n()[]{}\"'\x60").find(c) != View::npos || (!file && (c == ':' || c == '?')))
                sep = 1;
            else if (c == ' ' || c == '\t' || c == '\r') {
                finish(p);
                word = ++p;
                continue;
            }
        } else {
            sep = match(p, {"，", "。", "；", "！", "？", "、", "：", "（", "）", "然后", "接着",
                            "随后", "并且"});
            if (!sep && !file)
                sep = launch(p);
            if (!sep && file) {
                const auto link = match(p, {"并", "再", "后"});
                if (link && launch(p + link))
                    sep = link;
            }
        }
        if (sep) {
            finish(p);
            p += sep;
            word = phrase = p;
            continue;
        }
        // A full stop terminating a sentence is not a filename extension.
        const bool decimal = c == '.' && p > 0 && p + 1 < input.size() && input[p - 1] >= '0' &&
                             input[p - 1] <= '9' && input[p + 1] >= '0' && input[p + 1] <= '9';
        if (c == '/' || c == '\\' ||
            (c == '.' && !decimal && p + 1 < input.size() &&
             View(" \t\r\n,;!?").find(input[p + 1]) == View::npos))
            file = true;
        // In a relative clause the named item describes the desired
        // capability, not the destination. Leave resolution to the scoped
        // chooser. Explicit owners such as 相机里的设置 stay intact.
        if (descriptions && c >= 0x80 && match(p, {"的"})) {
            auto noun = p + View("的").size();
            while (noun < input.size() && (input[noun] == ' ' || input[noun] == '\t'))
                ++noun;
            const auto head = match(noun, {"应用", "软件", "工具", "程序", "APP", "App", "app"});
            if (head &&
                !match(noun + head, {"管理", "列表", "权限", "信息", "详情", "图标", "栏", "菜单"})) {
                mask(phrase, p);
                phrase = noun + head;
            }
        }
        ++p;
    }
    finish(input.size());
    // A multi-word filename may have a shorter app alias on either
    // side of its space. Never leave half an official name exposed.
    if (paths) {
        static const auto spaced = [] {
            std::vector<std::string> words;
            for (auto &p : board_env::targets)
                for (auto title : {std::string(p.second), board_env::packageName(p.first),
                                   board_env::windowTitle(p.first)})
                    if (title.find(' ') != std::string::npos &&
                        std::find(words.begin(), words.end(), title) == words.end())
                        words.push_back(title);
            return words;
        }();
        for (const auto &title : spaced)
            for (auto at = text.find(title); at != std::string::npos;
                 at = text.find(title, at + title.size()))
                if (out.compare(at, title.size(), title) != 0)
                    mask(at, at + title.size());
    }
    return out;
}
} // namespace runtime70
} // namespace native_agent
