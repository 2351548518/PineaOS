// System foreground owner for PineaCAM. No network, arbitrary commands or shell evaluation.
#include <sys/stat.h>
#include <sys/wait.h>
#include <sys/prctl.h>
#include <sys/file.h>
#include <fcntl.h>
#include <unistd.h>
#include <signal.h>
#include <cerrno>
#include <cstdio>
#include <cstring>
#include <chrono>
#include <string>
#include <thread>

using std::string;
using namespace std::chrono;
static constexpr char root[] = "/maixapp/apps";
static constexpr char native_frontend[] = "/usr/local/libexec/pineadesk/frontend21";
static constexpr char shell[] = "/maixapp/apps/pinea_desk/main.py";
static constexpr char worker[] = "/maixapp/apps/pinea_desk/activity_worker.py";
static constexpr char py[] = "/usr/local/bin/python3";
static constexpr char ticket[] = "/tmp/run_app.txt";
static constexpr char state[] = "/run/pineadesk";
static volatile sig_atomic_t stopping = 0, front = 0;
static void stop(int sig) {
    if (sig == SIGTERM)
        stopping = 1;
    const int save = errno;
    if (front > 1)
        kill(front, SIGINT);
    errno = save;
}
static bool valid_id(const string &s) {
    if (s.empty() || s.size() > 128 || s[0] == '-' || s == "basic" || s == "launcher" ||
        s == "pinea_desk")
        return false;
    return s.find_first_not_of("0123456789_-abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ") ==
           string::npos;
}
static bool trusted(const string &path, bool directory = false) {
    struct stat st{};
    if (lstat(path.c_str(), &st) || st.st_uid || (st.st_mode & 0002) ||
        ((st.st_mode & 0020) && st.st_gid))
        return false;
    return directory ? S_ISDIR(st.st_mode) : S_ISREG(st.st_mode);
}
static string read_text(const char *path, size_t limit, bool consume = false) {
    int fd = open(path, O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK);
    if (fd < 0)
        return {};
    struct stat a{}, b{};
    string s;
    if (!fstat(fd, &a) && S_ISREG(a.st_mode) && !a.st_uid && a.st_nlink == 1 && !(a.st_mode & 0002) &&
        (!(a.st_mode & 0020) || !a.st_gid) && a.st_size > 0 && size_t(a.st_size) <= limit) {
        s.resize(a.st_size);
        if (read(fd, s.data(), s.size()) != a.st_size || s.find('\0') != string::npos ||
            lstat(path, &b) || b.st_ino != a.st_ino || b.st_dev != a.st_dev || b.st_size != a.st_size ||
            b.st_mtim.tv_nsec != a.st_mtim.tv_nsec || b.st_mtim.tv_sec != a.st_mtim.tv_sec)
            s.clear();
        if (consume && !s.empty() && unlink(path))
            s.clear();
    }
    close(fd);
    return s;
}
static string trim(string s) {
    auto i = s.find_first_not_of(" \r\t\n");
    if (i == string::npos)
        return {};
    return s.substr(i, s.find_last_not_of(" \r\t\n") - i + 1);
}
static string entry_for(const string &id, const string &ini) {
    if (!valid_id(id))
        return {};
    bool in = false, had = false;
    string exe;
    for (size_t at = 0; at < ini.size();) {
        auto end = ini.find('\n', at);
        auto s = trim(ini.substr(at, end - at));
        if (!s.empty() && s[0] == '[') {
            in = s == "[" + id + "]";
            if (in && had)
                return {};
            had = had || in;
        } else if (in) {
            auto eq = s.find('=');
            if (eq != string::npos && trim(s.substr(0, eq)) == "exec") {
                if (!exe.empty())
                    return {};
                exe = trim(s.substr(eq + 1));
            }
        }
        if (end == string::npos)
            break;
        at = end + 1;
    }
    if (!had || (exe != id && exe != "main.py" && exe != "main.sh"))
        return {};
    return string(root) + "/" + id + "/" + exe;
}
struct App {
    string id, path, arg;
};
static App parse(const string &t, const string &ini) {
    auto a = t.find('\n');
    if (a == string::npos)
        return {};
    auto b = t.find('\n', a + 1);
    if (b == string::npos || t.find('\n', b + 1) != t.size() - 1)
        return {};
    App target{t.substr(a + 1, b - a - 1), t.substr(0, a), t.substr(b + 1, t.size() - b - 2)};
    if (target.path.empty() || target.path != entry_for(target.id, ini) || target.arg.size() > 2048)
        return {};
    return target;
}
static App request(bool startup = false) {
    auto info = read_text("/maixapp/apps/app.info", 1048576);
    App app;
    if (startup) {
        string id = trim(read_text("/maixapp/auto_start.txt", 160));
        app = {id, entry_for(id, info), {}};
    } else {
        auto text = read_text(ticket, 4096, true);
        if (text.empty())
            return {};
        app = parse(text, info);
    }
    if (app.path.empty() || !trusted(string(root) + "/" + app.id, true) || !trusted(app.path))
        return {};
    return app;
}
static pid_t spawn(const App &app, bool status, bool safe) {
    pid_t pid = fork();
    if (pid != 0)
        return pid;
    signal(SIGINT, SIG_DFL);
    signal(SIGTERM, SIG_DFL);
    if (prctl(PR_SET_PDEATHSIG, SIGTERM) || getppid() == 1 || setsid() < 0)
        _exit(126);
    umask(0022);
    if (status)
        execl(py, py, "-I", "-B", worker, "--exclusive", nullptr);
    else if (app.path.empty()) {
        if (chdir("/"))
            _exit(126);
        // Same signals, lifetime and device owner. Use recovery mode after
        // repeated early failures, or when the native build was rolled back.
        if (!safe && trusted(native_frontend))
            execl(native_frontend, native_frontend, shell, "--session", nullptr);
        execl(py, py, "-I", "-B", shell, safe ? "--safe" : "--session", nullptr);
    } else {
        if (chdir((string(root) + "/" + app.id).c_str()))
            _exit(126);
        auto name = app.path.substr(app.path.rfind('/') + 1);
        const char *arg = app.arg.empty() ? nullptr : app.arg.c_str();
        if (name == "main.py")
            execl(py, py, "-B", app.path.c_str(), arg, nullptr);
        else if (name == "main.sh")
            execl("/bin/sh", "/bin/sh", app.path.c_str(), arg, nullptr);
        else
            execl(app.path.c_str(), app.path.c_str(), arg, nullptr);
    }
    _exit(126);
}
static void finish_worker(pid_t pid) {
    if (pid <= 0)
        return;
    kill(pid, SIGTERM);
    for (int i = 0; i < 24; i++) {
        pid_t done = waitpid(pid, nullptr, WNOHANG);
        if (done == pid || (done < 0 && errno == ECHILD))
            return;
        std::this_thread::sleep_for(milliseconds(10));
    }
    kill(pid, SIGKILL);
    while (waitpid(pid, nullptr, 0) < 0 && errno == EINTR) {
    }
}
static int selfcheck() {
    const string db = "[abc]\r\nexec = main.py\n[def]\nexec=def\n";
    if (parse("/maixapp/apps/abc/main.py\nabc\nok\n", db).arg != "ok" ||
        parse("/maixapp/apps/def/def\ndef\n\n", db).id != "def")
        return 1;
    for (auto t :
         {"/bin/sh\nabc\n\n", "/maixapp/apps/abc/main.py\nabc\nx\ny\n", "/tmp/a\n..\n\n", "bad", ""})
        if (!parse(t, db).path.empty())
            return 2;
    if (!entry_for("abc", db + db).empty() || valid_id("../foo") || valid_id("abc/xyz"))
        return 3;
    auto ini = read_text("/maixapp/apps/app.info", 1048576);
    for (auto id : {"benchmark", "minicpm_go", "settings", "modelbest_update"}) {
        auto p = entry_for(id, ini);
        if (p.empty() || !trusted(p))
            return 4;
    }
    puts("session checks passed");
    return 0;
}
int main(int argc, char **argv) {
    if (argc == 2 && string(argv[1]) == "--check")
        return selfcheck();
    if (argc != 1 || getuid() != 0 || !trusted(root, true) || !trusted(shell) || !trusted(worker))
        return 12;
    if (mkdir(state, 0700) && errno != EEXIST)
        return 13;
    if (!trusted(state, true) || chdir(state))
        return 14;
    int lock = open("owner.lock", O_RDWR | O_CREAT | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (lock < 0 || flock(lock, LOCK_EX | LOCK_NB))
        return 15;
    struct sigaction sa{};
    sa.sa_handler = stop;
    sigemptyset(&sa.sa_mask);
    sigaction(SIGTERM, &sa, nullptr);
    sigaction(SIGINT, &sa, nullptr);
    int boot = open("session-started", O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
    App next;
    if (boot >= 0) {
        close(boot);
        next = request(true);
    }
    int failures = 0;
    while (!stopping) {
        bool desktop = next.path.empty();
        bool safe = failures >= 2;
        if (desktop) {
            int fd = open("inflight", O_CREAT | O_WRONLY | O_TRUNC | O_NOFOLLOW | O_CLOEXEC, 0600);
            if (fd < 0)
                return 16;
            close(fd);
        } else
            unlink("inflight");
        auto since = steady_clock::now();
        pid_t run = spawn(next, false, safe);
        if (run <= 0)
            return 17;
        front = run;
        pid_t helper = desktop ? -1 : spawn({}, true, false);
        if (stopping)
            kill(run, SIGINT);
        int rc = 0;
        while (waitpid(run, &rc, 0) < 0)
            if (errno != EINTR)
                return 18;
        front = 0;
        finish_worker(helper);
        unlink("inflight");
        if (stopping)
            break;
        if (desktop) {
            bool bad = (!WIFEXITED(rc) || WEXITSTATUS(rc) != 0);
            if (steady_clock::now() - since > seconds(15))
                failures = 0;
            failures = bad ? failures + 1 : 0;
            if (bad) {
                fprintf(stderr, "Desktop exited with status %d. Recovery attempt %d\n", rc, failures);
                std::this_thread::sleep_for(milliseconds(failures > 2 ? 2400 : 260));
                next = {};
                continue;
            }
        }
        next = request();
    }
    return 0;
}
