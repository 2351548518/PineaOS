// g++ -std=c++17 -Os runner.cpp -o go-shell-runner -lcjson
// One systemd Accept=yes instance, dedicated uid, isolated root and private /work.
// Never run as the service account that owns MAP credentials or the job database.
#include <cjson/cJSON.h>
#include <algorithm>
#include <cerrno>
#include <chrono>
#include <cstddef>
#include <cstring>
#include <dirent.h>
#include <fcntl.h>
#include <linux/audit.h>
#include <linux/filter.h>
#include <linux/magic.h>
#include <linux/seccomp.h>
#include <map>
#include <memory>
#include <poll.h>
#include <signal.h>
#include <string>
#include <sys/prctl.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/vfs.h>
#include <sys/wait.h>
#include <unistd.h>
#include <vector>

namespace {
using namespace std;
using Clock = chrono::steady_clock;
using Json = unique_ptr<cJSON, decltype(&cJSON_Delete)>;
using Files = map<string, string>;
constexpr size_t RequestLimit = 128 * 1024, Total = 96 * 1024, FileLimit = 48000, MaxFiles = 48;
constexpr size_t StreamLimit = 16384;
constexpr int DirFlags = O_DIRECTORY | O_RDONLY | O_CLOEXEC | O_NOFOLLOW;
struct Failure {
    const char *message;
};
void check(bool ok, const char *why = "sandbox unavailable") {
    if (!ok)
        throw Failure{why};
}
struct Fd {
    int fd;
    explicit Fd(int n = -1) : fd(n) {}
    Fd(const Fd &) = delete;
    void reset() {
        if (fd >= 0)
            close(fd);
        fd = -1;
    }
    ~Fd() {
        reset();
    }
};
void sendAll(int fd, const string &s) {
    for (size_t i = 0; i < s.size();) {
        ssize_t n = write(fd, s.data() + i, s.size() - i);
        if (n < 0 && errno == EINTR)
            continue;
        check(n > 0, "write failed");
        i += size_t(n);
    }
}
// Width of one scalar, excluding NUL (not representable by cJSON).
size_t width(const string &s, size_t i) {
    unsigned char a = s[i];
    if (a < 128)
        return a ? 1 : 0;
    if (a < 194 || a > 244)
        return 0;
    size_t n = a < 224 ? 2 : a < 240 ? 3 : 4;
    if (i + n > s.size())
        return 0;
    unsigned char b = s[i + 1];
    if ((a == 224 && b < 160) || (a == 237 && b >= 160) || (a == 240 && b < 144) ||
        (a == 244 && b >= 144))
        return 0;
    for (size_t j = 1; j < n; ++j)
        if ((s[i + j] & 192) != 128)
            return 0;
    return n;
}
bool utf8(const string &s) {
    for (size_t i = 0; i < s.size();) {
        size_t n = width(s, i);
        if (!n)
            return false;
        i += n;
    }
    return true;
}
bool document(const string &s) {
    if (!utf8(s))
        return false;
    for (unsigned char c : s)
        if ((c < 32 && c != '\t' && c != '\n' && c != '\r') || c == 127)
            return false;
    return true;
}
void sanitize(string &s, bool &truncated) {
    for (size_t i = 0; i < s.size();) {
        size_t n = width(s, i);
        if (!n) {
            s[i++] = '?';
            truncated = true;
        } else
            i += n;
    }
}
bool nameOK(const string &name) {
    if (name.empty() || name.size() > 124 || name[0] == '.' || name[0] == '-' ||
        name.find("..") != string::npos)
        return false;
    string lower = name;
    for (char &c : lower) {
        if (c >= 'A' && c <= 'Z')
            c += 32;
        if (!(c >= 'a' && c <= 'z') && !(c >= '0' && c <= '9') && c != '_' && c != '-' && c != '.')
            return false;
    }
    for (auto reserved : {"agents.md", "claude.md", "skill.md", "memory.md"})
        if (lower == reserved)
            return false;
    for (auto secret : {"password", "passwd", "private_key", "secret", "api_key", "api-key", "apikey",
                        "credential", "token", "id_rsa"})
        if (lower.find(secret) != string::npos)
            return false;
    auto dot = lower.rfind('.');
    if (dot == string::npos)
        return false;
    auto suffix = lower.substr(dot);
    for (auto ext : {".py", ".sh", ".txt", ".md", ".csv", ".json", ".cpp", ".h", ".log"})
        if (suffix == ext)
            return true;
    return false;
}
struct Request {
    string command;
    Files files;
};
Request receive() {
    string raw;
    char buf[4096];
    while (true) {
        ssize_t n = read(0, buf, sizeof buf);
        if (n < 0 && errno == EINTR)
            continue;
        check(n >= 0, "read failed");
        if (!n)
            break;
        raw.append(buf, size_t(n));
        check(raw.size() <= RequestLimit, "request too large");
    }
    check(!raw.empty() && raw.find('\n') == raw.size() - 1 && utf8(raw), "invalid JSON line");
    // Reject embedded NULs, including in JSON keys, before cJSON can truncate them.
    for (size_t i = 0; i < raw.size(); ++i)
        if (raw[i] == '\\')
            check(raw.compare(++i, 5, "u0000") != 0, "NUL in request");
    Json doc(cJSON_ParseWithOpts(raw.c_str(), nullptr, 1), cJSON_Delete);
    check(cJSON_IsObject(doc.get()) && cJSON_GetArraySize(doc.get()) == 2, "invalid request");
    auto cmd = cJSON_GetObjectItemCaseSensitive(doc.get(), "command");
    auto files = cJSON_GetObjectItemCaseSensitive(doc.get(), "files");
    check(cJSON_IsString(cmd) && cJSON_IsObject(files), "expected command and files");
    Request r{cmd->valuestring, {}};
    check(r.command.find_first_not_of(" \r\t\n") != string::npos && r.command.size() < 131072,
          "invalid command");
    size_t total = 0;
    for (auto p = files->child; p; p = p->next) {
        check(cJSON_IsString(p) && p->string && nameOK(p->string) && r.files.size() < MaxFiles,
              "invalid input file");
        string body = p->valuestring;
        total += body.size();
        check(body.size() <= FileLimit && total <= Total && document(body), "invalid input content");
        check(r.files.emplace(p->string, move(body)).second, "duplicate input file");
    }
    return r;
}

void verifyRoot(int work) {
    struct stat marker{}, dir{}, cwd{};
    struct statfs fs{};
    char path[64];
    check(getuid() != 0 && getuid() == geteuid() && getgid() != 0 && getgid() == getegid());
    for (auto p : {"/proc/self", "/sys/kernel", "/dev/null", "/maixapp", "/var/lib/minicpm-go"})
        check(access(p, F_OK) < 0 && errno == ENOENT, "unexpected host mount");
    check(!lstat("/.minicpm-isolated", &marker) && S_ISREG(marker.st_mode) && !marker.st_uid &&
              marker.st_nlink == 1 && !(marker.st_mode & 0022),
          "invalid isolation marker");
    check(work >= 3 && getcwd(path, sizeof path) && !strcmp(path, "/work") && !fstat(work, &dir) &&
              !stat(".", &cwd) && dir.st_dev == cwd.st_dev && dir.st_ino == cwd.st_ino &&
              !fstatfs(work, &fs) && fs.f_type == TMPFS_MAGIC,
          "private tmpfs required");
    check(!prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) && !prctl(PR_SET_DUMPABLE, 0) &&
          !prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0));
}
template <class Visit> void entries(int root, Visit visit) {
    Fd copy(openat(root, ".", DirFlags));
    DIR *d = fdopendir(copy.fd);
    check(d != nullptr, "cannot open workspace");
    copy.fd = -1;
    struct End {
        void operator()(DIR *d) const {
            closedir(d);
        }
    };
    unique_ptr<DIR, End> closeDir(d);
    while (true) {
        errno = 0;
        auto entry = readdir(d);
        if (!entry) {
            check(errno == 0, "directory read failed");
            break;
        }
        string name = entry->d_name;
        if (name != "." && name != "..")
            visit(name);
    }
}
// Only invoked before forking or after every process has been reaped. Never
// traverse a symlink or a mount, including when a job renamed its outputs.
void clearCurrent(dev_t device, unsigned depth) {
    check(depth <= 256, "workspace too deep");
    // The service limits the tmpfs to 256 inodes and this process to 48 fds.
    // Close each directory stream before descending into its children.
    vector<string> names;
    entries(AT_FDCWD, [&](const string &name) { names.push_back(name); });
    for (auto &name : names) {
        struct stat st{};
        auto p = name.c_str();
        check(!lstat(p, &st) && st.st_dev == device);
        if (S_ISDIR(st.st_mode)) {
            if ((st.st_mode & 0700) != 0700)
                check(!chmod(p, 0700));
            Fd child(open(p, DirFlags));
            check(child.fd >= 0 && !fchdir(child.fd));
            child.reset();
            clearCurrent(device, depth + 1);
            check(!chdir("..") && !rmdir(p));
        } else
            check(!unlink(p));
    }
}
void restoreMode(int dir) {
    struct stat st{};
    check(!fstat(dir, &st));
    if (st.st_uid == geteuid() && (st.st_mode & 07777) != 0700)
        check(!fchmod(dir, 0700));
}
void clearWork(int dir) {
    struct stat root{};
    restoreMode(dir);
    check(!fstat(dir, &root) && !fchdir(dir));
    clearCurrent(root.st_dev, 0);
}
void materialize(int dir, const Files &files) {
    for (auto &[name, body] : files) {
        Fd f(openat(dir, name.c_str(), O_WRONLY | O_NOFOLLOW | O_CLOEXEC | O_CREAT | O_EXCL, 0600));
        check(f.fd >= 0, "file creation failed");
        sendAll(f.fd, body);
    }
}
Files snapshot(int dir, bool &truncated) {
    Files result;
    size_t total = 0;
    entries(dir, [&](const string &name) {
        struct stat st{};
        if (!nameOK(name) || result.size() >= MaxFiles ||
            fstatat(dir, name.c_str(), &st, AT_SYMLINK_NOFOLLOW) || !S_ISREG(st.st_mode) ||
            st.st_uid != geteuid() || st.st_nlink != 1 || st.st_size < 0 ||
            st.st_size > off_t(FileLimit) || total + size_t(st.st_size) > Total) {
            truncated = true;
            return;
        }
        Fd f(openat(dir, name.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK));
        struct stat now{};
        if (f.fd < 0 || fstat(f.fd, &now) || now.st_ino != st.st_ino || now.st_dev != st.st_dev ||
            now.st_size != st.st_size || now.st_nlink != 1) {
            truncated = true;
            return;
        }
        string body(size_t(st.st_size), '\0');
        for (size_t i = 0; i < body.size();) {
            ssize_t n = read(f.fd, &body[i], body.size() - i);
            if (n < 0 && errno == EINTR)
                continue;
            if (n <= 0) {
                truncated = true;
                return;
            }
            i += size_t(n);
        }
        if (!document(body)) {
            truncated = true;
            return;
        }
        total += body.size();
        result.emplace(name, move(body));
    });
    return result;
}

struct Pipe {
    Fd input, output;
    Pipe() {
        int f[2];
        check(pipe2(f, O_CLOEXEC) == 0);
        input.fd = f[0];
        output.fd = f[1];
    }
};
// Keep Bash descendants in the original group even if job control or setsid
// is requested. The service's outer systemd filter also applies to the child.
void childFilter() {
#define DENY(n) BPF_JUMP(BPF_JMP|BPF_JEQ|BPF_K,__NR_##n,0,1), BPF_STMT(BPF_RET|BPF_K,SECCOMP_RET_ERRNO|EPERM)
    sock_filter rules[] = {BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(seccomp_data, arch)),
                           BPF_JUMP(BPF_JMP | BPF_JEQ | BPF_K, AUDIT_ARCH_AARCH64, 1, 0),
                           BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_KILL_PROCESS),
                           BPF_STMT(BPF_LD | BPF_W | BPF_ABS, offsetof(seccomp_data, nr)),
                           DENY(setsid),
                           DENY(setpgid),
                           DENY(ptrace),
                           DENY(process_vm_readv),
                           DENY(process_vm_writev),
                           DENY(kill),
                           DENY(tkill),
                           DENY(tgkill),
                           DENY(rt_sigqueueinfo),
                           DENY(rt_tgsigqueueinfo),
#ifdef __NR_pidfd_send_signal
                           DENY(pidfd_send_signal),
#endif
                           DENY(socket),
                           DENY(connect),
                           DENY(mount),
                           DENY(unshare),
                           DENY(setns),
                           BPF_STMT(BPF_RET | BPF_K, SECCOMP_RET_ALLOW)};
#undef DENY
    sock_fprog filter{static_cast<unsigned short>(sizeof(rules) / sizeof(rules[0])), rules};
    if (prctl(PR_SET_SECCOMP, SECCOMP_MODE_FILTER, &filter))
        _exit(126);
}
void child(pid_t parent, int empty, int out, int err, long maxfd, const string &cmd) {
    if (setpgid(0, 0) || prctl(PR_SET_PDEATHSIG, SIGKILL) || getppid() != parent ||
        dup2(empty, 0) < 0 || dup2(out, 1) < 0 || dup2(err, 2) < 0)
        _exit(126);
    for (int fd = 3; fd < maxfd; ++fd)
        close(fd);
    signal(SIGPIPE, SIG_DFL);
    childFilter();
    const char *argv[] = {"/bin/bash", "--noprofile", "--norc", "-c", cmd.c_str(), nullptr};
    const char *env[] = {
        "PATH=/usr/bin:/bin",        "HOME=/work",         "TMPDIR=/work", "LANG=C.UTF-8",
        "PYTHONDONTWRITEBYTECODE=1", "PYTHONNOUSERSITE=1", nullptr};
    execve(argv[0], const_cast<char *const *>(argv), const_cast<char *const *>(env));
    _exit(127);
}
struct Group {
    pid_t leader;
    int finish() noexcept {
        if (leader <= 0)
            return -1;
        // No PID reuse: the leader has not been reaped (waitid uses WNOWAIT).
        kill(-leader, SIGKILL);
        kill(leader, SIGKILL);
        int status = -1;
        while (waitpid(leader, &status, 0) < 0 && errno == EINTR) {
        }
        leader = -1;
        while (true) {
            auto p = waitpid(-1, nullptr, 0);
            if (p < 0 && errno != EINTR)
                break;
        }
        return status;
    }
    ~Group() {
        finish();
    }
};
struct Result {
    int code = 0;
    bool timeout = false, truncated = false;
    string out, err;
    Files files;
};
void drain(Fd &fd, string &out, bool &truncated) {
    char buf[4096];
    // Limit each turn so a busy stream cannot starve the other or the timer.
    for (int i = 0; i < 16 && fd.fd >= 0; ++i) {
        auto n = read(fd.fd, buf, sizeof buf);
        if (n < 0 && (errno == EAGAIN || errno == EINTR))
            return;
        check(n >= 0, "pipe read failed");
        if (!n) {
            fd.reset();
            return;
        }
        auto keep = min(size_t(n), StreamLimit - out.size());
        out.append(buf, keep);
        if (keep < size_t(n))
            truncated = true;
    }
}
Result execute(const string &cmd) {
    Pipe empty, out, err;
    empty.output.reset();
    long maxfd = sysconf(_SC_OPEN_MAX);
    check(maxfd >= 10 && maxfd <= 65536);
    check(!fcntl(out.input.fd, F_SETFL, O_NONBLOCK) && !fcntl(err.input.fd, F_SETFL, O_NONBLOCK));
    auto start = Clock::now();
    pid_t parent = getpid(), pid = fork();
    check(pid >= 0, "fork failed");
    if (pid == 0)
        child(parent, empty.input.fd, out.output.fd, err.output.fd, maxfd, cmd);
    Group group{pid};
    if (setpgid(pid, pid) < 0)
        check(errno == EACCES || errno == ESRCH);
    empty.input.reset();
    out.output.reset();
    err.output.reset();
    Result r;
    while (true) {
        siginfo_t state{};
        int n = waitid(P_PID, pid, &state, WEXITED | WNOHANG | WNOWAIT);
        if (n < 0 && errno == EINTR)
            continue;
        check(n == 0, "wait failed");
        if (state.si_pid == pid)
            break;
        if (Clock::now() - start >= chrono::seconds(8)) {
            r.timeout = true;
            break;
        }
        pollfd fds[] = {{out.input.fd, POLLIN, 0}, {err.input.fd, POLLIN, 0}};
        n = poll(fds, 2, 24);
        if (n < 0 && errno == EINTR)
            continue;
        check(n >= 0, "poll failed");
        if (n) {
            drain(out.input, r.out, r.truncated);
            drain(err.input, r.err, r.truncated);
        }
    }
    int st = group.finish();
    check(st >= 0, "missing child status");
    while (out.input.fd >= 0 || err.input.fd >= 0) {
        drain(out.input, r.out, r.truncated);
        drain(err.input, r.err, r.truncated);
    }
    r.code = r.timeout ? 124 : WIFEXITED(st) ? WEXITSTATUS(st) : 128 + WTERMSIG(st);
    sanitize(r.out, r.truncated);
    sanitize(r.err, r.truncated);
    return r;
}
string run() {
    Fd work(open("/work", DirFlags));
    verifyRoot(work.fd);
    clearWork(work.fd);
    Request req = receive();
    Result r;
    try {
        materialize(work.fd, req.files);
        r = execute(req.command);
        restoreMode(work.fd);
        r.files = snapshot(work.fd, r.truncated);
    } catch (...) {
        clearWork(work.fd);
        throw;
    }
    clearWork(work.fd);
    Json doc(cJSON_CreateObject(), cJSON_Delete);
    check(doc && cJSON_AddNumberToObject(doc.get(), "exit_code", r.code) &&
          cJSON_AddStringToObject(doc.get(), "stdout", r.out.c_str()) &&
          cJSON_AddStringToObject(doc.get(), "stderr", r.err.c_str()) &&
          cJSON_AddBoolToObject(doc.get(), "timed_out", r.timeout) &&
          cJSON_AddBoolToObject(doc.get(), "truncated", r.truncated));
    auto files = cJSON_AddObjectToObject(doc.get(), "files");
    check(files);
    for (auto &[name, body] : r.files)
        check(cJSON_AddStringToObject(files, name.c_str(), body.c_str()));
    unique_ptr<char, decltype(&cJSON_free)> line(cJSON_PrintUnformatted(doc.get()), cJSON_free);
    check(line != nullptr);
    return string(line.get()) + "\n";
}
} // namespace
int main() {
    signal(SIGPIPE, SIG_IGN);
    signal(SIGCHLD, SIG_DFL);
    umask(0077);
    alarm(16);
    string response;
    try {
        response = run();
    } catch (Failure e) {
        response = string("{\"error\":\"") + e.message + "\"}\n";
    } catch (...) {
        response = "{\"error\":\"runner failed\"}\n";
    }
    try {
        sendAll(1, response);
    } catch (...) {
        return 1;
    }
    return 0;
}
