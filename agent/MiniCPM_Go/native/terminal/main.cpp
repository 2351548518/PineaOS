// One unprivileged job per process. No unrestricted command string crosses exec.
#include "formats.hpp"
#include "arithmetic.hpp"
#include <sqlite3.h>

namespace term {
static constexpr char help[] = R"(本机终端 · 当前工作区
ls / du / pwd / date / uptime / df / free
sample 5    每秒记录一次板况，最多 12 次
cat 文件    head -n 8 文件    tail 文件
wc [-l|-c|-m] 文件    sha256 文件
grep 关键词 [文件]    sort 文件    uniq 文件
json 文件    csv 文件    check [文件]
run demo.py    calc (24+8)*3
cat 日志.log | grep 失败 | wc -l
空格文件名加引号。仅支持上述本机命令。)";

struct Statement {
    sqlite3_stmt *p = nullptr;
    Statement(sqlite3 *db, const char *sql, const Args &params) {
        if (sqlite3_prepare_v2(db, sql, -1, &p, nullptr) != SQLITE_OK)
            throw runtime_error("prepare");
        int i = 1;
        for (auto &s : params) {
            if (sqlite3_bind_text(p, i++, s.c_str(), int(s.size()), SQLITE_TRANSIENT) != SQLITE_OK) {
                sqlite3_finalize(p);
                throw runtime_error("bind");
            }
        }
    }
    ~Statement() {
        sqlite3_finalize(p);
    }
    bool row() {
        int rc = sqlite3_step(p);
        if (rc != SQLITE_DONE && rc != SQLITE_ROW)
            throw runtime_error("step");
        return rc == SQLITE_ROW;
    }
    string column(int i) {
        auto s = sqlite3_column_text(p, i);
        return s ? string(reinterpret_cast<const char *>(s), sqlite3_column_bytes(p, i)) : "";
    }
};
struct Job {
    sqlite3 *db = nullptr;
    string id, sid, cmd;
    explicit Job(string job) : id(move(job)) {
        int flags = SQLITE_OPEN_READWRITE | SQLITE_OPEN_NOMUTEX;
#ifdef SQLITE_OPEN_NOFOLLOW
        flags |= SQLITE_OPEN_NOFOLLOW;
#endif
        if (sqlite3_open_v2("go.db", &db, flags, nullptr) != SQLITE_OK) {
            sqlite3_close(db);
            throw runtime_error("db");
        }
        sqlite3_busy_timeout(db, 4000);
        sqlite3_limit(db, SQLITE_LIMIT_LENGTH, 1 << 20);
    }
    ~Job() {
        sqlite3_close(db);
    }
    bool write(const char *sql, const Args &params = {}) {
        Statement stmt(db, sql, params);
        stmt.row();
        return sqlite3_changes(db) == 1;
    }
    bool load() {
        write("PRAGMA trusted_schema=OFF");
        write("PRAGMA cache_size=-512");
        Statement stmt(
            db, "SELECT sid,text FROM jobs WHERE id=? AND state='running' AND kind='terminal'", {id});
        if (!stmt.row())
            return false;
        sid = stmt.column(0);
        cmd = stmt.column(1);
        return true;
    }
    bool progress(const string &output) {
        return write(
            "UPDATE jobs SET output=? WHERE id=? AND sid=? AND kind='terminal' AND state='running'",
            {bounded(output), id, sid});
    }
    void finish(bool ok, const string &output) {
        write("BEGIN IMMEDIATE");
        if (write(
                "UPDATE jobs SET output=?,state=? WHERE id=? AND sid=? AND kind='terminal' AND state='running'",
                {bounded(output), ok ? "done" : "failed", id, sid})) {
            string summary = "终端 #" + id + (ok ? " 完成" : " 失败") + "，可在终端查看输出";
            write("INSERT INTO events(sid,kind,text,ts) VALUES(?,?,?,?)",
                  {sid, ok ? "result" : "error", summary, to_string(time(nullptr))});
        }
        write("COMMIT");
    }
};

static string clock_text(const char *format) {
    auto now = time(nullptr);
    struct tm local{};
    char output[96];
    io(localtime_r(&now, &local) && strftime(output, sizeof(output), format, &local));
    return output;
}
static string snapshot() {
    ifstream mem("/proc/meminfo"), load("/proc/loadavg");
    string key, avg;
    unsigned long long kib = 0;
    bool found = false;
    while (mem >> key) {
        if (key == "MemAvailable:") {
            found = bool(mem >> kib);
            break;
        }
        mem.ignore(2048, '\n');
    }
    io(found && bool(load >> avg));
    return clock_text("%H:%M:%S") + "  可用 " + to_string(kib / 1024) + " MiB  负载 " + avg;
}
static string stage(const Workspace &ws, Args args, const optional<string> &input, Job &job) {
    auto cmd = args.front();
    args.erase(args.begin());
    if (!input) {
        if (cmd == "help" || cmd == "ls" || cmd == "du" || cmd == "pwd" || cmd == "date" ||
            cmd == "free" || cmd == "uptime" || cmd == "df") {
            require(args.empty(), cmd + " 无需参数");
            if (cmd == "help")
                return help;
            if (cmd == "pwd")
                return "工作区 /" + ws.sid;
            if (cmd == "date")
                return clock_text("%Y-%m-%d %H:%M:%S %Z");
            if (cmd == "free")
                return snapshot();
            if (cmd == "uptime") {
                double t = 0;
                io(bool(ifstream("/proc/uptime") >> t));
                auto x = uint64_t(t);
                return to_string(x / 86400) + " 天 " + to_string(x / 3600 % 24) + " 小时 " +
                       to_string(x / 60 % 60) + " 分";
            }
            if (cmd == "df") {
                struct statvfs s{};
                io(statvfs(".", &s) == 0);
                double unit = s.f_frsize / 1073741824.0;
                ostringstream out;
                out << fixed << setprecision(2) << "存储可用 " << s.f_bavail * unit << " / "
                    << s.f_blocks * unit << " GiB";
                return out.str();
            }
            Args report;
            uint64_t bytes = 0;
            for (auto &[name, size] : ws.entries()) {
                report.push_back(name + "  " + to_string(size) + " B");
                bytes += size;
            }
            if (cmd == "du")
                return to_string(report.size()) + " 个文件 · " + to_string(bytes) + " B";
            return report.empty() ? "工作区为空" : join(report);
        }
        if (cmd == "sample") {
            require(args.empty() || (args.size() == 1 && digits(args[0])), "用法 sample [1 到 12]");
            int count = args.empty() ? 5 : stoi(args[0]);
            require(count >= 1 && count <= 12, "采样次数应为 1 到 12");
            string result;
            for (int i = 0; i < count; ++i) {
                if (i) {
                    sleep(1);
                    result += '\n';
                }
                result += snapshot();
                if (!job.progress(result))
                    return "";
            }
            return result;
        }
        if (cmd == "check")
            return check_files(ws, args);
        if (cmd == "calc")
            return Arithmetic().run(join(args, " "), true);
        if (cmd == "run") {
            require(args.size() == 1 && ends(args[0], ".py"), "用法 run 算术脚本.py");
            return Arithmetic().run(ws.read(args[0]), false);
        }
    }
    if (cmd == "grep") {
        require(args.size() >= 1 && args.size() <= (input ? 1u : 2u) && !args[0].empty(),
                "用法 grep 关键词 [文件]");
        string result;
        size_t matches = 0, length = 0;
        auto search = [&](const string &name, const string &data) {
            size_t number = 0;
            for (auto &s : lines(data)) {
                ++number;
                if (s.find(args[0]) == string::npos)
                    continue;
                string hit = name.empty() ? s : name + ":" + to_string(number) + " " + s;
                length += characters(hit) + 1;
                require(length <= pipe_limit, "搜索结果过多，请缩小范围");
                if (matches++)
                    result += '\n';
                result += hit;
            }
        };
        if (input)
            search("", *input);
        else if (args.size() == 2)
            search(args[1], ws.read(args[1]));
        else
            for (auto &[name, size] : ws.entries())
                if (size <= off_t(file_limit))
                    search(name, ws.read(name));
        return result;
    }
    require(cmd == "cat" || cmd == "wc" || cmd == "sort" || cmd == "uniq" || cmd == "head" ||
                cmd == "tail" || cmd == "sha256" || cmd == "json" || cmd == "csv",
            "命令不可用，输入 help 查看支持的操作");
    string data;
    if (input)
        data = *input;
    else {
        require(!args.empty(), "需要文件名");
        data = ws.read(args.back());
        args.pop_back();
    }
    if (cmd == "head" || cmd == "tail") {
        require(args.empty() || (args.size() == 2 && args[0] == "-n" && digits(args[1])),
                "请使用 -n 指定行数");
        int n = args.empty() ? 10 : stoi(args[1]);
        require(n > 0 && n <= 1000, "行数范围为 1 到 1000");
        auto rows = lines(data);
        if (rows.size() > size_t(n)) {
            if (cmd == "head")
                rows.resize(n);
            else
                rows.erase(rows.begin(), rows.end() - n);
        }
        return join(rows);
    }
    if (cmd == "wc") {
        auto l = to_string(lines(data).size()), m = to_string(characters(data)),
             b = to_string(data.size());
        if (args.empty())
            return l + " 行 · " + m + " 字符 · " + b + " 字节";
        require(args.size() == 1 && (args[0] == "-l" || args[0] == "-m" || args[0] == "-c"),
                "用法 wc [-l|-m|-c] 文件名");
        return args[0] == "-l" ? l : args[0] == "-m" ? m : b;
    }
    require(args.empty(), "多余的参数，文件名含空格时请加引号");
    if (cmd == "cat")
        return data;
    if (cmd == "sha256")
        return digest(data);
    if (cmd == "json")
        return inspect_json(data);
    if (cmd == "csv")
        return inspect_csv(data);
    auto rows = lines(data);
    if (cmd == "sort")
        sort(rows.begin(), rows.end());
    else
        rows.erase(unique(rows.begin(), rows.end()), rows.end());
    return join(rows);
}
static void execute(Job &job) {
    if (!job.load() || !job.progress(""))
        return;
    string output;
    bool ok = false;
    try {
        Workspace workspace(job.sid);
        optional<string> pipe;
        for (auto &args : tokenize(job.cmd)) {
            pipe = stage(workspace, move(args), pipe, job);
            require(characters(*pipe) <= pipe_limit, "中间结果过长，请缩小输入");
        }
        output = move(*pipe);
        while (!output.empty() && output.back() == '\n')
            output.pop_back();
        if (output.empty())
            output = "无输出";
        ok = true;
    } catch (const Error &e) {
        output = e.message;
    } catch (const invalid_argument &) {
        output = "参数错误，请检查命令和输入";
    } catch (const out_of_range &) {
        output = "数值超出范围";
    }
    job.finish(ok, output);
}
} // namespace term

int main(int argc, char **argv) {
    if (argc != 2 || !term::digits(argv[1]) || std::strlen(argv[1]) > 19 || argv[1][0] == '0')
        return 64;
    signal(SIGPIPE, SIG_IGN);
    umask(0077);
    alarm(35);
    try {
        term::Job job(argv[1]);
        term::execute(job);
        return 0;
    } catch (...) {
        return 70;
    }
}
