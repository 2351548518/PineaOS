// g++ -std=c++17 -Os -Wall -Wextra tests/admission_budget.cpp -o /tmp/budget27
#include "../native/admission_budget.hpp"
#include <iostream>
#include <map>
#include <stdexcept>

namespace {
using namespace mcg27;
using std::string;
unsigned checks = 0;
void require(bool value, const char *message) {
    if (!value)
        throw std::runtime_error(message);
    ++checks;
}

void test_collect() {
    // A command name including whitespace and ')' must not shift stat columns.
    std::map<string, string> files = {
        {"/proc/meminfo", "MemTotal: 614400 kB\nMemAvailable: 218112 kB\n"},
        {"/proc/stat", "cpu  53 0 5 42 10 1 0 0 0 0\ncpu0 20 0 2\n"},
        {"/proc/13/cgroup", "0::/user.slice/session-5.scope\n"},
        {"/proc/13/stat", "13 (t ) demo) S 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 2 18 19 20 320\n"},
        {"/proc/13/task/13/children", "14 15 14 "},
        {"/proc/14/stat", "14 (task) S 1 2 3 4 5 6 7 8 9 10 1 2 3 4 15 16 1 18 19 20 64\n"},
        {"/proc/14/task/14/children", "13 "},
    };
    auto read = [&](const string &p) {
        if (p.find("/sys/fs/cgroup/user.slice") != string::npos)
            throw std::runtime_error("shared session must not be sampled");
        return files[p];
    };
    auto sample = [&] { return collect(read, 13, 100, 4); };
    auto a = sample();
    require(!a.grouped && a.processes == 2 && a.tasks == 3, "deduplicated tree with a vanished pid");
    require(a.rss_kib == 1536 && a.available_known && a.available_kib == 218112, "pages to KiB");
    require(a.cpu_us == 600000 && a.busy == 59 && a.total == 111, "CPU including reaped children");

    files["/proc/13/cgroup"] = "0::/system.slice/minicpm-go.service\n";
    string base = "/sys/fs/cgroup/system.slice/minicpm-go.service/";
    files[base + "cgroup.procs"] = "13\n13\n";
    a = sample();
    require(a.grouped && a.processes == 1 && a.tasks == 2 && a.rss_kib == 1280,
            "cgroup membership without controllers");
    require(!a.memory_ctl && !a.pids_ctl && !a.cpu_ctl && a.cpu_us == 500000, "missing controllers");
    files[base + "memory.current"] = "33554432\n";
    files[base + "memory.stat"] = "anon 1\ninactive_file 4194304\n";
    files[base + "memory.max"] = "67108864\n";
    files[base + "pids.current"] = "5\n";
    files[base + "pids.max"] = "8\n";
    files[base + "cpu.stat"] = "usage_usec 730000\nuser_usec 400000\n";
    files[base + "cpu.max"] = "40000 100000\n";
    a = sample();
    require(a.memory_ctl && a.charged_kib == 28 * 1024 && a.limit_kib == 64 * 1024,
            "cgroup cache exclusion");
    require(a.pids_ctl && a.tasks == 5 && a.task_limit == 8, "pids controller");
    require(a.cpu_ctl && a.cpu_pct == 40 && a.cpu_us == 730000, "cpu controller");
    files[base + "cgroup.procs"] = "14\n";
    require(!sample().grouped, "incomplete or stale group without self");
    files["/proc/13/cgroup"] = "1:name=systemd:/system.slice/minicpm-check27-12ab.service\n";
    files["/sys/fs/cgroup/systemd/system.slice/minicpm-check27-12ab.service/cgroup.procs"] = "13\n";
    require(sample().grouped, "systemd legacy hierarchy");
}

void test_policy() {
    Policy q;
    Sample s;
    require(q.update(s, 0) == Reason::ready, "missing optional kernel files");
    require(q.fresh(999) && !q.fresh(1000), "sampling interval");
    s.tasks = 9;
    require(q.update(s, 1000) == Reason::tasks, "reserve two task slots");
    s.tasks = 8;
    s.rss_kib = 57 * 1024;
    require(q.update(s, 2000) == Reason::memory, "RSS reserve");
    s.rss_kib = 0;
    s.available_known = true;
    require(q.update(s, 2500) == Reason::memory, "actual zero is not a missing memory reading");
    s.available_kib = 39 * 1024;
    require(q.update(s, 3000) == Reason::memory && q.update(s, 9000) == Reason::memory,
            "critical pressure");
    s.available_kib = 60 * 1024;
    require(q.update(s, 10000) == Reason::pressure && q.update(s, 13000) == Reason::ready,
            "soft pressure cap");
    s.available_kib = 80 * 1024;
    s.cpu_us = 670000;
    require(q.update(s, 14000) == Reason::cpu, "service CPU");
    s.cpu_us = 0;
    require(q.update(s, 15000) == Reason::ready, "reset CPU counter");
    s.busy = 95;
    s.total = 100;
    require(q.update(s, 16000) == Reason::cpu, "whole board busy");
    s.busy += 300;
    s.total += 300;
    require(q.update(s, 19000) == Reason::ready, "hot CPU cannot starve queue");
    s.cpu_us = 60000000;
    require(q.update(s, 80000) == Reason::ready, "stale CPU interval");
    s.memory_ctl = true;
    s.charged_kib = 58 * 1024;
    require(q.update(s, 81000) == Reason::memory, "memory controller");
    s.charged_kib = 20 * 1024;
    require(q.update(s, 82000) == Reason::ready, "pressure lifted");
}

#if defined(__linux__)
int measure(const char *target) {
    int pid = ::getpid();
    if (target) {
        char *end = nullptr;
        auto n = std::strtol(target, &end, 10);
        if (*end || n < 2 || n > 4194304)
            return 2;
        pid = int(n);
        Pids members;
        if (service_group(read_kernel, pid, members).empty())
            throw std::runtime_error("target must be a dedicated MiniCPM Go service");
    }
    Policy policy;
    for (int i = 0; i < 2; ++i) {
        if (i)
            ::usleep(1050000);
        auto start = std::chrono::steady_clock::now();
        auto s = snapshot(pid);
        auto us = std::chrono::duration_cast<std::chrono::microseconds>(
                      std::chrono::steady_clock::now() - start)
                      .count();
        auto ms =
            std::chrono::duration_cast<std::chrono::milliseconds>(start.time_since_epoch()).count();
        if (!s.processes || (target && !s.grouped))
            throw std::runtime_error("service unavailable");
        const char *names[] = {"ready", "tasks", "memory", "pressure", "cpu"};
        auto why = policy.update(s, ms);
        std::cout << "group=" << s.grouped << " controllers(memory,pids,cpu_stats)=" << s.memory_ctl
                  << s.pids_ctl << s.cpu_ctl << " processes=" << s.processes << " tasks=" << s.tasks
                  << " rss_kib=" << s.rss_kib << " charged_kib=" << s.charged_kib
                  << " available_kib=" << s.available_kib << " cpu_us=" << s.cpu_us
                  << " budget_pct=" << s.cpu_pct << " decision=" << names[int(why)]
                  << " sample_us=" << us << '\n';
    }
    return 0;
}
#endif
} // namespace

int main(int argc, char **argv) {
    try {
#if defined(__linux__)
        if ((argc == 2 || argc == 3) && string(argv[1]) == "--sample")
            return measure(argc == 3 ? argv[2] : nullptr);
#else
        (void)argv;
#endif
        if (argc != 1)
            return 2;
        test_collect();
        test_policy();
        std::cout << checks << " worker budget checks passed\n";
    } catch (const std::exception &e) {
        std::cerr << e.what() << '\n';
        return 1;
    }
}
