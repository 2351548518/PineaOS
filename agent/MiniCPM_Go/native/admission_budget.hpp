#pragma once
// Admission only. Never signal a running worker or sleep on the reactor thread.
#include <algorithm>
#include <array>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <string>
#if defined(__linux__)
#include <sys/resource.h>
#include <unistd.h>
#endif

namespace mcg27 {
using Count = std::uint64_t;
struct Sample {
    Count available_kib = 0, rss_kib = 0, charged_kib = 0, tasks = 0, processes = 0;
    Count limit_kib = 80 * 1024, task_limit = 10, cpu_pct = 65;
    Count cpu_us = 0, busy = 0, total = 0;
    bool grouped = false, memory_ctl = false, pids_ctl = false, cpu_ctl = false;
    bool available_known = false;
};

inline std::string read_kernel(const std::string &path) {
    std::FILE *f = std::fopen(path.c_str(), "r");
    if (!f)
        return {};
    char buf[4096];
    auto n = std::fread(buf, 1, sizeof(buf), f);
    std::fclose(f);
    return std::string(buf, n);
}

inline Count field(const std::string &data, const char *name) {
    const auto i = data.find(name);
    return i == std::string::npos
               ? 0
               : std::strtoull(data.c_str() + i + std::char_traits<char>::length(name), nullptr, 10);
}

// Bounded even if a service unexpectedly contains hundreds of processes.
struct Pids {
    std::array<int, 32> ids{};
    unsigned n = 0;
    bool has(int pid) const {
        return std::find(ids.begin(), ids.begin() + n, pid) != ids.begin() + n;
    }
    void append(const std::string &text) {
        const char *p = text.c_str();
        while (n < ids.size()) {
            char *next = nullptr;
            auto id = std::strtol(p, &next, 10);
            if (p == next || id < 1 || id > 4194304)
                break;
            if (!has(int(id)))
                ids[n++] = int(id);
            p = next;
        }
    }
};

// Only use our own dedicated unit. A shell, shared user slice or root
// cgroup must never contribute unrelated processes to a test instance.
template <class Read> std::string service_group(Read &read, int pid, Pids &members) {
    const auto data = read("/proc/" + std::to_string(pid) + "/cgroup");
    for (const char *prefix : {"0::", ":name=systemd:"}) {
        auto p = data.find(std::string(prefix) + "/system.slice/minicpm-");
        if (p == std::string::npos)
            continue;
        p += std::char_traits<char>::length(prefix);
        auto path = data.substr(p, data.find('\n', p) - p);
        auto unit = path.substr(sizeof("/system.slice/") - 1);
        if (unit != "minicpm-go.service" &&
            (unit.rfind("minicpm-check", 0) != 0 ||
             unit.find_first_not_of("abcdefghijklmnopqrstuvwxyz0123456789.-") != std::string::npos ||
             unit.find("..") != std::string::npos || unit.substr(unit.size() - 8) != ".service"))
            continue;
        for (const char *base :
             {"/sys/fs/cgroup", "/sys/fs/cgroup/unified", "/sys/fs/cgroup/systemd"}) {
            auto group = base + path;
            Pids listed;
            listed.append(read(group + "/cgroup.procs"));
            if (listed.has(pid)) {
                members = listed;
                return group;
            }
        }
    }
    return {};
}

template <class Read> Sample collect(Read &read, int pid, Count hz, Count page_kib) {
    Sample s;
    auto memory = read("/proc/meminfo");
    s.available_known = memory.find("MemAvailable:") != std::string::npos;
    s.available_kib = field(memory, "MemAvailable:");
    auto stat = read("/proc/stat");
    if (stat.rfind("cpu ", 0) == 0) {
        char *cursor = stat.data() + 4;
        for (unsigned i = 0; i < 8; ++i) {
            auto ticks = std::strtoull(cursor, &cursor, 10);
            s.total += ticks;
            if (i != 3 && i != 4)
                s.busy += ticks;
        }
    }
    Pids members;
    const auto group = service_group(read, pid, members);
    s.grouped = !group.empty();
    if (!s.grouped)
        members.ids[members.n++] = pid;
    Count ticks = 0;
    for (unsigned i = 0; i < members.n; ++i) {
        auto id = std::to_string(members.ids[i]);
        auto proc = "/proc/" + id;
        if (!s.grouped)
            members.append(read(proc + "/task/" + id + "/children"));
        auto row = read(proc + "/stat");
        // comm can contain spaces and ')'. Fields after the state begin at #4.
        auto end = row.rfind(')');
        if (end == std::string::npos || end + 4 >= row.size())
            continue;
        auto cursor = row.data() + end + 4;
        Count part[21]{};
        for (auto &v : part)
            v = std::strtoull(cursor, &cursor, 10);
        if (!part[16])
            continue;
        ++s.processes;
        s.tasks += part[16];              // num_threads
        s.rss_kib += part[20] * page_kib; // rss is in pages, not bytes
        // Include wait()-ed children so short jobs count between two samples.
        ticks += part[10] + part[11] + part[12] + part[13];
    }
    s.cpu_us = hz ? ticks * 1000000 / hz : 0;
    if (!s.grouped)
        return s;
    auto get = [&](const char *path) { return read(group + path); };
    auto charged = get("/memory.current");
    if (!charged.empty()) {
        auto bytes = field(charged, "");
        auto cold = field("\n" + get("/memory.stat"), "\ninactive_file ");
        s.charged_kib = (bytes - std::min(bytes, cold)) / 1024;
        s.memory_ctl = true;
    }
    if (auto n = field(get("/memory.max"), "") / 1024)
        s.limit_kib = std::min(n, s.limit_kib);
    if (auto n = field(get("/pids.current"), "")) {
        s.tasks = n;
        s.pids_ctl = true;
    }
    if (auto n = field(get("/pids.max"), ""))
        s.task_limit = std::min(n, s.task_limit);
    auto cpu = get("/cpu.stat");
    if (cpu.find("usage_usec ") != std::string::npos) {
        s.cpu_us = field(cpu, "usage_usec ");
        s.cpu_ctl = true;
    }
    auto quota = get("/cpu.max");
    auto n = field(quota, ""), period = field(quota, " ");
    if (n && period)
        s.cpu_pct = std::min(s.cpu_pct, std::max<Count>(1, n * 100 / period));
    return s;
}

enum class Reason { ready, tasks, memory, pressure, cpu };
struct Policy {
    Sample previous{};
    Count prev_ms = 0, soft_start = 0;
    bool sampled = false, soft = false;
    Reason reason = Reason::ready;
    bool fresh(Count ms) const {
        return sampled && ms - prev_ms < 1000;
    }
    Reason update(const Sample &s, Count ms) {
        const auto &last = previous;
        auto elapsed = ms - prev_ms;
        bool hot = false;
        if (sampled && elapsed > 0 && elapsed <= 5000) {
            if (s.cpu_ctl == last.cpu_ctl && s.cpu_us >= last.cpu_us)
                hot = s.cpu_us - last.cpu_us >= elapsed * 10 * s.cpu_pct;
            if (s.total > last.total && s.busy >= last.busy)
                hot = hot || (s.busy - last.busy) * 100 >= (s.total - last.total) * 90;
        }
        previous = s;
        sampled = true;
        prev_ms = ms;
        // Leave two slots for Python and a helper. Leave 24 MiB for worker
        // allocations. These are launch reserves, not promises of hard caps.
        auto used = s.memory_ctl ? s.charged_kib : s.rss_kib;
        if (s.tasks + 2 > s.task_limit)
            reason = Reason::tasks;
        else if (used + 24 * 1024 > s.limit_kib || (s.available_known && s.available_kib < 40 * 1024))
            reason = Reason::memory;
        else if (s.available_known && s.available_kib < 64 * 1024)
            reason = Reason::pressure;
        else
            reason = hot ? Reason::cpu : Reason::ready;
        if (reason == Reason::cpu || reason == Reason::pressure) {
            if (!soft)
                soft_start = ms;
            soft = true;
            // A busy desktop alone must not starve the queue.
            if (ms - soft_start >= 3000) {
                reason = Reason::ready;
                soft = false;
            }
        } else
            soft = false;
        return reason;
    }
};

#if defined(__linux__)
inline Sample snapshot(int pid) {
    auto hz = ::sysconf(_SC_CLK_TCK), bytes = ::sysconf(_SC_PAGESIZE);
    auto s = collect(read_kernel, pid, hz > 0 ? hz : 100, bytes > 0 ? bytes / 1024 : 4);
    struct rlimit limit{};
    if (pid == ::getpid() && ::getrlimit(RLIMIT_NPROC, &limit) == 0)
        s.task_limit = std::min<Count>(s.task_limit, limit.rlim_cur);
    return s;
}
class WorkerBudget {
    Policy policy;

  public:
    bool defer() noexcept {
        using namespace std::chrono;
        auto ms = duration_cast<milliseconds>(steady_clock::now().time_since_epoch()).count();
        try {
            if (!policy.fresh(ms))
                policy.update(snapshot(::getpid()), ms);
            return policy.reason != Reason::ready;
        } catch (...) {
            // Monitoring failures must not kill the reactor or modify job state.
            return false;
        }
    }
};
#endif
} // namespace mcg27
