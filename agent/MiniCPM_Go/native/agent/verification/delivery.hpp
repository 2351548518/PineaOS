#pragma once

// A program's scratch files are not the user's workspace. Only publish names
// authorized by the original request, never names inferred from the output of
// a command, a tool, an attachment, or the model's "outputs" field.
#include "admission.hpp"
#include "command.hpp"
#include <cjson/cJSON.h>
#include <map>
#include <set>
#include <string>
#include <stdexcept>
#ifdef __linux__
#include "../sandbox/workspace.hpp"
#endif

namespace native_agent {
namespace runtime64 {
namespace delivery {
using std::string;
using Names = std::set<string>;
using Files = std::map<string, string>;
struct Selection {
    Names active, omitted;
    string problem;
    Names scratch;
};

// Temporary-only is a negative capability. It can never authorize export,
// even when a model includes the scratch name in its "outputs" list.
inline bool temporaryOnly(const string &goal) {
    // The location itself is sufficient to veto publication. An adverb
    // ("only", "just") is not required and spacing is not significant.
    string compact;
    compact.reserve(goal.size());
    for (size_t i = 0; i < goal.size();) {
        if (!goal.compare(i, 3, "　")) {
            i += 3;
            continue;
        }
        if (!goal.compare(i, 2, "\xc2\xa0")) {
            i += 2;
            continue;
        }
        unsigned char c = goal[i++];
        if (c > 32)
            compact += char(c >= 'A' && c <= 'Z' ? c + 32 : c);
    }
    return admission::any(compact, {"沙盒",
                                    "沙箱",
                                    "临时目录",
                                    "临时工作目录",
                                    "临时工作区",
                                    "临时文件",
                                    "临时终端",
                                    "临时空间",
                                    "临时保存",
                                    "临时存储",
                                    "仅本次使用",
                                    "不持久化",
                                    "不保留文件",
                                    "暂存目录",
                                    "sandbox",
                                    "scratchdirectory",
                                    "scratchfolder",
                                    "temporarydirectory",
                                    "temporaryfolder",
                                    "/tmp/"});
}

// When a separate, literal file read was requested, a program printing a
// matching value is insufficient. Bind the returned bytes to the same file.
inline bool readCommand(const string &command, const string &name) {
    for (const string program : {"cat", "/bin/cat", "/usr/bin/cat"})
        for (const string prefix : {" ", " -- "})
            for (const string &path : {name, "./" + name})
                if (command == program + prefix + path ||
                    command == program + prefix + "'" + path + "'" ||
                    command == program + prefix + "\"" + path + "\"")
                    return true;
    return false;
}
inline bool readMatches(const cJSON *result, const cJSON *file) {
    auto get = [&](const char *k) { return cJSON_GetObjectItemCaseSensitive(result, k); };
    return cJSON_IsString(file) && cJSON_IsString(get("stdout")) && confirmedCommand(result) &&
           string(file->valuestring) == get("stdout")->valuestring;
}

inline bool filenameByte(unsigned char c) {
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_' ||
           c == '-' || c == '.';
}
inline string splitClauses(string text) {
    for (const string sep : {"。", "，", ",", "；", ";", "？", "！"}) {
        size_t pos = 0;
        while ((pos = text.find(sep, pos)) != string::npos)
            text.replace(pos, sep.size(), "\n");
    }
    return text;
}
inline bool requiresRead(const string &goal, const string &name) {
    if (name.empty())
        return false;
    const auto text = splitClauses(goal);
    // Bind an independent read to an exact, already authorized filename.
    // This adds a postcondition only, never a workspace or export capability.
    for (auto at = text.find(name); at != string::npos; at = text.find(name, at + name.size())) {
        if ((at && filenameByte(text[at - 1])) ||
            (at + name.size() < text.size() && filenameByte(text[at + name.size()])))
            continue;
        const auto begin = text.rfind('\n', at) + 1;
        const auto clause = text.substr(begin, text.find('\n', at) - begin);
        if (admission::any(clause,
                           {"不要", "不必", "不需", "别", "禁止", "不使用", "不用", "示例", "无需",
                            "勿", "不执行", "不运行", "不读", "不回读", "不再", "假设"}))
            continue;
        const auto before = clause.substr(0, at - begin);
        const auto cat = before.rfind("cat ");
        const bool literal =
            cat != string::npos && cat + 4 == before.size() && (!cat || !filenameByte(before[cat - 1]));
        if ((literal && admission::any(clause, {"读取", "核对", "执行", "运行"})) ||
            admission::any(before, {"读回", "回读", "单独读取", "重新读取", "再次读取"}) ||
            admission::any(clause.substr(at - begin + name.size()), {"读回", "回读"}))
            return true;
    }
    return false;
}
inline bool fileType(const string &s) {
    auto pos = s.rfind('.');
    if (pos == string::npos)
        return false;
    auto end = s.substr(pos);
    for (char &c : end)
        if (c >= 'A' && c <= 'Z')
            c += 32;
    return end == ".txt" || end == ".md" || end == ".csv" || end == ".log" || end == ".json" ||
           end == ".py" || end == ".cpp" || end == ".h";
}
inline bool createVerb(const string &s) {
    return admission::any(s,
                          {"创建", "新建", "写入", "保存", "存为", "存到", "导出", "生成", "create "});
}
inline bool mentionsOutput(const string &s) {
    return createVerb(s) && s.find('.') != string::npos;
}

// Do not infer a value from an item being present in the scratch directory.
// A branch can only be established by the original observed option or an
// explicit successful execution receipt, never by the model's chosen actions.
inline int verifiedBranch(string condition, int observed, bool ran) {
    for (size_t p = 0; (p = condition.find_first_of(" \t\r\n,")) != string::npos;)
        condition.erase(p, 1);
    for (size_t p = 0; (p = condition.find("，")) != string::npos;)
        condition.erase(p, string("，").size());
    if (condition.empty())
        return -1;
    for (const auto word : {"程序运行成功", "程序执行成功", "代码运行成功", "代码执行成功",
                            "脚本运行成功", "脚本执行成功", "成功运行程序", "成功执行程序"})
        if (condition == word)
            return ran ? 0 : -1;
    return observed == 0 || observed == 1 ? observed : -1;
}

inline void collect(Selection &chosen, const string &clause, const string &authorized) {
    size_t previous = 0;
    size_t mentions = 0;
    bool afterName = false;
    for (size_t i = 0; i < clause.size();) {
        if (!filenameByte(clause[i])) {
            ++i;
            continue;
        }
        size_t start = i;
        while (i < clause.size() && filenameByte(clause[i]))
            ++i;
        const auto name = clause.substr(start, i - start);
        const string gap = clause.substr(previous, start - previous);
        if (!fileType(name)) {
            if (name.find('.') != string::npos && createVerb(gap) &&
                admission::instruction(clause, "create", name)) {
                chosen.problem = "指定文件格式或路径不受工作区支持，没有导出文件。";
                return;
            }
            continue;
        }
        if (++mentions > 96) {
            chosen.problem = "文件名过多，无法逐项核验，没有导出文件。";
            return;
        }
        previous = i;
        // Check the whole action in its own clause AND under all applicable
        // restrictions. A dangling 'save' in one clause cannot bind another.
        const bool authorizedHere = admission::instruction(clause, "create", name);
        if (authorizedHere && admission::instruction(authorized, "create", name)) {
            chosen.active.insert(name);
            afterName = true;
            continue;
        }
        // A list without a separate write verb does not expand the original
        // grant. Refuse partial publication instead of silently dropping files.
        if ((afterName &&
             !admission::any(gap, {"读取", "查看", "运行", "执行", "分析", "检查", "核对", "追加",
                                   "比较", "读回", "使用", "根据", "输入", "打开"})) ||
            authorizedHere || createVerb(gap)) {
            chosen.problem = "未核实全部文件的保存权限，请逐一说明要保存的文件名。";
            return;
        }
        afterName = false;
    }
}

inline Selection select(const string &goal, const Names &declared, int observed, bool ran) {
    Selection result;
    if (temporaryOnly(goal)) {
        if (admission::any(goal, {"工作区", "永久", "持久保存", "持久化到", "导出到", "追加到"})) {
            result.problem = "同时指定了临时空间和持久存储，请明确文件范围。";
            return result;
        }
        result.scratch = declared;
        // Collect extra positive requirements, never publishing them.
        // A conditional file is not required on an unselected branch.
        if (!admission::any(goal, {"如果", "否则", "若"})) {
            const string text = splitClauses(goal);
            size_t mentions = 0;
            for (size_t i = 0; i < text.size();) {
                if (!filenameByte(text[i])) {
                    ++i;
                    continue;
                }
                const size_t start = i;
                while (i < text.size() && filenameByte(text[i]))
                    ++i;
                const auto name = text.substr(start, i - start);
                if (!fileType(name) && (name.size() <= 3 || name.substr(name.size() - 3) != ".sh"))
                    continue;
                if (++mentions > 96) {
                    result.problem = "文件名过多，无法逐项核验。";
                    return result;
                }
                // Only an additional requirement in the isolated directory.
                const size_t begin = text.rfind('\n', start) + 1;
                if (admission::instruction(text.substr(begin, text.find('\n', start) - begin), "create",
                                           name))
                    result.scratch.insert(name);
            }
        }
        return result;
    }
    const size_t marker = std::min(goal.find("如果"), goal.find("若"));
    const size_t other = goal.find("否则");
    const string prefix = goal.substr(0, marker);
    const auto unknown = [&]() {
        result.problem = "尚未核实文件所需的条件分支，没有导出文件。";
        return result;
    };
    if (marker == string::npos && other != string::npos && mentionsOutput(goal))
        return unknown();
    collect(result, prefix, prefix);
    if (marker != string::npos && mentionsOutput(goal.substr(marker))) {
        const size_t start =
            marker + (goal.compare(marker, string("若").size(), "若") == 0 ? string("若").size()
                                                                           : string("如果").size());
        if (other < marker || goal.find("如果", start) != string::npos ||
            goal.find("若", start) != string::npos ||
            (other != string::npos && goal.find("否则", other + 1) != string::npos))
            return unknown();
        const string first = goal.substr(start, other - start);
        const string second = other == string::npos ? "" : goal.substr(other + string("否则").size());
        size_t boundary = string::npos, length = 0;
        for (const string sep : {"就", "则"}) {
            size_t at = first.find(sep);
            if (at < boundary) {
                boundary = at;
                length = sep.size();
            }
        }
        // A comma can be inside a compound test. Without an explicit
        // consequence marker accept only a verb immediately after the comma.
        if (boundary == string::npos) {
            for (const string sep : {"，", ","}) {
                size_t at = first.find(sep);
                if (at < boundary) {
                    boundary = at;
                    length = sep.size();
                }
            }
            if (boundary != string::npos) {
                auto startVerb = first.find_first_not_of(" \t", boundary + length);
                bool starts = false;
                if (startVerb != string::npos)
                    for (const string verb : {"创建", "新建", "保存", "写入", "存为"})
                        if (first.compare(startVerb, verb.size(), verb) == 0)
                            starts = true;
                if (!starts)
                    return unknown();
            }
        }
        if (boundary == string::npos)
            return unknown();
        const int side = verifiedBranch(first.substr(0, boundary), observed, ran);
        if (side < 0)
            return unknown();
        const string yes = first.substr(boundary + length);
        const string &active = side ? second : yes;
        const string &ignored = side ? yes : second;
        if (mentionsOutput(active)) {
            const auto authorized = prefix + "\n" + first.substr(0, boundary) + "\n" + active;
            collect(result, active, authorized);
        }
        Selection excluded;
        collect(excluded, ignored, ignored);
        for (const auto &name : excluded.active)
            if (!result.active.count(name))
                result.omitted.insert(name);
    }
    for (const auto &name : declared)
        if (!result.active.count(name) && !result.omitted.count(name))
            result.problem = "没有核实指定文件的保存权限，未导出文件。";
    return result;
}

template <class Turn> inline Selection select(const Turn &t) {
    return select(t.goal, t.goalState.outputs, t.display.observedSide,
                  t.runOK && t.goalState.executed && !t.terminal.pending);
}
inline string contents(const Selection &targets, const cJSON *tree, Files &out) {
    if (!targets.problem.empty())
        return targets.problem;
    for (const auto &name : targets.scratch)
        if (!cJSON_IsString(cJSON_GetObjectItemCaseSensitive(tree, name.c_str())))
            return "尚未核验临时文件 " + name + "。";
    for (const auto &name : targets.active) {
        const auto file = cJSON_GetObjectItemCaseSensitive(tree, name.c_str());
        if (!cJSON_IsString(file) || !file->valuestring)
            return "没有找到要保存的工作文件 " + name + "。";
        out.emplace(name, file->valuestring);
    }
    return {};
}

// Run the full preflight under the same directory lock, then publish using
// the sandbox's create-only operation. A concurrent name race still cannot
// replace an existing file. A late failure can leave *our* committed files
// behind. Never unlink a path that might have been replaced by the user.
template <class Store, class Verify, class Note>
inline string publish(Store &store, const Files &files, Names &created, Verify verify, Note note) {
    bool started = false;
    try {
        verify();
        size_t additional = 0;
        for (const auto &pair : files) {
            const auto &name = pair.first;
            if (created.count(name)) {
                if (store.read(name) != pair.second)
                    return "已交付文件与本轮内容不符，未覆盖原文件。";
            } else {
                store.preflight(name, pair.second);
                ++additional;
            }
        }
        store.capacity(additional);
        for (const auto &pair : files)
            if (!created.count(pair.first)) {
                verify();
                started = true;
                store.create(pair.first, pair.second);
                created.insert(pair.first);
            }
        for (const auto &pair : files) {
            verify();
            if (store.read(pair.first) != pair.second)
                return "工作区回读不一致，尚未核实全部文件，请先核对工作区。";
            note("工作区 " + pair.first + " 已回读核对 " + std::to_string(pair.second.size()) +
                 " 字节");
        }
    } catch (const std::exception &) {
        return started ? "未核实全部文件，部分可能已写入，请先核对工作区。"
                       : "工作区不可用、文件名不合法或文件已存在，没有覆盖原文件。";
    }
    return {};
}
#ifdef __linux__
struct Workspace {
    sandbox::detail::Workspace store;
    explicit Workspace(int fd) : store(fd) {
        sandbox::detail::require(::flock(store.dir(), LOCK_EX | LOCK_NB) == 0, "工作区正忙");
    }
    void preflight(const string &name, const string &body) {
        struct stat info{};
        sandbox::detail::require(
            sandbox::detail::validName(name) && body.size() <= sandbox::detail::fileLimit &&
                sandbox::detail::utf8(body) &&
                ::fstatat(store.dir(), name.c_str(), &info, AT_SYMLINK_NOFOLLOW) < 0 && errno == ENOENT,
            "文件名、内容或目标路径不可用");
    }
    void capacity(size_t count) {
        sandbox::detail::require(store.list().size() + count <= 120, "工作区已满");
    }
    void create(const string &name, const string &body) {
        store.write(name, "create", body, "");
    }
    string read(const string &name) {
        return store.read(name);
    }
};
#endif
} // namespace delivery

// Apply only to a temporary copy of the semantic objective. Never drop a
// requirement from the persistent checkpoint based on an unverified branch.
template <class Turn, class Objective>
inline std::string deliveryMissing(const Turn &t, Objective &expected) {
    const auto chosen = delivery::select(t);
    if (!chosen.problem.empty())
        return chosen.problem;
    expected.outputs = chosen.active;
    expected.outputs.insert(chosen.scratch.begin(), chosen.scratch.end());
    if (!expected.outputs.empty())
        expected.needs.insert("artifact");
    else if (!chosen.omitted.empty())
        expected.needs.erase("artifact");
    else if (expected.has("artifact"))
        return "请明确要在工作区保存的文件名。";
    return {};
}

#ifdef __linux__
template <class Turn> inline std::string deliver(Turn &t) {
    auto expected = t.goalState;
    if (auto why = deliveryMissing(t, expected); !why.empty())
        return why;
    delivery::Files files;
    if (auto why = delivery::contents(delivery::select(t), t.terminal.files.get(), files); !why.empty())
        return why;
    if (files.empty())
        return {};
    try {
        delivery::Workspace workspace(t.job.fd);
        return delivery::publish(
            workspace, files, t.created, [&] { t.job.verify(); },
            [&](const std::string &s) { t.note(s); });
    } catch (const std::exception &) {
        return "工作区暂不可用，未确认文件交付。";
    }
}
#endif
} // namespace runtime64
} // namespace native_agent
