// PineaCAM AX630C. Query fixed public paths only, never open an endpoint.
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <system_error>
#ifdef _WIN32
#define NOMINMAX
#include <windows.h>
#endif

namespace {
namespace fs = std::filesystem;
struct Node {
    const char *name;
    const char *path;
};

// See README.md for the consumers. These are capabilities, not a required set.
constexpr Node nodes[] = {
    {"display", "/dev/fb0"},
    {"touch", "/dev/input/event1"},
    {"vo", "/proc/ax_proc/vo/display_status"},
    {"vo-layer", "/proc/ax_proc/vo/layer_status"},
    {"brightness", "/sys/class/pwm/pwmchip0/pwm3/duty_cycle"},
    {"mipi", "/dev/ax_mipi_rx"},
    {"isp", "/proc/ax_proc/isp/status"},
    {"npu", "/dev/npu"},
    {"npu-clock", "/sys/class/devfreq/3800000.ax_npu/cur_freq"},
    {"sound", "/sys/class/sound/card0"},
    {"wifi", "/sys/class/net/wlan0"},
    {"bluetooth", "/sys/class/bluetooth/hci0"},
    {"battery", "/sys/class/power_supply/cw2015-battery/uevent"},
    {"thermal", "/sys/class/thermal/thermal_zone0/temp"},
    {"cpu-clock", "/sys/devices/system/cpu/cpufreq/policy0/scaling_cur_freq"},
    {"uart", "/dev/ttyS2"},
};
constexpr unsigned count = sizeof(nodes) / sizeof(nodes[0]);
enum class State { present, missing, unknown };

State inspect(const fs::path &path, bool fixture, bool must_be_dir = false) {
    std::error_code ec;
    // sysfs class entries on Linux are normally symbolic links. In a test tree
    // never follow a link to a target outside the fixture.
    auto info = fixture ? fs::symlink_status(path, ec) : fs::status(path, ec);
    if (info.type() == fs::file_type::not_found)
        return State::missing;
    if (ec || !fs::exists(info) || fs::is_symlink(info))
        return State::unknown;
#ifdef _WIN32
    auto attr = GetFileAttributesW(path.c_str());
    if (attr == INVALID_FILE_ATTRIBUTES || (attr & FILE_ATTRIBUTE_REPARSE_POINT))
        return State::unknown;
#endif
    if (must_be_dir && !fs::is_directory(info))
        return State::unknown;
    return State::present;
}

State check(const Node &node, const fs::path &root) {
    if (root.empty())
        return inspect(node.path, false);
    auto path = root;
    const fs::path relative(node.path + 1);
    for (auto it = relative.begin(); it != relative.end();) {
        path /= *it++;
        State state = inspect(path, true, it != relative.end());
        if (state != State::present)
            return state;
    }
    return State::present;
}

struct Report {
    unsigned present = 0, missing = 0, unknown = 0;
    int code(bool strict) const {
        if (unknown)
            return 2;
        return strict && missing ? 1 : 0;
    }
};

template <class Query> Report survey(Query query, bool print) {
    Report report;
    for (const Node &node : nodes) {
        const char *status = "unknown";
        switch (query(node)) {
            case State::present:
                ++report.present;
                status = "present";
                break;
            case State::missing:
                ++report.missing;
                status = "missing";
                break;
            case State::unknown:
                ++report.unknown;
                break;
        }
        if (print)
            std::printf("%s\t%s\t%s\n", node.name, status, node.path);
    }
    if (print)
        std::printf("summary present=%u missing=%u unknown=%u total=%u\n", report.present,
                    report.missing, report.unknown, count);
    return report;
}

// No fixture files or device access. Also check the inventory for duplicates.
int self_test() {
    for (const Node &node : nodes) {
        if ((std::strncmp(node.path, "/dev/", 5) && std::strncmp(node.path, "/sys/", 5) &&
             std::strncmp(node.path, "/proc/ax_proc/", 14)) ||
            std::strstr(node.path, ".."))
            return 2;
        for (const Node &peer : nodes)
            if (&node != &peer &&
                (!std::strcmp(node.name, peer.name) || !std::strcmp(node.path, peer.path)))
                return 2;
    }
    auto full = survey([](const Node &) { return State::present; }, false);
    auto empty = survey([](const Node &) { return State::missing; }, false);
    auto mixed =
        survey([](const Node &n) { return &n == nodes ? State::present : State::missing; }, false);
    auto blocked = survey([](const Node &) { return State::unknown; }, false);
    if (full.present != count || full.code(true) || empty.missing != count || empty.code(false) ||
        empty.code(true) != 1 || mixed.present != 1 || mixed.missing + 1 != count ||
        blocked.unknown != count || blocked.code(false) != 2)
        return 2;
    std::printf("PASS %u nodes, 4 synthetic surveys\n", count);
    return 0;
}

int usage() {
    std::fputs("pinea-drivers [--root DIRECTORY] [--strict] | --self-test\n", stderr);
    return 2;
}
} // namespace

int main(int argc, char **argv) {
    if (argc == 2 && !std::strcmp(argv[1], "--self-test"))
        return self_test();
    bool strict = false;
    fs::path root;
    for (int i = 1; i < argc; ++i) {
        if (!std::strcmp(argv[i], "--strict") && !strict)
            strict = true;
        else if (!std::strcmp(argv[i], "--root") && root.empty() && ++i < argc && *argv[i])
            root = argv[i];
        else
            return usage();
    }
#ifndef __linux__
    if (root.empty())
        return usage();
#endif
    if (!root.empty()) {
        // Reject links in the supplied root too. Do not silently use the host.
        std::error_code ec;
        root = fs::absolute(root, ec).lexically_normal();
        if (ec || root.empty() || root == root.root_path())
            return usage();
#ifdef _WIN32
        if (root.root_name().native().rfind(L"\\\\", 0) == 0)
            return usage();
#endif
        auto path = root.root_path();
        for (const auto &component : root.relative_path()) {
            path /= component;
            if (inspect(path, true, true) != State::present) {
                std::fputs("Simulation root must be an accessible local directory without links.\n",
                           stderr);
                return 2;
            }
        }
    }
    return survey([&](const Node &node) { return check(node, root); }, true).code(strict);
}
