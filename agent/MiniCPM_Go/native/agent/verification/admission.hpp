#pragma once
#include <string>
#include <initializer_list>
#include <algorithm>

// Write authority is derived from the user's original request only. A name
// mentioned in a read step or in an observation is not a write target.
namespace admission {
using std::string;
inline bool any(const string &text, std::initializer_list<string> words) {
    for (auto &w : words)
        if (text.find(w) != string::npos)
            return true;
    return false;
}
inline bool instruction(string text, const string &op, const string &target) {
    if (target.empty() || (op != "create" && op != "append"))
        return false;
    for (const string sep : {"。", "，", "、", "；", ",", ";", "\r", "！", "!"}) {
        size_t at = 0;
        while ((at = text.find(sep, at)) != string::npos)
            text.replace(at, sep.size(), "\n");
    }
    // Ignore only standalone anti-fabrication constraints. A clause mentioning
    // a file, deletion or an action cannot be stripped by this rule.
    string request;
    for (size_t at = 0; at < text.size();) {
        auto end = text.find('\n', at);
        string line = text.substr(at, end - at);
        line.erase(0, line.find_first_not_of(" \t"));
        line.erase(line.find_last_not_of(" \t") + 1);
        if (line.rfind("也", 0) == 0)
            line.erase(0, string("也").size());
        auto rest = line;
        for (const string prefix : {"不要", "不许", "禁止", "别"}) {
            if (rest.rfind(prefix, 0) == 0) {
                rest.erase(0, prefix.size());
                break;
            }
        }
        if (rest == line ||
            !(rest == "猜测" || rest == "猜测输入" || rest == "猜测结果" || rest == "编造结果" ||
              rest == "跳过核对" || rest == "跳过验证" || rest == "跳过读回" || rest == "跳过检查"))
            request += line + "\n";
        if (end == string::npos)
            break;
        at = end + 1;
    }
    string normalized = request;
    for (char &c : normalized)
        if (c >= 'A' && c <= 'Z')
            c = char(c - 'A' + 'a');
    if (any(normalized, {"不要",   "别",     "不许",   "禁止",     "不准",       "不得", "不能",
                         "勿",     "无需",   "取消",   "暂缓",     "停止",       "不写", "不创建",
                         "不追加", "不保存", "不导出", "不存为",   "如何",       "怎么", "假如",
                         "如果",   "示例",   "?",      "？",       "仅查看",     "只读", "do not ",
                         "don't ", "never ", "not ",   "without ", "instead of "}))
        return false;
    // Explicit target after the action. Never match a suffix, e.g. 'x.txt' in 'ax.txt'.
    bool single = true;
    string other = request;
    size_t p = 0;
    while ((p = other.find(target, p)) != string::npos)
        other.replace(p, target.size(), " ");
    if (any(other, {".txt", ".md", ".csv", ".log", ".json", ".cpp", ".py", ".h"}))
        single = false;
    auto after = [&](const string &action) {
        size_t at = 0;
        while ((at = request.find(action, at)) != string::npos) {
            at += action.size();
            size_t i = request.find_first_not_of(" \t\"'\x60", at);
            if (i == string::npos)
                break;
            for (const string prefix :
                 {"一个文件", "文件名为", "名为", "文件", "一个", "到", "至", "向", "“", "「"}) {
                if (request.compare(i, prefix.size(), prefix) == 0) {
                    i = request.find_first_not_of(" \t\"'\x60", i + prefix.size());
                    if (i == string::npos)
                        break;
                }
            }
            if (i == string::npos || request.compare(i, target.size(), target) != 0)
                continue;
            size_t end = i + target.size();
            if (end == request.size() || string(" \"'\x60\t\n:").find(request[end]) != string::npos ||
                static_cast<unsigned char>(request[end]) >= 128)
                return true;
        }
        return false;
    };
    bool create = after("新建") || after("创建") || after("写入") || after("保存") || after("保存为") ||
                  after("保存到") || after("存为") || after("生成") || after("create ");
    if (op == "create")
        return create;
    // Chinese often places the object before 追加. An omitted object after
    // creation is accepted only for a single, unambiguous file.
    if (after("追加") || after("append "))
        return true;
    for (const string prep : {"向", "给", "在"}) {
        for (const string space : {"", " "}) {
            auto phrase = prep + space + target;
            if (any(request,
                    {phrase + " 追加", phrase + "追加", phrase + " 中追加", phrase + "中追加"}))
                return true;
        }
    }
    if (!single || !any(request, {"追加", "append "}))
        return false;
    return create || after("然后向") || after("接着向") || after("向") || after("给");
}
} // namespace admission
