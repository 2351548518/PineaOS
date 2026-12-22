#pragma once
#include "program.hpp"
#include <algorithm>
#include <cerrno>
#include <dirent.h>
#include <fcntl.h>
#include <memory>
#include <sys/file.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <unistd.h>

namespace sandbox {
namespace detail {
constexpr size_t fileLimit = 48000;
struct Fd {
    int fd;
    explicit Fd(int n) : fd(n) {
        require(n >= 0, "无法打开工作区或文件");
    }
    Fd(const Fd &) = delete;
    Fd &operator=(const Fd &) = delete;
    ~Fd() {
        if (fd >= 0)
            ::close(fd);
    }
};
inline bool utf8(const string &s) {
    for (size_t i = 0; i < s.size();) {
        unsigned char c = s[i++];
        if (c < 128) {
            if ((c < 32 && c != '\n' && c != '\r' && c != '\t') || c == 127)
                return false;
            continue;
        }
        if (c < 194 || c > 244)
            return false;
        unsigned n = c < 224 ? 1 : c < 240 ? 2 : 3;
        if (i + n > s.size())
            return false;
        unsigned char d = s[i];
        if ((c == 224 && d < 160) || (c == 237 && d >= 160) || (c == 240 && d < 144) ||
            (c == 244 && d >= 144))
            return false;
        while (n--)
            if ((s[i++] & 192) != 128)
                return false;
    }
    return true;
}
inline string lower(string s) {
    for (char &c : s)
        if (c >= 'A' && c <= 'Z')
            c += 32;
    return s;
}
inline bool validName(const string &s, bool ephemeralScript = false) {
    if (s.empty() || s.size() > 124 || !utf8(s) || s[0] == '.' || s[0] == '-' ||
        s.find("..") != string::npos)
        return false;
    for (unsigned char c : s)
        if (c < 128 && !(c >= '0' && c <= '9') && !(c >= 'a' && c <= 'z') && !(c >= 'A' && c <= 'Z') &&
            c != '.' && c != '-' && c != '_')
            return false;
    auto word = lower(s);
    for (auto protectedName : {"agents.md", "claude.md", "skill.md", "memory.md"})
        if (word == protectedName)
            return false;
    for (auto fragment : {"password", "passwd", "private_key", "secret", "api_key", "api-key", "apikey",
                          "credential", "token", "id_rsa", "私钥", "密钥", "密码"})
        if (word.find(fragment) != string::npos)
            return false;
    const auto dot = word.rfind('.');
    if (dot == string::npos)
        return false;
    const string ext = word.substr(dot);
    return ext == ".txt" || ext == ".md" || ext == ".csv" || ext == ".log" || ext == ".json" ||
           ext == ".py" || ext == ".cpp" || ext == ".h" || (ephemeralScript && ext == ".sh");
}
struct Entry {
    string name;
    size_t size;
};
class Workspace {
    Fd root;
    static bool normal(const struct stat &st) {
        return S_ISREG(st.st_mode) && st.st_uid == geteuid() && st.st_nlink == 1 && st.st_size >= 0 &&
               st.st_size <= off_t(fileLimit);
    }
    bool statFile(const string &name, struct stat &st) const {
        return ::fstatat(root.fd, name.c_str(), &st, AT_SYMLINK_NOFOLLOW) == 0 && normal(st);
    }
    static bool same(const struct stat &a, const struct stat &b) {
        return a.st_dev == b.st_dev && a.st_ino == b.st_ino && a.st_size == b.st_size &&
               a.st_ctim.tv_sec == b.st_ctim.tv_sec && a.st_ctim.tv_nsec == b.st_ctim.tv_nsec;
    }

  public:
    explicit Workspace(int dirfd)
        : root(::openat(dirfd, ".", O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW)) {
        struct stat st{};
        require(dirfd >= 0 && geteuid() != 0 && !::fstat(root.fd, &st) && st.st_uid == geteuid() &&
                    !(st.st_mode & 0022),
                "请使用普通用户的独立工作区");
    }
    int dir() const {
        return root.fd;
    }
    vector<Entry> list() const {
        Fd dir(::openat(root.fd, ".", O_DIRECTORY | O_RDONLY | O_CLOEXEC | O_NOFOLLOW));
        DIR *p = ::fdopendir(dir.fd);
        require(p != nullptr, "无法枚举工作区");
        dir.fd = -1;
        struct Close {
            void operator()(DIR *d) const {
                ::closedir(d);
            }
        };
        std::unique_ptr<DIR, Close> stream(p);
        vector<Entry> entries;
        for (int count = 0;; ++count) {
            errno = 0;
            auto item = ::readdir(p);
            if (!item) {
                require(errno == 0, "读取目录失败");
                break;
            }
            require(count < 1024, "工作区目录项过多");
            string name = item->d_name;
            struct stat st{};
            if (validName(name) && statFile(name, st)) {
                require(entries.size() < 120, "工作区可见文件超过 120 个");
                entries.push_back({name, size_t(st.st_size)});
            }
        }
        std::sort(entries.begin(), entries.end(),
                  [](const Entry &a, const Entry &b) { return a.name < b.name; });
        return entries;
    }
    string read(const string &name, struct stat *stamp = nullptr) const {
        struct stat before{}, opened{}, after{};
        require(validName(name) && statFile(name, before), "请指定工作区内可读的普通文本文件");
        Fd file(::openat(root.fd, name.c_str(), O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK));
        require(!::fstat(file.fd, &opened) && normal(opened) && same(before, opened), "文件已变化");
        string content(size_t(opened.st_size), '\0');
        for (size_t n = 0; n < content.size();) {
            auto got = ::read(file.fd, content.data() + n, content.size() - n);
            if (got < 0 && errno == EINTR)
                continue;
            require(got > 0, "文件未完整读取");
            n += size_t(got);
        }
        require(statFile(name, after) && same(after, opened) && utf8(content),
                "文件已变化或不是 UTF-8 文本");
        if (stamp)
            *stamp = opened;
        return content;
    }
    size_t write(const string &name, const string &op, const string &body,
                 const string &original) const {
        require(validName(name) && body.size() <= fileLimit && utf8(body), "文件名、大小或正文不合法");
        require(!::flock(root.fd, LOCK_EX | LOCK_NB), "工作区正忙");
        struct stat existing{};
        string data = body;
        if (op == "create") {
            require(list().size() < 120, "最多创建 120 个文件");
        } else {
            auto previous = read(name, &existing);
            if (op == "append")
                data = previous + "\n" + body;
            else
                require(op == "replace" && original == previous, "原文已变化，未覆盖");
        }
        require(data.size() <= fileLimit, "文件超过 48000 字节");
        auto temp = ".edit-" + std::to_string(getpid()) + "-" +
                    std::to_string(std::chrono::steady_clock::now().time_since_epoch().count());
        Fd file(::openat(root.fd, temp.c_str(), O_WRONLY | O_CREAT | O_CLOEXEC | O_EXCL | O_NOFOLLOW,
                         0600));
        try {
            for (size_t n = 0; n < data.size();) {
                auto wrote = ::write(file.fd, data.data() + n, data.size() - n);
                if (wrote < 0 && errno == EINTR)
                    continue;
                require(wrote > 0, "无法完整写入文件");
                n += size_t(wrote);
            }
            struct stat opened{}, current{};
            require(!::fsync(file.fd) && !::fstat(file.fd, &opened) && normal(opened) &&
                        statFile(temp, current) && same(current, opened),
                    "暂存文件写入失败");
            if (op == "create") {
#ifdef SYS_renameat2
                require(!::syscall(SYS_renameat2, root.fd, temp.c_str(), root.fd, name.c_str(), 1U),
                        "文件已存在或系统不支持无覆盖创建");
#else
                require(false, "不支持无覆盖创建");
#endif
            } else {
                require(statFile(name, current) && same(current, existing), "原文件已变化");
                require(!::renameat(root.fd, temp.c_str(), root.fd, name.c_str()), "保存未完成");
            }
        } catch (...) {
            ::unlinkat(root.fd, temp.c_str(), 0);
            throw;
        }
        require(::fsync(root.fd) == 0 && read(name) == data, "已提交但未能核对，先读取再决定是否重试");
        return data.size();
    }
};
} // namespace detail
} // namespace sandbox
