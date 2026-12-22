// Private mount namespace setup for the supported MaixCAM2 applications.
// This executable is not setuid. Paths and the program to launch are fixed.
#include <filesystem>
#include <fstream>
#include <openssl/evp.h>
#include <string>
#include <fcntl.h>
#include <sys/mman.h>
#include <sys/mount.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <unistd.h>
#include <cstdlib>
#include <cstdio>
#ifdef PINEA_TEST_FUNC
#include <linux/input.h>
#include <signal.h>
#include <sys/prctl.h>
#endif

namespace fs = std::filesystem;
using std::string;
namespace {
void require(bool ok, const char *why) {
    if (!ok) {
        std::fprintf(stderr, "Settings preparation failed: %s\n", why);
        std::exit(125);
    }
}
bool starts(const string &word, const char *prefix) {
    return word.rfind(prefix, 0) == 0;
}
void trusted(const fs::path &file, bool factory = false) {
    struct stat d{}, s{};
    require(!stat(file.parent_path().c_str(), &d) && !d.st_uid && !(d.st_mode & 0022) &&
                !lstat(file.c_str(), &s) && !s.st_uid && S_ISREG(s.st_mode) && s.st_nlink == 1 &&
                !(s.st_mode & (factory && !s.st_gid ? 06002 : 06022)) && fs::canonical(file) == file,
            "unsafe program");
}
void pinned(const fs::path &file, const char *expected) {
    trusted(file, true);
    int fd = open(file.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    struct stat s{};
    require(fd >= 0 && !fstat(fd, &s) && s.st_size > 0 && s.st_size <= 8 * 1024 * 1024,
            "invalid binary");
    void *p = mmap(nullptr, s.st_size, PROT_READ, MAP_PRIVATE, fd, 0);
    unsigned char out[EVP_MAX_MD_SIZE]{};
    unsigned int n = 0;
    require(p != MAP_FAILED && EVP_Digest(p, s.st_size, out, &n, EVP_sha256(), nullptr) && n == 32,
            "digest");
    munmap(p, s.st_size);
    close(fd);
    char hex[65]{};
    for (unsigned i = 0; i < n; ++i)
        std::snprintf(hex + 2 * i, 3, "%02x", out[i]);
    require(string(hex) == expected, "unsupported version");
}
bool masked(const fs::path &p) {
    struct stat dev{}, blank{};
    return !stat(p.c_str(), &dev) && !stat("/dev/null", &blank) && S_ISCHR(dev.st_mode) &&
           dev.st_dev == blank.st_dev && dev.st_ino == blank.st_ino && dev.st_rdev == blank.st_rdev;
}
void mask(const fs::path &p) {
    require(!mount("/dev/null", p.c_str(), nullptr, MS_BIND, nullptr) && masked(p),
            "cannot isolate device");
}
// An inherited, per-launch FIFO carries ONLY contacts that the shell has
// released to this application. Never write to or open the physical device.
// The mount and its validation precede exec; no application code runs here.
void private_touch(int fd, bool probe) {
    const fs::path base = "/run/pineadesk";
    const fs::path path = fs::read_symlink("/proc/self/fd/" + std::to_string(fd));
    const auto dir = path.parent_path();
    const char *device = "/dev/input/event1";
    struct stat parent{}, root{}, stream{}, original{}, under{}, bound{};
    const int flags = fcntl(fd, F_GETFL);
    const auto folder = dir.filename().string();
    require(path.filename() == "events" && dir.parent_path() == base &&
                starts(folder, "native-input-") && folder.size() > 13 && folder.size() <= 80 &&
                fs::canonical(path) == path && !lstat(base.c_str(), &root) && !root.st_uid &&
                S_ISDIR(root.st_mode) && !(root.st_mode & 0077) && !lstat(dir.c_str(), &parent) &&
                !parent.st_uid && S_ISDIR(parent.st_mode) && !(parent.st_mode & 0077),
            "private input path");
    require(flags >= 0 && (flags & O_ACCMODE) == O_RDWR && (flags & O_NONBLOCK) &&
                !fstat(fd, &stream) && S_ISFIFO(stream.st_mode) && !stream.st_uid &&
                stream.st_nlink == 1 && (stream.st_mode & 07777) == 0600 &&
                !lstat(path.c_str(), &original) && stream.st_dev == original.st_dev &&
                stream.st_ino == original.st_ino,
            "private input channel");
    std::ifstream name("/sys/class/input/event1/device/name");
    std::string value;
    require(std::getline(name, value) && value == "hyn_ts" && !lstat(device, &under) &&
                S_ISCHR(under.st_mode) && (probe ? masked(device) : major(under.st_rdev) == 13),
            "unexpected touchscreen");
    require(!mount(path.c_str(), device, nullptr, MS_BIND, nullptr) &&
                !mount(nullptr, device, nullptr,
                       MS_BIND | MS_REMOUNT | MS_RDONLY | MS_NOEXEC | MS_NOSUID | MS_NODEV, nullptr) &&
                !lstat(device, &bound) && S_ISFIFO(bound.st_mode) && bound.st_dev == stream.st_dev &&
                bound.st_ino == stream.st_ino,
            "touch mount");
    require(close(fd) == 0, "close child input writer");
}
void isolate(bool probe) {
    const auto parent = "/proc/" + std::to_string(getppid()) + "/ns/mnt";
    require(fs::equivalent("/proc/1/ns/mnt", parent) && !fs::equivalent(parent, "/proc/self/ns/mnt"),
            "private namespace required");
    std::ifstream mounts("/proc/self/mountinfo");
    string row;
    unsigned rows = 0;
    while (std::getline(mounts, row)) {
        require(row.find(" shared:") == string::npos, "shared mount");
        ++rows;
    }
    require(rows && mounts.eof(), "mount inspection");
    const fs::path pwm = "/sys/class/pwm";
    require(
        !mount("tmpfs", pwm.c_str(), "tmpfs", MS_NODEV | MS_NOEXEC | MS_NOSUID, "size=64k,mode=700"),
        "temporary backlight");
    fs::create_directories(pwm / "pwmchip0/pwm3");
    for (auto name : {"export", "unexport", "pwm3/enable", "pwm3/duty_cycle", "pwm3/period"}) {
        std::ofstream f(pwm / "pwmchip0" / name);
        f << "0";
        f.close();
        require(f.good(), "temporary pwm file");
    }
    for (const auto &d : fs::directory_iterator("/dev")) {
        if (d.is_symlink() || !d.is_character_file())
            continue;
        string n = d.path().filename();
        bool hide = starts(n, "vo_") || starts(n, "fb") || (probe && n == "ttyS4");
#ifndef PINEA_SENSOR
        hide = hide || n == "mem" || starts(n, "ax_") || starts(n, "i2c-") || starts(n, "video");
#endif
        if (hide)
            mask(d.path());
    }
    if (probe) {
        // An off-screen trial must not read user photos or build thumbnails.
        for (const char *folder : {"/maixapp/share/picture", "/maixapp/share/video"}) {
            if (!fs::exists(folder))
                continue;
            require(fs::canonical(folder) == folder &&
                        !mount("tmpfs", folder, "tmpfs", MS_NODEV | MS_NOEXEC | MS_NOSUID,
                               "size=128k,mode=700"),
                    "probe media isolation");
        }
        for (const auto &d : fs::directory_iterator("/dev/input"))
            if (!d.is_symlink() && d.is_character_file() && starts(d.path().filename(), "event"))
                mask(d.path());
        require(masked("/dev/input/event1") && masked("/dev/ttyS4"), "probe input isolation");
#ifdef PINEA_TEST_FUNC
        // Only a throwaway test build can press Back in a private empty UI.
        // The writer uses a FIFO in its private tmpfs, never the system button.
        auto fifo = pwm / "func-fixture";
        struct stat synthetic{}, bound{};
        require(!mkfifo(fifo.c_str(), 0600) &&
                    !mount(fifo.c_str(), "/dev/input/event1", nullptr, MS_BIND, nullptr) &&
                    !stat(fifo.c_str(), &synthetic) && !stat("/dev/input/event1", &bound) &&
                    synthetic.st_dev == bound.st_dev && synthetic.st_ino == bound.st_ino,
                "fake key mount");
        int pipe = open(fifo.c_str(), O_RDWR | O_CLOEXEC | O_NONBLOCK | O_NOFOLLOW);
        struct stat meta{};
        require(pipe >= 0 && !fstat(pipe, &meta) && S_ISFIFO(meta.st_mode), "test pipe");
        const pid_t parent = getpid();
        pid_t p = fork();
        require(p != -1, "test timer");
        if (!p) {
            if (prctl(PR_SET_PDEATHSIG, SIGKILL) || getppid() != parent)
                _exit(0);
            for (int fd = 3; fd < 1024; fd++)
                if (fd != pipe)
                    close(fd);
            usleep(1920000);
            for (int v : {1, 0}) {
                // MaixCAM2's documented fallback when EVIOCGABS is absent
                // uses an X maximum of 368. (343,32) becomes UI (32,24).
                input_event events[4]{};
                events[0].type = EV_ABS;
                events[0].code = ABS_MT_POSITION_X;
                events[0].value = 343;
                events[1].type = EV_ABS;
                events[1].code = ABS_MT_POSITION_Y;
                events[1].value = 32;
                events[2].type = EV_KEY;
                events[2].code = BTN_TOUCH;
                events[2].value = v;
                if (write(pipe, events, sizeof events) != sizeof events)
                    _exit(2);
                usleep(115000);
            }
            _exit(0);
        }
        close(pipe);
#endif
    }
    require(masked("/dev/fb0") && masked("/dev/vo_layer0"), "display isolation");
#ifndef PINEA_SENSOR
    require(masked("/dev/ax_sys"), "accelerator isolation");
#endif
}
int number(char *s) {
    char *end = nullptr;
    long n = strtol(s, &end, 10);
    require(n >= 3 && n < 65536 && end && !*end, "missing descriptor");
    return int(n);
}
} // namespace
int main(int argc, char **argv) try {
    require(!getuid() && !geteuid() && (argc == 6 || argc == 7), "host only");
    const string mode = argv[1];
    const auto here = fs::canonical("/proc/self/exe").parent_path();
    const bool stage = starts(here, "/root/pinea-") && here.filename() == "native";
    require(stage || here == "/maixapp/apps/pinea_desk", "deployment path");
    require(mode == "live" || (stage && (mode == "smoke" || mode == "offline")), "unknown mode");
#ifdef PINEA_TEST_FUNC
    require(stage && mode == "offline" && argc == 6, "temporary test only");
#endif
    const int frame = number(argv[2]), link = number(argv[3]);
    const int seals = fcntl(frame, F_GET_SEALS);
    int type = 0;
    socklen_t length = sizeof(type);
    require(frame != link && seals >= 0 && (seals & F_SEAL_SHRINK) && (seals & F_SEAL_GROW) &&
                !getsockopt(link, SOL_SOCKET, SO_TYPE, &type, &length) && type == SOCK_SEQPACKET,
            "display channel");
    const string app = argv[4];
#ifdef PINEA_TEST_FUNC
    require(app == "find_blobs" || app == "photos", "no business actions in test");
#endif
    const fs::path target = fs::path("/maixapp/apps") / app / app;
#ifdef PINEA_SENSOR
    require(mode != "smoke" && (app == "classifier" || app == "camera" || app == "detector" ||
                                app == "line_tracking" || app == "find_blobs" ||
                                app == "thermal_camera" || app == "tof_camera"),
            "unknown sensor app");
    const fs::path adapter = here / "libcamera_vo.so";
#else
    require(app == "settings" || app == "app_store" || app == "photos", "unsupported application");
    const fs::path adapter = here / "libsettings_vo.so";
#endif
    const char *loader = "/lib/ld-linux-aarch64.so.1";
    // The root-owned host supplies its version pin. Verify it again inside
    // the namespace so an OTA between confirmation and exec fails closed.
    pinned(target, argv[5]);
    pinned(fs::canonical("/usr/lib/libmaixcam_lib.so"),
           "2876080212943be74da849129ee4d1ab1a3446b982f76a8c5ddcdb00cc99b379");
    trusted(adapter);
    isolate(mode != "live");
    if (argc == 7) {
        const int touch = number(argv[6]);
        require(mode != "smoke" && touch != frame && touch != link, "unexpected input descriptor");
        private_touch(touch, mode != "live");
        // A managed preview keeps the firmware's default serial listener in
        // the desktop. Only an explicit full launch may use the physical UART.
        if (mode == "live")
            mask("/dev/ttyS4");
    }
    require(!clearenv() && !setenv("PATH", "/usr/local/bin:/usr/bin:/bin", 1) &&
                !setenv("HOME", "/root", 1) && !setenv("LANG", "C.UTF-8", 1) &&
                !setenv("PINEA_RGB_FD", argv[2], 1) && !setenv("PINEA_LINK_FD", argv[3], 1) &&
                !setenv("LD_LIBRARY_PATH", "/usr/local/lib:/usr/lib:/opt/lib:/opt/usr/lib:/soc/lib", 1),
            "environment");
    if (mode == "smoke") {
        auto smoke = here / "vo_smoke";
        trusted(smoke);
        execl(smoke.c_str(), smoke.c_str(), nullptr);
    } else {
        fs::current_path(target.parent_path());
        execl(loader, loader, "--preload", adapter.c_str(), target.c_str(), nullptr);
    }
    return 126;
} catch (const std::exception &failure) {
    std::fprintf(stderr, "Settings preparation failed: %s\n", failure.what());
    return 125;
}
