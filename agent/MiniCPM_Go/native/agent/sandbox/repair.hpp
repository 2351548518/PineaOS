#pragma once
#include "../runtime/inputs.hpp"
#include "../runtime/loop.hpp"
#include "../verification/command.hpp"
#include <charconv>

namespace native_agent::terminal {
// Feedback for a failed experiment. No command text, program body or stderr
// is copied into system instructions or into the replay barrier.
struct Repair {
    struct Attempt {
        string command, workspace;
    };
    vector<Attempt> recent;
    string location;
    enum class Kind { none, incomplete, timeout, missing, denied, diagnostic, unknown };
    Kind kind = Kind::none;
    static string revision(const cJSON *files) {
        string ordered;
        goagent::loop_detail::canonicalize(files, ordered);
        return inputs::fingerprint(ordered);
    }
    static Attempt before(const string &command, const cJSON *files) {
        return {inputs::fingerprint(trim(command)), revision(files)};
    }
    bool repeats(const string &cmd, const cJSON *files) const {
        if (recent.empty())
            return false;
        const auto key = inputs::fingerprint(trim(cmd));
        string version;
        for (const auto &a : recent) {
            if (key != a.command)
                continue;
            if (version.empty())
                version = revision(files);
            if (a.workspace == version)
                return true;
        }
        return false;
    }

    // Read only references to files known to this isolated turn. Ignore
    // external paths, similarly named files, text outside the line range
    // and arbitrary strings from the process. This is a hint, never proof.
    static string locate(const string &err, const cJSON *files) {
        string result;
        size_t last = 0;
        for (auto f = files ? files->child : nullptr; f; f = f->next) {
            if (!cJSON_IsString(f) || !f->string)
                continue;
            const string name = f->string;
            if (name.empty() || name.size() > 96 ||
                name.find_first_not_of(
                    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-") !=
                    string::npos)
                continue;
            for (size_t at = err.find(name); at != string::npos;
                 at = err.find(name, at + name.size())) {
                size_t begin = at;
                for (const string prefix : {"/work/", "./"})
                    if (begin >= prefix.size() &&
                        !err.compare(begin - prefix.size(), prefix.size(), prefix)) {
                        begin -= prefix.size();
                        break;
                    }
                if (begin && string(" \t\n\"'(").find(err[begin - 1]) == string::npos)
                    continue;
                const size_t after = at + name.size();
                for (const string marker : {"\", line ", ": line ", ": ", ":"}) {
                    if (err.compare(after, marker.size(), marker) != 0)
                        continue;
                    const auto first = err.data() + after + marker.size(),
                               end = err.data() + err.size();
                    size_t line = 0;
                    auto n = from_chars(first, end, line);
                    if (n.ec != errc{} || !line ||
                        (n.ptr != end && string(" \t\n\r:,").find(*n.ptr) == string::npos))
                        continue;
                    const string_view code = f->valuestring;
                    const size_t count = std::count(code.begin(), code.end(), '\n') +
                                         (!code.empty() && code.back() != '\n');
                    if (at >= last && line <= count) {
                        last = at;
                        result = name + " 第" + to_string(line) + "行";
                    }
                }
            }
        }
        return result;
    }
    void record(Attempt attempt, const cJSON *receipt, const cJSON *files) {
        using goagent::loop_detail::field;
        location.clear();
        if (runtime64::confirmedCommand(receipt)) {
            kind = Kind::none;
            return;
        }
        if (recent.size() == 4)
            recent.erase(recent.begin());
        recent.push_back(move(attempt));
        auto code = field(receipt, "exit_code");
        if (cJSON_IsTrue(field(receipt, "timed_out")))
            kind = Kind::timeout;
        else if (cJSON_IsNumber(code) && code->valueint != 0) {
            kind = code->valueint == 127   ? Kind::missing
                   : code->valueint == 126 ? Kind::denied
                                           : Kind::diagnostic;
            location = locate(str(receipt, "stderr"), files);
        } else if (cJSON_IsTrue(field(receipt, "truncated")))
            kind = Kind::incomplete;
        else
            kind = Kind::unknown;
    }
    string guidance(const cJSON *files) const {
        if (kind == Kind::none || recent.empty())
            return "检查退回的命令或文件参数，先纠正问题再验证。";
        const bool changed = revision(files) != recent.back().workspace;
        if (kind == Kind::timeout)
            return "命令超时。先检查是否有等待输入或计算量过大的部分，缩小验证范围。";
        if (kind == Kind::incomplete)
            return "命令退出但输出不完整。分段核对，不能用截断值作答或判定分支。";
        if (kind == Kind::missing || kind == Kind::denied)
            return "核对命令、解释器和工作目录。仅使用允许的本地工具，不要提升权限。";
        if (changed)
            return "工作文件已有变化，先核对修改，再用原始输入重新验证。";
        return (location.empty() ? string() : "诊断可能指向 " + location + "。") +
               "结合退出码与 stderr 定位原因，保留原始输入，修正源码或调用参数后验证。";
    }
    void save(Json &frame) const {
        if (recent.empty())
            return;
        auto attempts = cJSON_AddArrayToObject(frame.get(), "failed_inputs");
        for (auto &entry : recent) {
            auto row = obj();
            add(row, "cmd", entry.command);
            add(row, "files", entry.workspace);
            cJSON_AddItemToArray(attempts, row.release());
        }
        cJSON_AddNumberToObject(frame.get(), "failure_kind", static_cast<int>(kind));
    }
    void restore(const Json &frame) {
        using goagent::loop_detail::field;
        recent.clear();
        location.clear();
        kind = Kind::none;
        auto rows = field(frame.get(), "failed_inputs");
        if (!rows)
            return;
        auto why = field(frame.get(), "failure_kind");
        check(cJSON_IsArray(rows) && cJSON_GetArraySize(rows) <= 4 && cJSON_IsNumber(why) &&
                  why->valuedouble == why->valueint && why->valueint >= 0 &&
                  why->valueint <= static_cast<int>(Kind::unknown),
              "无法核对调试记录");
        kind = static_cast<Kind>(why->valueint);
        for (auto v = rows->child; v; v = v->next) {
            Attempt a{str(v, "cmd"), str(v, "files")};
            check(a.command.size() == 44 && a.workspace.size() == 44, "无法确认失败输入");
            recent.push_back(move(a));
        }
    }
};
} // namespace native_agent::terminal
