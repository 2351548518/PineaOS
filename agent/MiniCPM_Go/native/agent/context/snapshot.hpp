#pragma once

// Read the host-published snapshots only. Never open a private SQLite database,
// follow a package reference, interpret a script, or use user input as a path.
#include <cjson/cJSON.h>
#include <algorithm>
#include <cerrno>
#include <chrono>
#include <cmath>
#include <cstring>
#include <fcntl.h>
#include <initializer_list>
#include <map>
#include <memory>
#include <set>
#include <stdexcept>
#include <string>
#include <sys/stat.h>
#include <unistd.h>
#include <utility>
#include <vector>

namespace goctx {
namespace detail {
using std::string;
using Json = std::unique_ptr<cJSON, decltype(&cJSON_Delete)>;
inline void check(bool ok) {
    if (!ok)
        throw std::invalid_argument("未获授权或上下文无效");
}
inline Json take_node(cJSON *x) {
    check(x != nullptr);
    return Json(x, cJSON_Delete);
}
inline Json object() {
    return take_node(cJSON_CreateObject());
}
inline Json array() {
    return take_node(cJSON_CreateArray());
}
inline Json quoted(const string &s) {
    return take_node(cJSON_CreateString(s.c_str()));
}
inline cJSON *at(const cJSON *j, const char *key) {
    return cJSON_GetObjectItemCaseSensitive(j, key);
}
inline string value(const cJSON *v) {
    check(cJSON_IsString(v) && v->valuestring && *v->valuestring);
    return v->valuestring;
}
inline int number(const cJSON *v, int min, int max) {
    check(cJSON_IsNumber(v) && v->valuedouble >= min && v->valuedouble <= max &&
          v->valuedouble == v->valueint);
    return v->valueint;
}
inline void add(Json &j, const char *key, Json v) {
    check(cJSON_AddItemToObject(j.get(), key, v.get()) != 0);
    v.release();
}
inline void add(Json &j, const char *key, const string &s) {
    add(j, key, quoted(s));
}
inline void add(Json &j, const char *key, int n) {
    add(j, key, take_node(cJSON_CreateNumber(n)));
}
inline void push(Json &a, Json v) {
    check(cJSON_AddItemToArray(a.get(), v.get()) != 0);
    v.release();
}
inline string dump(const Json &j) {
    std::unique_ptr<char, decltype(&cJSON_free)> p(cJSON_PrintUnformatted(j.get()), cJSON_free);
    check(p != nullptr);
    return p.get();
}
inline void fields(const cJSON *obj, std::initializer_list<string> allowed) {
    check(cJSON_IsObject(obj));
    std::set<string> seen;
    for (auto *x = obj->child; x; x = x->next)
        check(x->string && std::find(allowed.begin(), allowed.end(), x->string) != allowed.end() &&
              seen.emplace(x->string).second);
}
inline void id(const string &s) {
    check(!s.empty() && s.size() <= 18 && s.front() != '0' &&
          s.find_first_not_of("0123456789") == string::npos);
}

// Return the byte boundary of a Unicode scalar index. Snapshot JSON and the
// built-in files are UTF-8. Offsets count codepoints as in agent_skills.py.
inline size_t boundary(const string &s, size_t index, size_t pos = 0) {
    while (index && pos < s.size()) {
        const unsigned char b = s[pos++];
        unsigned n = b < 0x80                 ? 0
                     : b >= 0xc2 && b <= 0xdf ? 1
                     : b >= 0xe0 && b <= 0xef ? 2
                     : b >= 0xf0 && b <= 0xf4 ? 3
                                              : 4;
        check(n < 4 && pos + n <= s.size());
        if (n >= 2) {
            const unsigned char b2 = s[pos];
            check(!(b == 0xe0 && b2 < 0xa0) && !(b == 0xed && b2 >= 0xa0) &&
                  !(b == 0xf0 && b2 < 0x90) && !(b == 0xf4 && b2 >= 0x90));
        }
        while (n > 0) {
            check((s[pos++] & 0xc0) == 0x80);
            --n;
        }
        --index;
    }
    return pos;
}
inline string first(const string &s, size_t n) {
    return s.substr(0, boundary(s, n));
}
inline Json parsed(const string &s) {
    int depth = 0;
    bool quote = false;
    for (size_t i = 0; i < s.size(); ++i) {
        if (quote && s[i] == '\\')
            check(++i < s.size() && s.compare(i, 5, "u0000") != 0);
        else if (s[i] == '"')
            quote = !quote;
        else if (!quote && (s[i] == '{' || s[i] == '['))
            check(++depth <= 4);
        else if (!quote && (s[i] == '}' || s[i] == ']'))
            check(--depth >= 0);
    }
    check(!depth && !quote);
    return take_node(cJSON_ParseWithOpts(s.c_str(), nullptr, 1));
}

struct Fd {
    int fd;
    explicit Fd(int f) : fd(f) {}
    Fd(const Fd &) = delete;
    ~Fd() {
        if (fd >= 0)
            ::close(fd);
    }
};
inline int directory(int parent, const char *name) {
    int fd = ::openat(parent, name, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW);
    struct stat st{};
    if (fd >= 0 && !::fstat(fd, &st) && st.st_uid == 0 && !(st.st_mode & 0022))
        return fd;
    if (fd >= 0)
        ::close(fd);
    throw std::invalid_argument("内置技能目录无效");
}
inline string read_checked(int base, const string &name, size_t limit, mode_t mode,
                           bool optional = false, bool consume = false) {
    Fd file(::openat(base, name.c_str(), O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK));
    if (file.fd < 0 && optional && errno == ENOENT)
        return {};
    struct stat st{}, path{};
    check(file.fd >= 0 && !::fstat(file.fd, &st) && S_ISREG(st.st_mode) && st.st_nlink == 1 &&
          st.st_uid == 0 && (st.st_mode & 07777 & ~mode) == 0 && st.st_size > 0 &&
          size_t(st.st_size) <= limit);
    string s(static_cast<size_t>(st.st_size), '\0');
    for (size_t n = 0; n < s.size();) {
        auto k = ::read(file.fd, s.data() + n, s.size() - n);
        if (k < 0 && errno == EINTR)
            continue;
        check(k > 0);
        n += static_cast<size_t>(k);
    }
    check(!::fstatat(base, name.c_str(), &path, AT_SYMLINK_NOFOLLOW) && path.st_dev == st.st_dev &&
          path.st_ino == st.st_ino && path.st_nlink == 1 && path.st_size == st.st_size &&
          path.st_mode == st.st_mode && path.st_uid == 0);
    // A consumer must win removal of the very inode that supplied these bytes.
    // A concurrent revocation or a second worker cannot return this guide.
    if (consume)
        check(!::unlinkat(base, name.c_str(), 0) && !::fstat(file.fd, &st) && st.st_nlink == 0);
    check(s.find('\0') == string::npos && boundary(s, s.size()) == s.size());
    return s;
}
struct Snapshot {
    Json doc{nullptr, cJSON_Delete};
    bool enabled = true;
    const cJSON *items = nullptr;
    Snapshot(const string &sid, bool skills) {
        id(sid);
        string path = (skills ? "skills-shared-" : "memory-shared-") + sid + ".json";
        auto raw = read_checked(AT_FDCWD, path, skills ? 1572864 : 262144, 0640, true);
        if (raw.empty())
            return;
        doc = parsed(raw);
        fields(doc.get(), {"enabled", "items"});
        auto *e = at(doc.get(), "enabled");
        auto *rows = at(doc.get(), "items");
        check(cJSON_IsBool(e) && cJSON_IsObject(rows));
        enabled = cJSON_IsTrue(e);
        if (enabled)
            items = rows->child;
    }
};
inline size_t count(const string &s) {
    return std::count_if(s.begin(), s.end(), [](unsigned char c) { return (c & 0xc0) != 0x80; });
}
} // namespace detail
} // namespace goctx
