// PineaCAM-specific AR24 control surface. Top layer only, no modeset.
// The shell retains ownership of the NV12 application plane through MaixPy.
#include <algorithm>
#include <atomic>
#include <cstdint>
#include <cstring>
#include <cstdio>
#include <fcntl.h>
#include <linux/fb.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <sys/file.h>
#include <sys/mman.h>
#include <unistd.h>
#define API extern "C" __attribute__((visibility("default")))
extern "C" void pinea_display_idle(int);
extern "C" uint64_t pinea_display_counts();
namespace {
constexpr int W = 640, H = 480, N = W * H;
constexpr size_t page = N * sizeof(uint32_t);
// The NV12 channel uses MaixCDK's vertical flip before its 90 degree
// rotation. fb0 bypasses both. Only use the fast path on this calibrated
// panel. Let the main channel apply its own orientation everywhere else.
bool paired_panel() {
    FILE *in = std::fopen("/boot/board", "r");
    if (!in)
        return false;
    char line[256];
    int id = 0, flip = 0, mirror = 0;
    while (std::fgets(line, sizeof(line), in)) {
        line[std::strcspn(line, "\r\n")] = 0;
        if (!std::strncmp(line, "id=", 3))
            id += !std::strcmp(line, "id=maixcam2") ? 1 : 2;
        if (!std::strncmp(line, "disp_flip=", 10))
            flip += !std::strcmp(line, "disp_flip=1") ? 1 : 2;
        if (!std::strncmp(line, "disp_mirror=", 12))
            mirror += !std::strcmp(line, "disp_mirror=0") ? 1 : 2;
    }
    const bool valid = !std::ferror(in) && id == 1 && flip == 1 && mirror == 1;
    std::fclose(in);
    return valid;
}
// fb0 is non-cacheable on the paired AX board. A direct vector reduction
// issues many small device reads. Copy a page at a time into cacheable
// storage and reduce there. Check every word, including the inactive page.
bool transparent_pair(const uint32_t *base) {
    constexpr int block = 1024;
    static_assert(2 * N % block == 0);
    alignas(64) uint32_t chunk[block];
    for (int i = 0; i < 2 * N; i += block) {
        std::memcpy(chunk, base + i, sizeof(chunk));
        uint32_t bits = 0;
        for (auto v : chunk)
            bits |= v;
        if (bits)
            return false;
    }
    return true;
}
struct Window {
    int lock = -1, fd = -1, slot = 0;
    uint32_t *fb = nullptr, *tile = nullptr;
    fb_var_screeninfo v{};
    bool wrote = false;
    bool pan(int next) {
        auto view = v;
        view.yoffset = next * W;
        if (ioctl(fd, FBIOPAN_DISPLAY, &view))
            return false;
        fb_var_screeninfo current{};
        if (ioctl(fd, FBIOGET_VSCREENINFO, &current) || current.yoffset != unsigned(next * W) ||
            current.xoffset != 0)
            return false;
        slot = next;
        return true;
    }
    void close_all() {
        if (fb && wrote) {
            // Both pages were entirely transparent when the lease began.
            std::memset(fb, 0, page * 2);
            std::atomic_thread_fence(std::memory_order_seq_cst);
            pan(0);
        }
        if (fb)
            munmap(fb, page * 2);
        if (tile)
            munmap(tile, page);
        if (fd != -1)
            close(fd);
        if (lock != -1)
            close(lock);
        slot = 0;
        lock = fd = -1;
        fb = tile = nullptr;
        wrote = false;
    }
    ~Window() {
        close_all();
    }
    bool acquire() {
        static const bool calibrated = paired_panel();
        if (!calibrated)
            return false;
        lock = open("/run/pineadesk", O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW);
        struct stat st{};
        if (lock < 0 || fstat(lock, &st) || st.st_uid || (st.st_mode & 0077) ||
            flock(lock, LOCK_NB | LOCK_EX))
            return false;
        fd = open("/dev/fb0", O_CLOEXEC | O_NOFOLLOW | O_RDWR);
        fb_fix_screeninfo f{};
        if (fd < 0 || fstat(fd, &st) || !S_ISCHR(st.st_mode) || st.st_rdev != makedev(29, 0) ||
            ioctl(fd, FBIOGET_VSCREENINFO, &v) || ioctl(fd, FBIOGET_FSCREENINFO, &f) || v.xoffset ||
            v.yoffset || v.xres != H || v.yres != W || v.xres_virtual != H || v.yres_virtual != 2 * W ||
            v.bits_per_pixel != 32 || f.line_length != H * 4 ||
            std::strncmp(f.id, "Virtual FB", sizeof(f.id)) || f.smem_len != 2 * page || !f.ypanstep ||
            W % f.ypanstep || v.red.offset != 8 || v.green.offset || v.blue.offset != 24 ||
            v.transp.offset != 16 || v.transp.length != 8)
            return false;
        char status[3072] = {};
        int d = open("/proc/ax_proc/vo/display_status", O_CLOEXEC | O_RDONLY);
        if (d < 0)
            return false;
        int n = read(d, status, sizeof(status) - 1);
        close(d);
        if (n <= 0 || !std::strstr(status, "V0+G") || !std::strstr(status, "480x640  AR24"))
            return false;
        auto *map = mmap(nullptr, 2 * page, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
        if (map == MAP_FAILED)
            return false;
        fb = static_cast<uint32_t *>(map);
        if (!transparent_pair(fb))
            return false;
        map = mmap(nullptr, page, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
        if (map == MAP_FAILED)
            return false;
        tile = static_cast<uint32_t *>(map);
        return true;
    }
    void prepare(const uint8_t *rgb) {
        // (x,y) -> (x,H-1-y) -> (y,x). Transpose once per content change.
        for (int y0 = 0; y0 < H; y0 += 32)
            for (int x = 0; x < W; x++) {
                uint32_t *to = tile + x * H + y0;
                for (int j = 0; j < 32; j++) {
                    const uint8_t *p = rgb + 3 * ((y0 + j) * W + x);
                    to[j] = 0xff000000u | (uint32_t(p[0]) << 16) | (uint32_t(p[1]) << 8) | p[2];
                }
            }
    }
    void compose(uint32_t *dst, int rows) {
        // Hardware blends black at fractional alpha with the live video plane.
        const uint32_t tint = uint32_t(rows * 93 / 480) << 24;
        for (int x = 0; x < W; x++) {
            // As in shade.rs, slide the bottom of the sheet into the top
            // of the screen. Keep the lower portion of the app visible.
            std::memcpy(dst, tile + x * H + (H - rows), size_t(rows) * 4);
            std::fill_n(dst + rows, H - rows, tint);
            dst += H;
        }
    }
    bool show(const uint8_t *rgb, int rows, bool update) {
        if (!fb) {
            if (!acquire())
                return false;
            update = true;
        }
        if (update)
            prepare(rgb);
        int next = 1 - slot;
        wrote = true;
        compose(fb + next * N, rows);
        std::atomic_thread_fence(std::memory_order_seq_cst);
        return pan(next);
    }
};
Window surface;
uint64_t *report = nullptr;
void mark(int rows, int change) {
    if (!report)
        return;
    auto counts = pinea_display_counts();
    report[2] = counts >> 32;
    report[3] = uint32_t(counts);
    if (change > 0)
        report[4]++;
    if (change < 0)
        report[5]++;
    report[6] = rows;
}
} // namespace
API void pinea_stats_open() {
    if (report)
        return;
    const char *path = "/run/pineadesk/graphics24";
    int fd = open(path, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (fd < 0)
        return;
    uint64_t init[] = {24, (uint64_t)getpid(), 0, 0, 0, 0, 0};
    bool ready = write(fd, init, sizeof(init)) == sizeof(init);
    close(fd);
    if (!ready)
        return;
    fd = open(path, O_RDWR | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0)
        return;
    auto *v = mmap(nullptr, sizeof(init), PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    close(fd);
    if (v != MAP_FAILED)
        report = static_cast<uint64_t *>(v);
}
API void pinea_stats_sample() {
    if (report)
        mark(report[6], 0);
}
API int pinea_window_show(const uint8_t *rgb, size_t len, int rows, int update) {
    if (!rgb || len != N * 3 || rows <= 0 || rows > H)
        return 0;
    if (surface.show(rgb, rows, update)) {
        mark(rows, 1);
        return 1;
    }
    surface.close_all();
    mark(0, -1);
    return 0;
}
API void pinea_window_clear() {
    surface.close_all();
    mark(0, 0);
}
#ifdef SURFACE_TEST
#include <cassert>
#include <vector>
int main() {
    std::vector<uint32_t> pair(2 * N, 0);
    assert(transparent_pair(pair.data()));
    for (int i : {0, 1, 1023, 1024, N - 1, N, N + 1023, 2 * N - 1}) {
        for (uint32_t bit : {1u, 0x01000000u, 0x80000000u}) {
            pair[i] = bit;
            assert(!transparent_pair(pair.data()));
        }
        pair[i] = 0;
    }
    assert(transparent_pair(pair.data()));
    puts("PASS both full pages, block edges, RGB residue and alpha");
    std::vector<uint8_t> rgb(N * 3);
    for (size_t i = 0; i < rgb.size(); ++i)
        rgb[i] = uint8_t((i * 23) ^ (i >> 9));
    std::vector<uint32_t> tile(N), out(N);
    Window layer;
    layer.tile = tile.data();
    layer.prepare(rgb.data());
    for (int rows : {1, 11, 60, 219, 389, 479, 480}) {
        layer.compose(out.data(), rows);
        for (int y = 0; y < H; y++)
            for (int x = 0; x < W; x++) {
                uint32_t expected = uint32_t(rows * 93 / 480) << 24;
                if (y < rows) {
                    auto *s = rgb.data() + 3 * ((y + H - rows) * W + x);
                    expected = 0xff000000u | (s[0] << 16) | (s[1] << 8) | s[2];
                }
                // Decode according to the main channel, independent of tile order.
                const int flipped_y = H - 1 - y;
                const int physical_x = H - 1 - flipped_y, physical_y = x;
                assert(out[physical_y * H + physical_x] == expected);
            }
    }
    layer.tile = nullptr;
    puts("PASS seven AR24 layouts, every pixel, alpha, crop, orientation");
}
#endif
