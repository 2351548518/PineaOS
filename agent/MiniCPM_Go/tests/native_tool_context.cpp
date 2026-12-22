// Standalone Linux test. Run as root; the assertions run unprivileged in a
// disposable filesystem with synthetic snapshots and synthetic bundled skills.
// g++ -std=c++17 -O2 -I native/agent tests/native_tool_context.cpp -lcjson -o /tmp/native_context48
#include "../native/agent/context/context.hpp"
#include <cstdio>
#include <cstdlib>
#include <ctime>
#include <grp.h>
#include <sys/wait.h>

namespace {
using std::string;
constexpr uid_t worker = 65534;
constexpr gid_t group_id = 65534;
const string command = "/demo hello";
const string token(32, 'a');
const string request = command + "\n#skill:" + token;

void require(bool ok, const string &label) {
    if (!ok)
        throw std::runtime_error(label);
}
void sys(bool ok, const string &op) {
    if (!ok)
        throw std::runtime_error(op + ": " + std::strerror(errno));
}

// The outer 0700 directory is never accessible to another unprivileged
// process. Delete only the explicit files and directories we created.
struct Fixture {
    string root;
    std::vector<string> paths, dirs;

    Fixture() {
        char tmp[] = "/tmp/go-context48-XXXXXX";
        sys(::mkdtemp(tmp) != nullptr, "mkdtemp");
        dirs.emplace_back(tmp);
        root = string(tmp) + "/root";
    }
    Fixture(const Fixture &) = delete;
    ~Fixture() {
        for (const auto &p : paths)
            ::unlink(p.c_str());
        for (auto it = dirs.rbegin(); it != dirs.rend(); ++it)
            ::rmdir(it->c_str());
    }
    void mkdir(const string &p, mode_t mode = 0755) {
        auto path = root + p;
        sys(::mkdir(path.c_str(), 0700) == 0, "mkdir");
        dirs.push_back(path);
        sys(::chown(path.c_str(), 0, group_id) == 0 && ::chmod(path.c_str(), mode) == 0,
            "directory permissions");
    }
    void file(const string &p, const string &data, mode_t mode = 0640, uid_t owner = 0) {
        auto path = root + p;
        int fd = ::open(path.c_str(), O_WRONLY | O_CLOEXEC | O_CREAT | O_EXCL, 0600);
        sys(fd >= 0, "fixture open");
        paths.push_back(path);
        size_t written = 0;
        while (written < data.size()) {
            auto n = ::write(fd, data.data() + written, data.size() - written);
            if (n < 0 && errno == EINTR)
                continue;
            sys(n > 0, "fixture write");
            written += static_cast<size_t>(n);
        }
        sys(!::fchown(fd, owner, group_id) && !::fchmod(fd, mode) && !::close(fd),
            "fixture permissions");
    }
    void prepare() {
        mkdir("");
        mkdir("/work", 0770);
        const string base = "/opt/pineacam/minicpm-go/skills";
        mkdir("/opt");
        mkdir("/opt/pineacam");
        mkdir("/opt/pineacam/minicpm-go");
        mkdir(base);
        for (string name : {"board-status", "workspace", "screen"}) {
            mkdir(base + "/" + name);
            file(base + "/" + name + "/SKILL.md",
                 "---\nname: " + name + "\ndescription: synthetic\n---\nbody " + name + "\n", 0644);
        }

        const string mem =
            R"({"enabled":true,"items":{"10":"last","2":"old","1":"oldest","3":"三","4":"四","5":"五","6":"六","7":"七","8":"八","9":"九"}})";
        file("/work/memory-shared-1.json", mem);
        file("/work/memory-shared-2.json", R"({"enabled":false,"items":{"5":"hidden"}})");
        file("/work/memory-shared-3.json", mem, 0644);
        file("/work/memory-shared-4.json", mem, 0640, worker);
        file("/work/memory-shared-5.json", mem);
        auto other = root + "/work/memory-shared-6.json";
        sys(!::link((root + "/work/memory-shared-5.json").c_str(), other.c_str()), "hardlink");
        paths.push_back(other);
        other = root + "/work/memory-shared-7.json";
        sys(!::symlink("memory-shared-1.json", other.c_str()), "symlink");
        paths.push_back(other);

        string body;
        for (int i = 0; i < 2199; ++i)
            body += "喵";
        file("/work/skills-shared-1.json",
             R"({"enabled":true,"items":{"demo":["synthetic",")" + body + R"(😄末页"]}})");
        file("/work/skills-shared-2.json", R"({"enabled":false,"items":{"demo":["hidden","hidden"]}})");
        for (string sid : {"1", "2", "3", "4", "5", "6", "7"}) {
            auto expires = std::time(nullptr) + (sid == "3" ? -30 : 150);
            file("/work/.guide-" + sid + "-" + token + ".json",
                 R"({"command":"/demo hello","guide":"synthetic guide","expires":)" +
                     std::to_string(expires) + "}",
                 sid == "5" ? 0644 : 0640, sid == "6" ? worker : 0);
        }
    }
};

using Json = std::unique_ptr<cJSON, decltype(&cJSON_Delete)>;
Json parse(const string &s) {
    Json result(cJSON_ParseWithOpts(s.c_str(), nullptr, 1), cJSON_Delete);
    require(result != nullptr, "invalid JSON result");
    return result;
}
Json invoke(const string &sid, const string &tool, const string &args) {
    return parse(goctx::invoke(sid, tool, parse(args).get()));
}
const cJSON *field(const Json &o, const char *key) {
    return cJSON_GetObjectItemCaseSensitive(o.get(), key);
}
string text(const cJSON *v) {
    require(cJSON_IsString(v) && v->valuestring, "expected JSON string");
    return v->valuestring;
}
bool blocked(const string &sid, const string &req = request) {
    try {
        (void)goctx::consume(sid, req);
    } catch (const std::invalid_argument &) {
        return true;
    }
    return false;
}
int wait_status(pid_t pid) {
    int status = 0;
    pid_t result;
    do {
        result = ::waitpid(pid, &status, 0);
    } while (result < 0 && errno == EINTR);
    sys(result == pid, "waitpid");
    require(WIFEXITED(status), "child terminated by signal");
    return WEXITSTATUS(status);
}

void checks() {
    const string prompt = goctx::memory("1");
    const auto nl = prompt.find('\n');
    require(nl != string::npos &&
                prompt.substr(nl + 1) == R"(["三","四","五","六","七","八","九","last"])",
            "latest eight memories in numeric order");
    auto list = invoke("1", "go_memory", R"({"op":"list"})");
    require(cJSON_GetArraySize(field(list, "memories")) == 10, "memory list");
    auto memory = invoke("1", "go_memory", R"({"op":"get","id":3})");
    require(text(field(memory, "text")) == "三", "shared memory by id");
    for (string sid : {"2", "3", "4", "5", "6", "7", "8", "../1"}) {
        require(goctx::memory(sid).empty(), "memory ACL " + sid);
        require(field(invoke(sid, "go_memory", R"({"op":"get","id":5})"), "error"),
                "memory lookup ACL " + sid);
    }
    auto skills = invoke("1", "go_skill", R"({"op":"list"})");
    require(cJSON_GetArraySize(field(skills, "skills")) == 4, "skill list");
    for (string name : {"board-status", "workspace", "screen"}) {
        auto page = invoke("1", "go_skill", R"({"op":"load","name":")" + name + R"("})");
        require(text(field(page, "text")) == "body " + name, "bundled skill " + name);
    }
    string expected;
    for (int i = 0; i < 2199; ++i)
        expected += "喵";
    auto page = invoke("1", "go_skill", R"({"op":"load","name":"demo"})");
    auto next = field(page, "next_offset");
    require(text(field(page, "text")) == expected + "😄" && cJSON_IsNumber(next) &&
                next->valueint == 2200,
            "UTF-8 first page");
    page = invoke("1", "go_skill", R"({"op":"load","name":"demo","offset":2200})");
    require(text(field(page, "text")) == "末页" && !field(page, "next_offset"), "UTF-8 final page");
    for (string offset : {"2202", "-1", "true", "0.5"}) {
        auto bad = invoke("1", "go_skill", R"({"op":"load","name":"demo","offset":)" + offset + "}");
        require(field(bad, "error"), "invalid offset " + offset);
    }
    auto hidden = invoke("2", "go_skill", R"({"op":"list"})");
    require(cJSON_GetArraySize(field(hidden, "skills")) == 0, "disabled skills");
    require(field(invoke("2", "go_skill", R"({"op":"load","name":"screen"})"), "error"),
            "disabled builtin");
    require(blocked("1", request + "0") && blocked("1", request.substr(0, request.size() - 1) + "/"),
            "invalid token format");
    auto body = parse(goctx::consume("1", request));
    require(text(field(body, "user")) == command && text(field(body, "guide")) == "synthetic guide",
            "guide content");
    require(::access((".guide-1-" + token + ".json").c_str(), F_OK) < 0 && errno == ENOENT &&
                blocked("1"),
            "guide removed and replay rejected");
    require(blocked("2") && blocked("3"), "disabled or expired guide");
    require(blocked("4", "/demo other\n#skill:" + token) && blocked("4"), "guide command mismatch");
    require(blocked("5") && blocked("6"), "guide ACL");
    // Two processes must never both receive the same manual guide.
    pid_t other = ::fork();
    sys(other >= 0, "fork consumer");
    if (!other)
        ::_exit(blocked("7") ? 0 : 1);
    int wins = blocked("7") ? 0 : 1;
    int second = wait_status(other);
    require(wins + second == 1 && blocked("7"), "single winner across processes");
}
} // namespace

int main() {
    try {
        require(!::geteuid(), "run as root to construct test-only chroot");
        Fixture fixture;
        fixture.prepare();
        pid_t pid = ::fork();
        sys(pid >= 0, "fork worker");
        if (!pid) {
            try {
                sys(!::chroot(fixture.root.c_str()) && !::chdir("/work"), "test chroot");
                sys(!::setgroups(0, nullptr) && !::setgid(group_id) && !::setuid(worker),
                    "drop privileges");
                checks();
                ::_exit(0);
            } catch (const std::exception &e) {
                std::fprintf(stderr, "context48 worker: %s\n", e.what());
                ::_exit(2);
            }
        }
        if (wait_status(pid) != 0)
            return 1;
        std::puts(
            "OK context48: memory ACL, 3 bundled skills, UTF-8 pages, one-use guide, duplicate consumers");
        return 0;
    } catch (const std::exception &e) {
        std::fprintf(stderr, "context48: %s\n", e.what());
        return 1;
    }
}
