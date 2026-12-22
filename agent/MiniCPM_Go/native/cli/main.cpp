// g++ -std=c++17 -Os native/cli/main.cpp -o goctl -lcurl -lcjson
// Invoked directly by the local account over SSH. No shell and no setuid.
#include <cjson/cJSON.h>
#include <curl/curl.h>
#include <algorithm>
#include <array>
#include <cerrno>
#include <chrono>
#include <csignal>
#include <cstdlib>
#include <cstring>
#include <fcntl.h>
#include <iostream>
#include <memory>
#include <poll.h>
#include <pwd.h>
#include <stdexcept>
#include <string>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

namespace {
using namespace std;
using Json = unique_ptr<cJSON, decltype(&cJSON_Delete)>;
struct Fd {
    int fd;
    explicit Fd(int v) : fd(v) {}
    Fd(const Fd &) = delete;
    ~Fd() {
        if (fd >= 0)
            close(fd);
    }
};
struct Usage {};
void require(bool b, const char *msg) {
    if (!b)
        throw runtime_error(msg);
}
Json json(cJSON *p) {
    if (!p)
        throw bad_alloc();
    return Json(p, cJSON_Delete);
}
Json object() {
    return json(cJSON_CreateObject());
}
void put(cJSON *j, const char *key, const string &value) {
    if (!cJSON_AddStringToObject(j, key, value.c_str()))
        throw bad_alloc();
}
void put(cJSON *j, const char *key, Json value) {
    if (!cJSON_AddItemToObject(j, key, value.get()))
        throw bad_alloc();
    value.release();
}
string encode(cJSON *j) {
    unique_ptr<char, decltype(&cJSON_free)> s(cJSON_PrintUnformatted(j), cJSON_free);
    if (!s)
        throw bad_alloc();
    return s.get();
}
string field(cJSON *j, const char *key) {
    auto *x = cJSON_GetObjectItemCaseSensitive(j, key);
    return cJSON_IsString(x) && x->valuestring ? x->valuestring : "";
}
bool decimal(const string &v, size_t limit = 9) {
    return !v.empty() && v.size() <= limit && v.find_first_not_of("0123456789") == string::npos;
}
string usage() {
    return "goctl status | run '步骤' | ask '任务' | log [ID] | reply ID '回答' | "
           "job ID | cancel ID | terminal 'calc 3*4' | journal";
}

struct Request {
    string endpoint;
    const char *const *keys = nullptr;
    Json data = object();
};
constexpr const char *info_keys[] = {"available_mib", "total_mib", "disk_free_mib",
                                     "uptime_s",      "time",      nullptr};
constexpr const char *job_keys[] = {"id", "sid", "kind", "state", "output", nullptr};
constexpr const char *submit_keys[] = {"id", "state", "message", nullptr};
constexpr const char *log_keys[] = {"steps", nullptr};
Request parse(int argc, char **argv) {
    Request req;
    string verb = argv[1];
    auto id = [&]() {
        if (argc < 3 || !decimal(argv[2]) || argv[2][0] == '0')
            throw Usage{};
        put(req.data.get(), "id", argv[2]);
    };
    auto text = [&](int from, size_t limit) {
        string value;
        for (int i = from; i < argc; ++i) {
            if (i != from)
                value += ' ';
            value += argv[i];
            if (value.size() > limit)
                throw Usage{};
        }
        if (value.find_first_not_of(" \t\r\n") == string::npos)
            throw Usage{};
        put(req.data.get(), "text", value);
    };
    req.keys = submit_keys;
    if (verb == "status" && argc == 2) {
        req.endpoint = "info";
        req.keys = info_keys;
    } else if (verb == "run" || verb == "ask") {
        req.endpoint = "agent";
        put(req.data.get(), "op", verb == "run" ? "local" : "ask");
        text(2, 12000);
    } else if (verb == "log" && argc <= 3) {
        req.endpoint = "agent";
        put(req.data.get(), "op", "log");
        req.keys = log_keys;
        if (argc == 3)
            id();
    } else if (verb == "reply") {
        req.endpoint = "agent";
        put(req.data.get(), "op", "reply");
        id();
        text(3, 1000);
    } else if ((verb == "job" || verb == "cancel") && argc == 3) {
        req.endpoint = "tasks";
        id();
        put(req.data.get(), "op", verb == "job" ? "get" : "cancel");
        if (verb == "job")
            req.keys = job_keys;
    } else if (verb == "terminal") {
        req.endpoint = "tasks";
        put(req.data.get(), "op", "add");
        put(req.data.get(), "kind", "terminal");
        text(2, 768);
    } else
        throw Usage{};
    return req;
}

string credential() {
    constexpr char denied[] = "无法读取本机服务凭据，请检查访问权限";
    Fd dir(open("/var/lib/minicpm-go", O_RDONLY | O_NOFOLLOW | O_DIRECTORY | O_CLOEXEC));
    struct stat parent{}, file{};
    require(dir.fd >= 0 && fstat(dir.fd, &parent) == 0 && !(parent.st_mode & 0077), denied);
    auto *account = getpwnam("minicpm-go");
    require(account && (parent.st_uid == 0 || parent.st_uid == account->pw_uid), denied);
    Fd in(openat(dir.fd, "admin.token", O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK));
    require(in.fd >= 0 && fstat(in.fd, &file) == 0 && S_ISREG(file.st_mode) && file.st_nlink == 1 &&
                (file.st_uid == 0 || file.st_uid == account->pw_uid) && !(file.st_mode & 0077) &&
                file.st_size >= 32 && file.st_size <= 130,
            denied);
    string value(size_t(file.st_size), '\0');
    for (size_t offset = 0; offset < value.size();) {
        auto n = read(in.fd, value.data() + offset, value.size() - offset);
        if (n < 0 && errno == EINTR)
            continue;
        require(n > 0, denied);
        offset += size_t(n);
    }
    while (!value.empty() && (value.back() == '\r' || value.back() == '\n'))
        value.pop_back();
    require(value.size() >= 32 && value.size() <= 128 &&
                value.find_first_not_of(
                    "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ-_.") ==
                    string::npos,
            denied);
    return value;
}

size_t collect(char *data, size_t width, size_t count, void *arg) noexcept {
    auto &s = *static_cast<string *>(arg);
    if (!width || count > (131072 - s.size()) / width)
        return 0;
    try {
        s.append(data, count * width);
    } catch (...) {
        return 0;
    }
    return count * width;
}
int post(const Request &req) {
    const auto payload = encode(req.data.get());
    auto secret = credential();
    require(payload.find(secret) == string::npos, "拒绝包含服务凭据的输入");
    const auto url = "http://127.0.0.1:18766/v1/" + req.endpoint;
    require(curl_global_init(CURL_GLOBAL_DEFAULT) == CURLE_OK, "无法初始化本机连接");
    struct Cleanup {
        ~Cleanup() {
            curl_global_cleanup();
        }
    } cleanup;
    unique_ptr<curl_slist, decltype(&curl_slist_free_all)> headers(nullptr, curl_slist_free_all);
    auto header = [&](const string &line) {
        auto *updated = curl_slist_append(headers.get(), line.c_str());
        if (!updated)
            throw bad_alloc();
        headers.release();
        headers.reset(updated);
    };
    header("Content-Type: application/json");
    header("Expect:");
    header("X-Go-Token: " + secret);
    string response;
    unique_ptr<CURL, decltype(&curl_easy_cleanup)> client(curl_easy_init(), curl_easy_cleanup);
    require(bool(client), "本机连接初始化失败");
    auto set = [&](CURLoption opt, auto value) {
        require(curl_easy_setopt(client.get(), opt, value) == CURLE_OK, "本机连接参数错误");
    };
    set(CURLOPT_URL, url.c_str());
    set(CURLOPT_PROXY, "");
    set(CURLOPT_NOPROXY, "*");
    set(CURLOPT_FOLLOWLOCATION, 0L);
    set(CURLOPT_MAXREDIRS, 0L);
#if LIBCURL_VERSION_NUM >= 0x075500
    set(CURLOPT_PROTOCOLS_STR, "http");
#else
    set(CURLOPT_PROTOCOLS, long(CURLPROTO_HTTP));
#endif
    set(CURLOPT_NETRC, long(CURL_NETRC_IGNORED));
    set(CURLOPT_NOSIGNAL, 1L);
    set(CURLOPT_CONNECTTIMEOUT_MS, 1200L);
    set(CURLOPT_TIMEOUT_MS, 6500L);
    set(CURLOPT_HTTPHEADER, headers.get());
    set(CURLOPT_POSTFIELDS, payload.c_str());
    set(CURLOPT_POSTFIELDSIZE, long(payload.size()));
    set(CURLOPT_WRITEFUNCTION, &collect);
    set(CURLOPT_WRITEDATA, &response);
    require(curl_easy_perform(client.get()) == CURLE_OK,
            "本机服务无响应，操作结果未知。请先检查任务记录");
    long status = 0;
    require(curl_easy_getinfo(client.get(), CURLINFO_RESPONSE_CODE, &status) == CURLE_OK &&
                (status == 200 || status == 400),
            "本机服务拒绝请求");
    require(response.find('\0') == string::npos, "本机响应无效");
    Json result(cJSON_ParseWithOpts(response.c_str(), nullptr, 1), cJSON_Delete);
    require(cJSON_IsObject(result.get()), "本机响应格式无效");
    auto filtered = object();
    bool failed = status != 200 || cJSON_GetObjectItemCaseSensitive(result.get(), "error");
    if (failed) {
        auto error = field(result.get(), "error");
        put(filtered.get(), "error", error.empty() ? "请求未完成" : error);
    } else
        for (auto p = req.keys; *p; ++p) {
            auto *item = cJSON_GetObjectItemCaseSensitive(result.get(), *p);
            if (!item)
                continue;
            if (!strcmp(*p, "steps")) {
                require(cJSON_IsArray(item), "步骤格式无效");
                auto steps = json(cJSON_CreateArray());
                cJSON *row = nullptr;
                cJSON_ArrayForEach(row, item) {
                    auto step = object();
                    for (auto key : {"job", "seq", "ord", "tool", "state", "elapsed", "ts"})
                        put(step.get(), key, field(row, key));
                    if (!cJSON_AddItemToArray(steps.get(), step.get()))
                        throw bad_alloc();
                    step.release();
                }
                put(filtered.get(), "steps", move(steps));
            } else if (cJSON_IsString(item) || cJSON_IsNumber(item)) {
                put(filtered.get(), *p, json(cJSON_Duplicate(item, 0)));
            }
        }
    require(filtered->child != nullptr, "服务未返回预期字段");
    string output = encode(filtered.get());
    require(output.find(secret) == string::npos, "响应含服务凭据，已阻止输出");
    (failed ? cerr : cout) << output << '\n';
    return failed ? 1 : 0;
}

struct JournalSummary {
    const char *unit;
    int records = 0, errors = 0;
    uint64_t first = 0, last = 0;
    void add(cJSON *entry) {
        auto source = field(entry, "_SYSTEMD_UNIT");
        // PID 1 records start/stop failures on behalf of services.
        if (source != unit &&
            !((source == "init.scope" || source.empty()) && field(entry, "UNIT") == unit))
            return;
        ++records;
        auto priority = field(entry, "PRIORITY");
        if (decimal(priority, 1) && priority[0] <= '3')
            ++errors;
        auto ts = field(entry, "__REALTIME_TIMESTAMP");
        if (decimal(ts, 18)) {
            auto time = strtoull(ts.c_str(), nullptr, 10);
            if (!first || time < first)
                first = time;
            if (time > last)
                last = time;
        }
    }
    Json report() const {
        auto item = object();
        cJSON_AddNumberToObject(item.get(), "records", records);
        cJSON_AddNumberToObject(item.get(), "errors", errors);
        put(item.get(), "first_us", first ? to_string(first) : "");
        put(item.get(), "last_us", last ? to_string(last) : "");
        return item;
    }
};
struct Child {
    pid_t pid;
    ~Child() {
        if (pid > 0) {
            kill(pid, SIGKILL);
            while (waitpid(pid, nullptr, 0) < 0 && errno == EINTR) {
            }
        }
    }
};
int journal() {
    constexpr char failure[] = "读取服务摘要失败或超时";
    int ends[2];
    require(pipe2(ends, O_CLOEXEC) == 0, failure);
    Fd input(ends[0]), output(ends[1]);
    auto pid = fork();
    require(pid >= 0, failure);
    if (pid == 0) {
        alarm(4);
        int null = open("/dev/null", O_RDWR);
        if (null < 0 || dup2(output.fd, STDOUT_FILENO) < 0 || dup2(null, STDERR_FILENO) < 0 ||
            dup2(null, STDIN_FILENO) < 0 || clearenv() != 0)
            _exit(127);
        const char *argv[] = {"/usr/bin/journalctl",
                              "-u",
                              "minicpm-go.service",
                              "-u",
                              "pineadesk.service",
                              "-b",
                              "-n",
                              "120",
                              "-o",
                              "json",
                              "--output-fields=PRIORITY,_SYSTEMD_UNIT,UNIT",
                              "--no-pager",
                              nullptr};
        execv(argv[0], const_cast<char *const *>(argv));
        _exit(127);
    }
    Child child{pid};
    close(output.fd);
    output.fd = -1;
    array<JournalSummary, 2> summaries{{{"minicpm-go.service"}, {"pineadesk.service"}}};
    unsigned records = 0;
    auto consume = [&](const string &line) {
        if (line.empty())
            return;
        require(++records <= 120 && line.size() <= 16384, failure);
        Json entry(cJSON_ParseWithOpts(line.c_str(), nullptr, 1), cJSON_Delete);
        require(cJSON_IsObject(entry.get()), failure);
        for (auto &summary : summaries)
            summary.add(entry.get());
    };
    using namespace chrono;
    const auto deadline = steady_clock::now() + seconds(5);
    size_t bytes = 0;
    string pending;
    for (;;) {
        auto wait = duration_cast<milliseconds>(deadline - steady_clock::now()).count();
        require(wait > 0, failure);
        pollfd p{input.fd, POLLIN, 0};
        int rc = poll(&p, 1, int(wait));
        if (rc < 0 && errno == EINTR)
            continue;
        require(rc > 0 && !(p.revents & (POLLERR | POLLNVAL)), failure);
        char buf[4096];
        auto n = read(input.fd, buf, sizeof(buf));
        if (n < 0 && errno == EINTR)
            continue;
        require(n >= 0, failure);
        if (!n)
            break;
        bytes += size_t(n);
        require(bytes <= 512 * 1024, failure);
        pending.append(buf, size_t(n));
        size_t end;
        while ((end = pending.find('\n')) != string::npos) {
            consume(pending.substr(0, end));
            pending.erase(0, end + 1);
        }
        require(pending.size() <= 16384, failure);
    }
    consume(pending);
    int status = 0;
    for (;;) {
        auto rc = waitpid(pid, &status, WNOHANG);
        if (rc == pid) {
            child.pid = -1;
            break;
        }
        if (rc < 0 && errno == EINTR)
            continue;
        require(rc == 0 && steady_clock::now() < deadline, failure);
        usleep(10000);
    }
    require(WIFEXITED(status) && WEXITSTATUS(status) == 0, failure);
    auto out = object();
    for (auto &summary : summaries)
        put(out.get(), summary.unit, summary.report());
    cout << encode(out.get()) << '\n';
    return 0;
}
} // namespace

int main(int argc, char **argv) {
    try {
        rlimit no_core{0, 0};
        require(setrlimit(RLIMIT_CORE, &no_core) == 0 && geteuid() == getuid() && getegid() == getgid(),
                "不支持提权运行");
        if (argc < 2)
            throw Usage{};
        if (argc == 2 && (!strcmp(argv[1], "help") || !strcmp(argv[1], "--help"))) {
            cout << usage() << '\n';
            return 0;
        }
        if (argc == 2 && !strcmp(argv[1], "journal"))
            return journal();
        return post(parse(argc, argv));
    } catch (const Usage &) {
        cerr << usage() << '\n';
        return 64;
    } catch (const runtime_error &e) {
        cerr << e.what() << '\n';
        return 1;
    } catch (...) {
        cerr << "操作失败，请检查本机服务\n";
        return 1;
    }
}
