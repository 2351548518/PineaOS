// Renderer-local pacing at libdrm's public userspace boundary.
// Every ioctl runs normally. Only a completed, blocking scanout may wait.
// No change to the CRTC, kernel clocks, display timings, callbacks or data.
#include <atomic>
#include <cstdint>
#include <cstring>
#include <cerrno>
#include <sys/ioctl.h>
#include <sys/prctl.h>
#include <sys/syscall.h>
#include <linux/futex.h>
#include <unistd.h>
#include <time.h>
#include <drm.h>
namespace {
std::atomic<unsigned> generation{0};
std::atomic<int64_t> last{0};
std::atomic<bool> idle{false};
std::atomic<unsigned> commits{0}, waits{0};
static_assert(sizeof(generation) == 4 && decltype(generation)::is_always_lock_free);
int64_t now() {
    timespec t{};
    clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec * 1000000000LL + t.tv_nsec;
}
bool vo_worker() {
    // No pointer from the driver or framebuffer is dereferenced here.
    static thread_local bool matched = false;
    if (!matched) {
        char name[16]{};
        matched = prctl(PR_GET_NAME, name, 0, 0, 0) == 0 && std::strcmp(name, "vo0-thread") == 0;
    }
    return matched;
}
void after_scanout(unsigned epoch) {
    const int64_t quiet = now() - last.load();
    if (!idle.load() || epoch != generation.load() || quiet < 185000000LL)
        return;
    if (!vo_worker())
        return;
    // Bound shutdown latency even if the host exits without an explicit wake.
    // A fresh frame or touch cancels the wait, including a racing notification.
    // After the short idle tier, suppress redundant VO submissions on a
    // stationary screen. Generation changes wake either tier immediately.
    timespec delay{0, quiet >= 650000000LL ? 150000000L : 66000000L};
    waits++;
    syscall(SYS_futex, &generation, FUTEX_WAIT_PRIVATE, epoch, &delay, nullptr, 0);
}
} // namespace
#define API extern "C" __attribute__((visibility("default")))
API void pinea_display_idle(int enable) {
    if (enable) {
        idle.store(true);
        return;
    }
    last.store(now());
    bool waiting = idle.exchange(false);
    generation.fetch_add(1);
    if (waiting)
        syscall(SYS_futex, &generation, FUTEX_WAKE_PRIVATE, 1, nullptr, nullptr, 0);
}
API uint64_t pinea_display_counts() {
    return (uint64_t(commits.load()) << 32) | waits.load();
}
// Opted in with RTLD_GLOBAL in the desktop process *only*, before MaixPy.
// libdrm and AX VO both use this retry convention. Never modify a request,
// its result, or errno. Child applications exec with their own normal SDK.
API int drmIoctl(int fd, unsigned long request, void *data) {
    const auto epoch = generation.load();
    int rc;
    do {
        rc = ioctl(fd, request, data);
    } while (rc == -1 && (errno == EINTR || errno == EAGAIN));
    if (rc == 0 && request == DRM_IOCTL_MODE_ATOMIC && data) {
        const int saved = errno;
        const auto flags = static_cast<const drm_mode_atomic *>(data)->flags;
        if (!(flags &
              (DRM_MODE_ATOMIC_TEST_ONLY | DRM_MODE_ATOMIC_NONBLOCK | DRM_MODE_PAGE_FLIP_EVENT))) {
            commits++;
            after_scanout(epoch);
        }
        errno = saved;
    }
    return rc;
}
