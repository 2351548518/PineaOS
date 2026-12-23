#pragma once
#include "app_profiles.hpp"
#include <cerrno>
#include <fcntl.h>
#include <unistd.h>
#include <sys/stat.h>
#include <map>
#include <set>
#include <sstream>
#include <string>
#include <string_view>
#include <utility>

namespace board_env {
namespace detail {
struct FD {
    int fd;
    explicit FD(int n) : fd(n) {}
    FD(const FD &) = delete;
    ~FD() {
        if (fd >= 0)
            close(fd);
    }
};
inline string strip(const string &x) {
    auto l = x.find_first_not_of(" \r\t\n");
    return l == string::npos ? string() : x.substr(l, x.find_last_not_of(" \r\t\n") - l + 1);
}

inline string lower(string s) {
    for (auto &c : s)
        if (c >= 'A' && c <= 'Z')
            c += 'a' - 'A';
    return s;
}
inline bool validId(const string &s) {
    if (s.empty() || s.size() > 255 || s.front() == '-' ||
        s.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-") !=
            string::npos)
        return false;
    auto k = lower(s);
    return k != "basic" && k != "launcher" && k != "pinea_desk";
}

// Only single-line, bounded public display text. Never project paths, markup,
// control characters (including bidi overrides), option keys or executable strings.
inline bool displayText(const string &s, size_t limit) {
    if (s.empty() || s.size() > limit)
        return false;
    for (size_t i = 0; i < s.size();) {
        unsigned char c = s[i++];
        if (c < 128) {
            if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z')) &&
                std::string_view(" .,+_-()!&").find(c) == std::string_view::npos)
                return false;
            continue;
        }
        if (c < 0xe0 || c > 0xef || i + 2 > s.size())
            return false;
        unsigned char b = s[i++], d = s[i++];
        if ((b & 192) != 128 || (d & 192) != 128)
            return false;
        unsigned u = ((c & 15) << 12) | ((b & 63) << 6) | (d & 63);
        if (!((u >= 0x3400 && u <= 0x9fff) || (u >= 0x3040 && u <= 0x30ff) ||
              (u >= 0xac00 && u <= 0xd7af) || u == 0xff0c || u == 0x3002 || u == 0x3001 ||
              u == 0xff08 || u == 0xff09))
            return false;
    }
    return true;
}
inline bool trusted(const struct stat &st) {
    return !st.st_uid && !(st.st_mode & 0022);
}
inline string stamp(const struct stat &st) {
    return std::to_string(st.st_dev) + "." + std::to_string(st.st_ino) + "." +
           std::to_string(st.st_ctim.tv_sec) + "." + std::to_string(st.st_ctim.tv_nsec);
}
inline string contents(int root) {
    FD f(openat(root, "app.info", O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC));
    struct stat st{}, now{};
    if (f.fd < 0 || fstat(f.fd, &st) || !S_ISREG(st.st_mode) || st.st_size <= 0 || st.st_size > 262144)
        return {};
    string bytes(size_t(st.st_size), '\0');
    for (size_t n = 0; n < bytes.size();) {
        auto k = ::read(f.fd, bytes.data() + n, bytes.size() - n);
        if (k < 0 && errno == EINTR)
            continue;
        if (k <= 0)
            return {};
        n += size_t(k);
    }
    if (bytes.find('\0') != string::npos || fstatat(root, "app.info", &now, AT_SYMLINK_NOFOLLOW) ||
        stamp(st) != stamp(now) || st.st_size != now.st_size)
        return {};
    if (bytes.rfind("\xef\xbb\xbf", 0) == 0)
        bytes.erase(0, 3);
    return bytes;
}
struct Section {
    string id, cmd;
    Names fields;
    string localized(const string &key, size_t limit) const {
        for (auto suffix : {"[zh]", "[zh-cn]", ""}) {
            auto it = fields.find(key + suffix);
            if (it != fields.end() && displayText(it->second, limit))
                return it->second;
        }
        return {};
    }
};
// Same section boundaries, first-ID-wins rule and entry precedence as
// PineaDesk/app/registry.py. A malformed section cannot edit its neighbour.
template <class Emit> void sections(const string &bytes, Emit emit) {
    std::istringstream in(bytes);
    string line;
    std::set<string> seen;
    Section item;
    while (std::getline(in, line)) {
        auto part = strip(line);
        if (part.empty() || part[0] == '#' || part[0] == ';')
            continue;
        if (part[0] == '[') {
            if (!item.id.empty())
                emit(item);
            item = {};
            auto end = part.find(']');
            if (end == string::npos)
                continue;
            auto tail = strip(part.substr(end + 1)), id = part.substr(1, end - 1);
            if ((tail.empty() || tail[0] == '#' || tail[0] == ';') && validId(id) &&
                seen.insert(id).second)
                item.id = id;
        } else if (!item.id.empty()) {
            auto eq = part.find('=');
            if (eq == string::npos)
                continue;
            auto key = lower(strip(part.substr(0, eq))), val = strip(part.substr(eq + 1));
            if (key == "exec")
                item.cmd = val;
            if (key == "name" || key == "name[zh]" || key == "name[zh-cn]" || key == "desc" ||
                key == "desc[zh]" || key == "desc[zh-cn]")
                item.fields[key] = val;
        }
    }
    if (!item.id.empty())
        emit(item);
}

struct Entry {
    string name, description, identity;
    bool restricted = false, sdk = false;
};
// The deployer switches versions with /opt/pineacam/apps16 -> <release>.
// Permit only a root-owned link to a single sibling in that same protected
// directory. Never follow a package-controlled link or resolve an absolute path.
inline int sdkDirectory(const char *path) {
    constexpr int flags = O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW;
    if (!path)
        return -1;
    int dir = open(path, flags);
    if (dir >= 0)
        return dir;
    auto location = string(path);
    auto cut = location.rfind('/');
    if (cut == string::npos)
        return -1;
    FD parent(open(location.substr(0, cut).c_str(), flags));
    auto link = location.substr(cut + 1);
    struct stat st{};
    if (parent.fd < 0 || fstat(parent.fd, &st) || !trusted(st) ||
        fstatat(parent.fd, link.c_str(), &st, AT_SYMLINK_NOFOLLOW) || !S_ISLNK(st.st_mode) || st.st_uid)
        return -1;
    char target[256]{};
    auto n = readlinkat(parent.fd, link.c_str(), target, sizeof(target));
    if (n <= 0 || size_t(n) >= sizeof(target) || string(target) == "." || string(target) == ".." ||
        string(target).find('/') != string::npos)
        return -1;
    return openat(parent.fd, target, flags);
}
inline string sdkIdentity(int sdk, const string &id) {
    if (sdk < 0 || id.size() > 42 ||
        id.find_first_not_of("abcdefghijklmnopqrstuvwxyz0123456789_") != string::npos)
        return {};
    FD dir(openat(sdk, id.c_str(), O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC));
    struct stat st{};
    if (dir.fd < 0 || fstat(dir.fd, &st) || !trusted(st) ||
        !fstatat(dir.fd, "disabled", &st, AT_SYMLINK_NOFOLLOW) || errno != ENOENT ||
        fstatat(dir.fd, "libapp.so", &st, AT_SYMLINK_NOFOLLOW) || !S_ISREG(st.st_mode) ||
        !trusted(st) || st.st_size <= 0)
        return {};
    return stamp(st);
}
inline Entry inspect(int root, int sdk, const Section &item) {
    const auto &id = item.id;
    auto &cmd = item.cmd;
    if (!cmd.empty() && cmd != "main.sh" && cmd != "main.py" && cmd != id)
        return {};
    FD dir(openat(root, id.c_str(), O_RDONLY | O_CLOEXEC | O_DIRECTORY | O_NOFOLLOW));
    bool denied = dir.fd < 0 && errno == EACCES;
    auto fallback = packageName(id);
    string identity;
    struct stat st{};
    if (dir.fd >= 0)
        for (const auto &file : {string("main.sh"), string("main.py"), id}) {
            if (!cmd.empty() && cmd != file)
                continue;
            if (!fstatat(dir.fd, file.c_str(), &st, AT_SYMLINK_NOFOLLOW)) {
                if (S_ISREG(st.st_mode)) {
                    identity = file + ":" + stamp(st);
                    break;
                }
            } else if (errno == EACCES)
                denied = true;
        }
    if (identity.empty()) {
        if (!denied || fallback.empty() || cmd.empty() ||
            fstatat(root, id.c_str(), &st, AT_SYMLINK_NOFOLLOW) || !S_ISDIR(st.st_mode) || !trusted(st))
            return {};
        return {fallback, {}, cmd + ":" + stamp(st), true, false};
    }
    auto name = item.localized("name", 96);
    if (name.empty())
        name = fallback.empty() ? id : fallback;
    auto sdkStamp = sdkIdentity(sdk, id);
    return {name, fallback.empty() ? item.localized("desc", 180) : string{}, identity + ":" + sdkStamp,
            false, !sdkStamp.empty()};
}
} // namespace detail
} // namespace board_env
