// Renderer-local counters. No user data or frame pointers cross this boundary.
#include "window_manager.h"
#include <cstdint>
#include <ctime>
#include <cstdio>
#include <fcntl.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

namespace {
struct Status {
    uint64_t version, pid, seq, heartbeat_ms, counts[7];
};
static_assert(sizeof(Status) == 88);
Status *open_status() {
    const int d = open("/run/pineadesk", O_CLOEXEC | O_NOFOLLOW | O_RDONLY | O_DIRECTORY);
    if (d < 0)
        return nullptr;
    struct stat st{};
    if (fstat(d, &st) || st.st_uid != 0 || (st.st_mode & 0077)) {
        close(d);
        return nullptr;
    }
    // A killed renderer must not block the next renderer from publishing.
    timespec stamp{};
    if (clock_gettime(CLOCK_MONOTONIC, &stamp)) {
        close(d);
        return nullptr;
    }
    char temp[96];
    const int len = snprintf(temp, sizeof(temp), "wm26.%ld.%lld.%ld.next", long(getpid()),
                             static_cast<long long>(stamp.tv_sec), stamp.tv_nsec);
    if (len <= 0 || size_t(len) >= sizeof(temp)) {
        close(d);
        return nullptr;
    }
    const int fd = openat(d, temp, O_RDWR | O_CREAT | O_CLOEXEC | O_NOFOLLOW | O_EXCL, 0600);
    if (fd < 0) {
        close(d);
        return nullptr;
    }
    auto *s = static_cast<Status *>(MAP_FAILED);
    if (!ftruncate(fd, sizeof(Status))) {
        s = static_cast<Status *>(
            mmap(nullptr, sizeof(Status), PROT_WRITE | PROT_READ, MAP_SHARED, fd, 0));
    }
    if (s == MAP_FAILED || renameat(d, temp, d, "wm26")) {
        if (s != MAP_FAILED)
            munmap(s, sizeof(Status));
        unlinkat(d, temp, 0);
        s = nullptr;
    }
    close(fd);
    close(d);
    return s;
}
} // namespace
extern "C" __attribute__((visibility("default"))) void pinea_wm_pulse() {
    static Status *const report = open_status();
    static uint64_t due = 0;
    if (!report)
        return;
    timespec now{};
    if (clock_gettime(CLOCK_MONOTONIC_COARSE, &now))
        return;
    uint64_t ms = now.tv_sec * 1000ULL + now.tv_nsec / 1000000;
    if (ms < due)
        return;
    due = ms + 150;
    __atomic_add_fetch(&report->seq, 1, __ATOMIC_SEQ_CST);
    report->version = 26;
    report->pid = getpid();
    report->heartbeat_ms = ms;
    for (int i = 0; i < 7; i++)
        report->counts[i] = pinea_wm_count(i);
    __atomic_add_fetch(&report->seq, 1, __ATOMIC_SEQ_CST);
}
