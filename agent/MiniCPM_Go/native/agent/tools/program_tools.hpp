#pragma once
#include <cjson/cJSON.h>
#include <initializer_list>
#include <string>
#include <string_view>
#include <vector>

// This checks evidence after a successful sandbox run, never grants a command.
// Bash reports one exit code for the whole command. Accept a small literal
// subset where exit 0 entails that the requested interpreter was invoked.
namespace native_agent {
namespace program53 {
using std::string;
using std::string_view;

inline bool any(string_view text, std::initializer_list<string_view> phrases) {
    for (auto s : phrases)
        if (text.find(s) != string_view::npos)
            return true;
    return false;
}

inline constexpr string_view pathChars =
    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-/\\";
inline constexpr string_view nameChars = pathChars.substr(0, pathChars.find('/'));
inline bool isScript(string_view name) {
    if (name.size() <= 3 || name.size() > 124 || name.front() == '.' || name.front() == '-' ||
        name.find("..") != string_view::npos || name.find_first_not_of(nameChars) != string_view::npos)
        return false;
    const auto suffix = name.substr(name.size() - 3);
    return suffix == ".py" || suffix == ".sh";
}

inline string_view localName(string_view path) {
    if (path.substr(0, 6) == "/work/")
        path.remove_prefix(6);
    if (path.substr(0, 2) == "./")
        path.remove_prefix(2);
    return path;
}

inline string runHint(const string &script) {
    if (!isScript(script))
        return {};
    return (script.substr(script.size() - 3) == ".sh" ? "bash " : "python3 ") + script;
}

// The isolated PATH resolves sh and bash in /bin. Even where sh is a
// symlink to bash, argv[0] changes shell semantics, so keep them distinct.
inline string_view shellId(string_view word) {
    if (word == "sh" || word == "/bin/sh")
        return "sh";
    if (word == "bash" || word == "/bin/bash")
        return "bash";
    return {};
}
inline string_view nextWord(string_view text, size_t &i) {
    const auto first = text.find_first_of(pathChars, i);
    if (first == string_view::npos) {
        i = first;
        return {};
    }
    i = text.find_first_not_of(pathChars, first);
    auto word = text.substr(first, i - first);
    if (word.back() == '.')
        word.remove_suffix(1);
    if (word == "Bash" || word == "BASH")
        return "bash";
    if (word == "SH")
        return "sh";
    return word;
}

// Name extraction imposes a requirement, never a grant. Do not bind a quoted
// sentence, example command or source literal as the requested script. A
// quoted filename alone is fine when a verb is outside the quotes.
struct Target {
    string text, name, shell;
    bool ambiguous = false, quotedRun = false;
};
inline Target target(string_view goal) {
    Target result;
    struct Quote {
        string_view open, close;
    };
    static constexpr string_view fence = "\x60\x60\x60";
    static constexpr Quote quotes[] = {{fence, fence}, {"“", "”"}, {"「", "」"},
                                       {"『", "』"},   {"‘", "’"}, {"《", "》"},
                                       {"\"", "\""},   {"'", "'"}, {"`", "`"}};
    for (size_t i = 0; i < goal.size();) {
        const size_t start = i;
        // Keep the apostrophe in English contractions such as "don't".
        if (goal[i] == '\'' && i && i + 1 < goal.size() && goal[i - 1] == 'n' && goal[i + 1] == 't') {
            result.text += goal[i++];
            continue;
        }
        for (const auto &q : quotes) {
            if (goal.substr(i, q.open.size()) != q.open)
                continue;
            i += q.open.size();
            auto end = goal.find(q.close, i);
            auto body = goal.substr(i, end - i);
            if (q.open == fence)
                body = {};
            // Preserve an isolated operand in e.g. 用 `sh` 运行. A quoted
            // command or an unrelated quoted label never selects a shell.
            bool operand = false;
            if (!shellId(body).empty()) {
                const auto last = result.text.find_last_not_of(" \t");
                if (last != string::npos)
                    for (string_view verb : {"用", "以", "通过", "指定", "选"}) {
                        if (last + 1 >= verb.size() &&
                            !result.text.compare(last + 1 - verb.size(), verb.size(), verb))
                            operand = true;
                    }
            }
            result.text += ' ';
            const bool filename =
                body.size() > 3 && body.find_first_not_of(pathChars) == string_view::npos &&
                (body.substr(body.size() - 3) == ".sh" || body.substr(body.size() - 3) == ".py");
            if (end != string_view::npos && (filename || operand))
                result.text += body;
            else if (any(body, {"运行", "执行", "bash ", "sh ", "python3 ", "run ", "execute "}))
                result.quotedRun = true;
            result.text += ' ';
            i = end == string_view::npos ? goal.size() : end + q.close.size();
            break;
        }
        if (start == i)
            result.text += goal[i++];
    }
    // A submitted source listing may contain a shebang, another invocation
    // or arbitrary filenames. Keep the full text for checking prohibitions.
    string_view text = result.text;
    const auto line = text.find('\n');
    const auto header = text.substr(0, line);
    if (line != string_view::npos &&
        (any(header, {"源代码", "源码", "下方代码", "以下代码", "原样写入", "原封不动写入"}) ||
         text.substr(line + 1, 2) == "#!"))
        text = header;
    size_t lastInterpreter = string::npos;
    for (size_t i = 0; i < text.size();) {
        const auto position = text.find_first_of(pathChars, i);
        auto word = nextWord(text, i);
        if (auto id = shellId(word); !id.empty()) {
            // A reference to the outer bash tool is not the interpreter
            // requirement for the program it starts.
            const size_t after = i == string_view::npos ? i : text.find_first_not_of(" \t", i);
            if (after != string_view::npos &&
                (text.substr(after, 6) == "工具" || text.substr(after, 6) == "终端"))
                continue;
            if (!result.shell.empty() && shellId(result.shell) != id) {
                // A disjunction grants a choice of interpreters for one
                // entry point. A sequence requires separate proofs.
                auto join = text.substr(lastInterpreter, position - lastInterpreter);
                auto start = join.find_first_not_of(" \t");
                if (start != string::npos)
                    join = join.substr(start, join.find_last_not_of(" \t") - start + 1);
                if (result.shell != "either" && (join == "或" || join == "或者" || join == "or")) {
                    result.shell = "either";
                    lastInterpreter = i;
                    continue;
                }
                result.ambiguous = true;
                break;
            }
            lastInterpreter = i;
            if (word.size() > result.shell.size())
                result.shell = word;
            continue;
        }
        const auto slash = word.find_last_of("/\\");
        if (slash != string_view::npos && !shellId(word.substr(slash + 1)).empty()) {
            result.ambiguous = true; // Do not replace an unsupported interpreter path.
            break;
        }
        if (word.size() <= 3)
            continue;
        auto suffix = word.substr(word.size() - 3);
        if (suffix != ".py" && suffix != ".sh")
            continue;
        auto name = localName(word);
        if (!isScript(name) || (!result.name.empty() && name != result.name)) {
            result.ambiguous = true;
            break;
        }
        result.name = name;
    }
    if (!result.shell.empty() && !result.name.empty() &&
        result.name.substr(result.name.size() - 3) != ".sh")
        result.ambiguous = true;
    if (result.ambiguous)
        result.name.clear();
    return result;
}
inline bool ambiguousScript(const string &goal) {
    return target(goal).ambiguous;
}

inline bool blockedRun(const Target &parsed) {
    auto text = parsed.text;
    // Remove just the positive reminder. A later prohibition in the same
    // clause ("别忘了别运行") still has its own scope.
    for (string_view reminder : {"别忘了", "别忘记"})
        for (size_t i = 0; (i = text.find(reminder, i)) != string::npos; i += reminder.size())
            text.replace(i, reminder.size(), reminder.size(), ' ');
    if (parsed.quotedRun && !any(text, {"运行", "执行", "跑", "run ", "execute "}))
        return true;
    if (any(text, {"只解释", "只说明", "仅说明", "仅解释", "举例", "示例", "复述", "翻译", "如何",
                   "怎么", "do not run", "do not execute", "never run", "don't run", "don't execute"}))
        return true;
    // Scope a prohibition to its own clause. In particular, a constraint on
    // guessing a result must not suppress an explicit execution requirement.
    for (size_t i = 0; i < text.size();) {
        size_t end = i;
        for (; end < text.size(); ++end) {
            auto p = string_view(text).substr(end, 3);
            if (p == "，" || p == "。" || p == "；" || p.front() == ',' || p.front() == ';' ||
                p.front() == '\n')
                break;
        }
        const auto clause = string_view(text).substr(i, end - i);
        for (string_view no : {"不要", "禁止",   "不许",   "不得",   "不可", "不能",   "不用",
                               "不需", "不准",   "无需",   "别",     "勿",   "不运行", "不执行",
                               "不跑", "不实际", "不真正", "不直接", "不必", "无须",   "不允许"}) {
            auto at = clause.find(no);
            if (at == string_view::npos)
                continue;
            auto rest = clause.substr(at);
            if (any(rest, {"跑", "用终端", "python3 "}))
                return true;
            for (size_t p = 0; p < rest.size();)
                if (!shellId(nextWord(rest, p)).empty())
                    return true;
            for (string_view verb : {"运行", "执行"}) {
                for (size_t p = 0; (p = rest.find(verb, p)) != string_view::npos;) {
                    p += verb.size();
                    if (rest.substr(p, 6) != "结果")
                        return true;
                }
            }
        }
        i = end + 1;
    }
    return false;
}
inline string scriptName(const string &goal) {
    const auto parsed = target(goal);
    return blockedRun(parsed) ? string{} : parsed.name;
}

inline string runHint(const string &script, const string &request) {
    auto parsed = target(request);
    if (!isScript(script) || parsed.ambiguous || blockedRun(parsed) ||
        (!parsed.name.empty() && parsed.name != script))
        return {};
    if (parsed.shell.empty() || parsed.shell == "either")
        return runHint(script);
    if (script.substr(script.size() - 3) != ".sh")
        return {};
    return parsed.shell + " " + script;
}

inline bool needsCode(const Target &parsed, const string &script) {
    const string &goal = parsed.text;
    if (blockedRun(parsed) || parsed.ambiguous)
        return false;
    if (any(goal,
            {"用代码", "代码算", "代码计算", "编程", "编写程序", "写程序", "写个程序", "写代码",
             "运行这个文件", "运行程序", "执行程序", "运行脚本", "执行脚本", "执行代码", "运行代码"}))
        return true;
    if (any(goal, {"程序", "脚本", "代码"}) &&
        any(goal, {"写", "编", "生成", "计算", "算出", "求和", "运行", "执行"}))
        return true;
    if (any(goal, {"Python", "python"}) &&
        any(goal, {"写", "编", "生成", "计算", "算出", "求和", "运行", "执行这个文件"}))
        return true;
    if (!parsed.shell.empty() && any(goal, {"运行", "执行", "跑", "run ", "execute "}) &&
        (!script.empty() || !parsed.name.empty()))
        return true;
    const string &name = script.empty() ? parsed.name : script;
    if (name.empty() || goal.find(name) == string::npos)
        return false;
    // Reading a program with "cat" is still an ordinary terminal task.
    if (any(goal, {"运行", "跑", "run ", "execute "}))
        return true;
    if (any(goal, {"执行 cat ", "执行命令 cat "}))
        return false;
    return !parsed.shell.empty() || any(goal, {"执行", "python3 " + name});
}
inline bool needsCode(const string &request, const string &script) {
    return needsCode(target(request), script);
}

inline bool source(string_view code) {
    while (!code.empty()) {
        auto pos = code.find_first_not_of(" \t\r\n");
        if (pos == string_view::npos)
            return false;
        if (code[pos] != '#')
            return true;
        auto end = code.find('\n', pos);
        if (end == string_view::npos)
            return false;
        code.remove_prefix(end + 1);
    }
    return false;
}

inline bool interpreter(const std::vector<string> &words, const string &script, const cJSON *files,
                        string_view requiredShell = {}) {
    if (words.empty())
        return false;
    string_view bin = words[0];
    const bool shell = !shellId(bin).empty();
    if (requiredShell == "either" ? !shell
                                  : (!requiredShell.empty() && shellId(bin) != shellId(requiredShell)))
        return false;
    if (!shell) {
        if (bin.substr(0, 9) == "/usr/bin/")
            bin.remove_prefix(9);
        if (bin != "python" && bin != "python3" && bin != "python3.10")
            return false;
    }
    for (size_t i = 1; i < words.size(); ++i) {
        string_view path = words[i];
        if (path == "--") {
            if (++i == words.size())
                return false;
            path = words[i];
        } else if (path == "-c") {
            return !shell && script.empty() && i + 1 < words.size() && source(words[i + 1]);
        } else if (!path.empty() && path.front() == '-') {
            // In particular reject -V, -h, -i and -m which can skip the
            // named script, consume a different operand, or mask an error.
            // In Bash -n, -s, -c and the option-taking flags can read a
            // different program or succeed without executing the file.
            if (path.size() == 1 ||
                path.find_first_not_of(shell ? "eu" : "BEIOqsSu", 1) != string_view::npos)
                return false;
            continue;
        }
        path = localName(path);
        if (!isScript(path) || path.substr(path.size() - 3) != (shell ? ".sh" : ".py") ||
            (!script.empty() && path != script) || !cJSON_IsObject(files))
            return false;
        auto file = cJSON_GetObjectItemCaseSensitive(files, string(path).c_str());
        return cJSON_IsString(file) && file->valuestring && source(file->valuestring);
    }
    return false;
}

inline bool executed(const string &goal, const string &cmd, const string &script, const cJSON *files,
                     bool requireProgram = false, bool directOutput = false) {
    const auto end = cmd.find_last_not_of(" \t\n");
    if (end == string::npos || cmd.size() > 8192 || cmd.find('\0') != string::npos)
        return false;
    auto parsed = target(goal);
    if (parsed.ambiguous || blockedRun(parsed) ||
        (!parsed.name.empty() && !script.empty() && parsed.name != script))
        return false;
    const auto &expected = script.empty() ? parsed.name : script;
    if (!requireProgram && !directOutput && !needsCode(parsed, expected))
        return true;
    std::vector<string> words;
    // The qualifying command must be first. Only allow &&-chained literal
    // consumers, e.g. "python3 calc.py > out.txt && cat out.txt". Pipelines,
    // substitutions, comments and fallback commands are not execution proof.
    char redirect = 0;
    bool tail = false;
    string output;
    for (size_t i = 0; i <= end;) {
        char ch = cmd[i];
        if (ch == ' ' || ch == '\t') {
            ++i;
            continue;
        }
        if (cmd.compare(i, 2, "&&") == 0) {
            if (directOutput || redirect || words.empty() || tail)
                return false;
            if (!interpreter(words, expected, files, parsed.shell))
                return false;
            words.clear();
            tail = true;
            i += 2;
            continue;
        }
        if (cmd.compare(i, 4, "2>&1") == 0) {
            if (directOutput || redirect || words.empty() ||
                (i + 4 <= end && cmd[i + 4] != ' ' && cmd[i + 4] != '\t'))
                return false;
            i += 4;
            continue;
        }
        if (ch == '>' || ch == '<') {
            if ((directOutput && ch == '>') || redirect || words.empty() || tail)
                return false;
            redirect = ch;
            if (ch == '>' && i < end && cmd[i + 1] == '>')
                ++i;
            ++i;
            continue;
        }
        string word;
        const size_t start = i;
        while (i <= end) {
            ch = cmd[i];
            if (ch == ' ' || ch == '\t' || ch == '<' || ch == '>' || ch == '&')
                break;
            if (ch == '\'' || ch == '"') {
                char quote = ch;
                ++i;
                for (; i <= end && cmd[i] != quote; ++i) {
                    if (quote == '"' && (cmd[i] == '$' || cmd[i] == char(96)))
                        return false;
                    if (quote == '"' && cmd[i] == '\\') {
                        if (++i > end || (cmd[i] != '"' && cmd[i] != '\\'))
                            return false;
                    }
                    word += cmd[i];
                }
                if (i > end)
                    return false;
                ++i;
            } else {
                if (ch == char(96) || string_view("\r\n\\#;|()$?*[]{}~").find(ch) != string_view::npos)
                    return false;
                word += ch;
                ++i;
            }
        }
        if (start == i)
            return false;
        if (redirect) {
            auto name = localName(word);
            if (name.empty() || name.find_first_not_of(nameChars) != string_view::npos ||
                isScript(name))
                return false;
            if (redirect == '>')
                output = name;
            redirect = 0;
        } else {
            // Bash treats an adjacent number as a descriptor, not argv.
            if (i <= end && (cmd[i] == '>' || cmd[i] == '<') &&
                word.find_first_not_of("0123456789") == string::npos)
                return false;
            words.push_back(word);
        }
    }
    if (redirect || words.empty())
        return false;
    if (!tail)
        return interpreter(words, expected, files, parsed.shell);
    // cat can only read the file that just received this script's stdout.
    if (words[0] == "cat")
        return !output.empty() && words.size() == 2 && localName(words[1]) == output;
    if (words[0] != "wc")
        return false;
    for (const auto &arg : words)
        if (isScript(localName(arg)))
            return false;
    return true;
}
} // namespace program53
} // namespace native_agent
