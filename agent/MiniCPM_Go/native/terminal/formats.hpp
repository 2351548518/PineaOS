#pragma once
#include "text.hpp"
#include <signal.h>
#include <sys/prctl.h>

namespace term {
inline string inspect_csv(const string &data) {
    Args header, row;
    vector<size_t> sizes;
    vector<double> sums;
    string cell;
    bool quoted = false, closed = false, at_start = true;
    size_t count = 0;
    auto end_field = [&]() {
        require(row.size() < 128, "CSV 需要 1 到 128 列");
        row.push_back(cell);
        cell.clear();
        closed = false;
        at_start = true;
    };
    auto end_row = [&]() {
        if (header.empty()) {
            require(!row.empty(), "CSV 需要 1 到 128 列");
            header = row;
            sizes.resize(header.size());
            sums.resize(header.size());
        } else {
            require(row.size() == header.size(), "CSV 列数不一致");
            ++count;
            for (size_t i = 0; i < row.size(); ++i) {
                char *end = nullptr;
                double value = strtod(row[i].c_str(), &end);
                if (end == row[i].c_str())
                    continue;
                while (*end == ' ' || *end == '\t')
                    ++end;
                if (!*end && isfinite(value)) {
                    ++sizes[i];
                    sums[i] += value;
                }
            }
        }
        row.clear();
    };
    for (size_t i = 0; i < data.size(); ++i) {
        char c = data[i];
        if (quoted) {
            if (c != '"')
                cell += c;
            else if (i + 1 < data.size() && data[i + 1] == '"') {
                cell += '"';
                ++i;
            } else {
                quoted = false;
                closed = true;
            }
        } else if (c == ',')
            end_field();
        else if (c == '\n' || c == '\r') {
            if (!row.empty() || !at_start)
                end_field();
            end_row();
            if (c == '\r' && i + 1 < data.size() && data[i + 1] == '\n')
                ++i;
        } else {
            require(!closed, "CSV 引号格式有误");
            if (c == '"' && at_start)
                quoted = true;
            else
                cell += c;
            at_start = false;
        }
    }
    require(!quoted, "CSV 引号未闭合");
    if (!row.empty() || !at_start) {
        end_field();
        end_row();
    }
    require(!header.empty(), "CSV 需要 1 到 128 列");
    ostringstream out;
    out << count << " 条数据 · " << header.size() << " 列";
    for (size_t i = 0; i < header.size(); ++i) {
        out << "\n" << i + 1 << ". " << prefix(header[i], 64);
        if (sizes[i])
            out << " · " << sizes[i] << " 个数值，均值 " << sums[i] / sizes[i];
    }
    return out.str();
}

// Bound recursive depth before entering cJSON and reject its permissive
// handling of raw controls, leading zeroes and non-finite numeric input.
inline string inspect_json(const string &text, bool pretty = true) {
    size_t depth = 0;
    for (size_t i = 0; i < text.size(); ++i) {
        char c = text[i];
        if (c == '"') {
            while (++i < text.size() && text[i] != '"') {
                require((unsigned char)text[i] >= 32, "JSON 字符串无效");
                if (text[i] == '\\')
                    ++i;
            }
            require(i < text.size(), "JSON 字符串未闭合");
        } else if (c == '[' || c == '{') {
            require(++depth <= (pretty ? 20 : 100), "JSON 嵌套过深");
        } else if (c == ']' || c == '}') {
            require(depth > 0, "JSON 格式错误");
            --depth;
        } else if (digit(c) || c == '-') {
            size_t pos = i;
            if (c == '-')
                ++pos;
            require(digit(text[pos]), "JSON 数字错误");
            if (text[pos] == '0')
                ++pos;
            else
                while (digit(text[pos]))
                    ++pos;
            if (text[pos] == '.') {
                ++pos;
                require(digit(text[pos]), "JSON 数字错误");
                while (digit(text[pos]))
                    ++pos;
            }
            if (text[pos] == 'e' || text[pos] == 'E') {
                ++pos;
                if (text[pos] == '+' || text[pos] == '-')
                    ++pos;
                require(digit(text[pos]), "JSON 数字错误");
                while (digit(text[pos]))
                    ++pos;
            }
            require(!digit(text[pos]) && text[pos] != '.' && text[pos] != '+' && text[pos] != '-',
                    "JSON 数字错误");
            i = pos - 1;
        } else if ((unsigned char)c < 32)
            require(c == '\t' || c == '\r' || c == '\n', "JSON 控制字符无效");
        else
            require(c != '+' && c != '.', "JSON 格式错误");
    }
    unique_ptr<cJSON, decltype(&cJSON_Delete)> value(cJSON_ParseWithOpts(text.c_str(), nullptr, 1),
                                                     cJSON_Delete);
    require(bool(value), "JSON 格式错误");
    if (!pretty)
        return {};
    // Re-indent the validated original instead of converting large integers to double.
    string out;
    bool quoted = false;
    size_t nesting = 0;
    auto indent = [&]() {
        out += '\n';
        out.append(nesting * 2, ' ');
    };
    for (size_t i = 0; i < text.size(); ++i) {
        char c = text[i];
        if (quoted) {
            out += c;
            if (c == '\\')
                out += text[++i];
            else if (c == '"')
                quoted = false;
        } else if (c == '"') {
            quoted = true;
            out += c;
        } else if (c == '[' || c == '{') {
            auto next = text.find_first_not_of(" \r\n\t", i + 1);
            out += c;
            if (next != string::npos && (text[next] == ']' || text[next] == '}')) {
                out += text[next];
                i = next;
            } else {
                ++nesting;
                indent();
            }
        } else if (c == ']' || c == '}') {
            require(nesting > 0);
            --nesting;
            indent();
            out += c;
        } else if (c == ',') {
            out += c;
            indent();
        } else if (c == ':')
            out += ": ";
        else if ((unsigned char)c > 32)
            out += c;
        require(out.size() <= pipe_limit * 4, "中间结果过长");
    }
    return out;
}

// A single syntax-only checker for all .py files in this job. The command line
// is constant. Source is length-delimited pipe data, never argv or a script.
// -I -S prevents loading site hooks and modules from the working directory.
class Syntax {
    Fd tx, rx;
    pid_t pid = -1;
    void start() {
        int incoming[2], outgoing[2];
        io(!pipe2(incoming, O_CLOEXEC));
        Fd in(incoming[0]);
        tx.fd = incoming[1];
        io(!pipe2(outgoing, O_CLOEXEC));
        Fd out(outgoing[1]);
        rx.fd = outgoing[0];
        pid_t parent = getpid();
        pid = fork();
        io(pid >= 0);
        if (pid == 0) {
            if (prctl(PR_SET_PDEATHSIG, SIGKILL) || getppid() != parent)
                _exit(127);
            alarm(16);
            if (dup2(in.fd, STDIN_FILENO) < 0 || dup2(out.fd, STDOUT_FILENO) < 0)
                _exit(127);
            int null = open("/dev/null", O_WRONLY);
            if (null < 0 || dup2(null, STDERR_FILENO) < 0)
                _exit(127);
            const char *program = R"PY(import sys
src=sys.stdin.buffer
while True:
    line=src.readline()
    if not line: break
    data=src.read(int(line))
    try:
        compile(data.decode("utf-8"),"<workspace>","exec",dont_inherit=True)
        ok="1"
    except (SyntaxError, ValueError, TypeError, RecursionError, OverflowError):
        ok="0"
    sys.stdout.write(ok)
    sys.stdout.flush()
)PY";
            for (auto path : {"/usr/local/bin/python3", "/usr/bin/python3"})
                execl(path, path, "-I", "-S", "-B", "-c", program, static_cast<char *>(nullptr));
            _exit(127);
        }
    }

  public:
    bool valid(const string &source) {
        if (pid < 0)
            start();
        string frame = to_string(source.size()) + "\n" + source;
        for (size_t pos = 0; pos < frame.size();) {
            ssize_t n = write(tx.fd, frame.data() + pos, frame.size() - pos);
            if (n < 0 && errno == EINTR)
                continue;
            io(n > 0);
            pos += n;
        }
        char status = 0;
        ssize_t n;
        do {
            n = ::read(rx.fd, &status, 1);
        } while (n < 0 && errno == EINTR);
        io(n == 1);
        return status == '1';
    }
    ~Syntax() {
        if (pid > 0) {
            close(tx.fd);
            tx.fd = -1;
            while (waitpid(pid, nullptr, 0) < 0 && errno == EINTR) {
            }
        }
    }
};

inline string check_files(const Workspace &ws, const Args &args) {
    require(args.size() <= 1, "用法 check [文件]");
    auto supported = [](const string &s) {
        return ends(s, ".py") || ends(s, ".csv") || ends(s, ".json");
    };
    Args names = args;
    if (names.empty())
        for (auto &[name, size] : ws.entries())
            if (supported(name))
                names.push_back(name);
    require(!names.empty() && supported(names[0]), "请提供 .py、.json 或 .csv 文件");
    Syntax checker;
    int failed = 0;
    string report;
    for (const auto &name : names) {
        try {
            auto data = ws.read(name);
            if (ends(name, ".py"))
                require(checker.valid(data));
            else if (ends(name, ".json"))
                inspect_json(data, false);
            else
                inspect_csv(data);
            report += "\n通过  " + name;
        } catch (const Error &) {
            ++failed;
            report += "\n失败  " + name + " 格式有误或文件不可读";
        }
    }
    report = "检查 " + to_string(names.size()) + " 项 · " + to_string(failed) + " 项失败" + report;
    require(!failed, report);
    return report;
}
} // namespace term
