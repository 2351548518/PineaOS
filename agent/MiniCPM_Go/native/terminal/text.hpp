#pragma once
#include <algorithm>
#include <array>
#include <cerrno>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <ctime>
#include <dirent.h>
#include <fcntl.h>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <limits>
#include <map>
#include <memory>
#include <optional>
#include <sstream>
#include <stdexcept>
#include <string>
#include <string_view>
#include <sys/stat.h>
#include <sys/statvfs.h>
#include <sys/wait.h>
#include <unistd.h>
#include <utility>
#include <vector>
#include <cjson/cJSON.h>
#include <openssl/evp.h>

namespace term {
using namespace std;
using Args = vector<string>;
constexpr size_t file_limit = 48000, pipe_limit = 64000, output_limit = 6000;

struct Error {
    string message;
};
inline void require(bool ok, const string &message = "格式、数值或参数错误，请检查输入") {
    if (!ok)
        throw Error{message};
}
inline void io(bool ok) {
    require(ok, "文件不可读、目录已变化或系统指标暂不可用");
}
inline bool digit(char c) {
    return c >= '0' && c <= '9';
}
inline bool digits(string_view s) {
    return !s.empty() && all_of(s.begin(), s.end(), digit);
}
inline bool ends(string_view s, string_view suffix) {
    return s.size() >= suffix.size() && s.substr(s.size() - suffix.size()) == suffix;
}
inline string join(const Args &items, const string &separator = "\n") {
    string out;
    for (size_t i = 0; i < items.size(); ++i) {
        if (i)
            out += separator;
        out += items[i];
    }
    return out;
}

// Reject overlong sequences, orphaned continuations, surrogates and NUL.
// Names and commands must additionally be single-line printable input.
inline size_t characters(string_view s, bool printable = false) {
    size_t n = 0;
    for (size_t i = 0; i < s.size(); ++n) {
        unsigned c = static_cast<unsigned char>(s[i++]);
        unsigned more = c < 128                ? 0
                        : c >= 194 && c <= 223 ? 1
                        : c >= 224 && c <= 239 ? 2
                        : c >= 240 && c <= 244 ? 3
                                               : 4;
        if (more == 4 || i + more > s.size())
            throw Error{"仅支持有效 UTF-8 文本"};
        unsigned cp = more ? c & ((1u << (6 - more)) - 1) : c;
        for (unsigned j = 0; j < more; ++j) {
            unsigned v = static_cast<unsigned char>(s[i++]);
            if ((v & 192) != 128)
                throw Error{"仅支持有效 UTF-8 文本"};
            cp = (cp << 6) | (v & 63);
        }
        if (!cp || (more == 2 && cp < 2048) || (more == 3 && cp < 65536) || cp > 0x10ffff ||
            (cp >= 0xd800 && cp <= 0xdfff))
            throw Error{"仅支持有效 UTF-8 文本"};
        if (printable && (cp < 32 || (cp >= 127 && cp <= 160) || cp == 0xad ||
                          (cp >= 0x2000 && cp <= 0x200f) || (cp >= 0x2028 && cp <= 0x202f) ||
                          (cp >= 0x2060 && cp <= 0x206f) || cp == 0x3000 || cp == 0xfeff))
            throw Error{"仅支持单行可打印文本"};
    }
    return n;
}
inline string prefix(const string &s, size_t n) {
    size_t i = 0;
    for (; i < s.size(); ++i)
        if ((s[i] & 192) != 128 && n-- == 0)
            break;
    return s.substr(0, i);
}
inline string bounded(const string &s) {
    return characters(s) <= output_limit
               ? s
               : prefix(s, output_limit) + "\n… 输出已截断，可用 head 或 tail 查看片段";
}
inline Args lines(const string &s) {
    Args out;
    size_t start = 0;
    for (size_t i = 0; i < s.size(); ++i) {
        unsigned char c = s[i];
        size_t len = 0;
        if (c == '\r')
            len = 1 + (i + 1 < s.size() && s[i + 1] == '\n');
        else if (c == '\n' || c == 11 || c == 12 || (c >= 28 && c <= 30))
            len = 1;
        else if (c == 194 && s.compare(i, 2, "\xc2\x85") == 0)
            len = 2;
        else if (c == 226 && (!s.compare(i, 3, "\xe2\x80\xa8") || !s.compare(i, 3, "\xe2\x80\xa9")))
            len = 3;
        if (len) {
            out.emplace_back(s.substr(start, i - start));
            i += len - 1;
            start = i + 1;
        }
    }
    if (start < s.size())
        out.push_back(s.substr(start));
    return out;
}
inline vector<Args> tokenize(const string &command) {
    require(!command.empty() && command.size() <= 768, "请输入一行不超过 768 字节的命令");
    characters(command, true);
    require(command.find_first_of(";&<>\x60$\\") == string::npos, "不支持重定向、脚本串联或命令替换");
    vector<Args> stages(1);
    char quote = 0;
    string word;
    bool present = false;
    auto flush = [&]() {
        if (present) {
            stages.back().push_back(word);
            word.clear();
            present = false;
        }
    };
    for (char c : command) {
        if (quote) {
            if (c == quote)
                quote = 0;
            else
                word += c;
        } else if (c == '"' || c == '\'') {
            quote = c;
            present = true;
        } else if (c == ' ' || c == '|') {
            flush();
            if (c == '|') {
                require(!stages.back().empty() && stages.size() < 6, "管线中需要 1 到 6 个命令");
                stages.emplace_back();
            }
        } else {
            present = true;
            word += c;
        }
    }
    flush();
    require(!quote && !stages.back().empty(), "引号或管线不完整");
    return stages;
}

struct Fd {
    int fd;
    explicit Fd(int value = -1) : fd(value) {}
    Fd(const Fd &) = delete;
    Fd &operator=(const Fd &) = delete;
    ~Fd() {
        if (fd >= 0)
            ::close(fd);
    }
};
struct Workspace {
    string sid;
    Fd dir;
    explicit Workspace(string session) : sid(move(session)) {
        require(sid.size() <= 12 && digits(sid), "会话编号无效");
        constexpr int flags = O_RDONLY | O_NOFOLLOW | O_DIRECTORY | O_CLOEXEC;
        Fd top(open("files", flags));
        if (top.fd < 0 && errno == ENOENT)
            return;
        require(top.fd >= 0, "工作区路径异常");
        dir.fd = openat(top.fd, sid.c_str(), flags);
        require(dir.fd >= 0 || errno == ENOENT, "工作区路径异常");
    }
    struct stat metadata(const string &name) const {
        static constexpr const char *exts[] = {".txt", ".md", ".csv", ".json",
                                               ".log", ".py", ".cpp", ".h"};
        require(!name.empty() && name.size() <= 124 && name.front() != '.' &&
                    name.find_first_of("/\\:") == string::npos &&
                    any_of(begin(exts), end(exts), [&](auto ext) { return ends(name, ext); }),
                "仅支持当前会话中的文本文件名");
        characters(name, true);
        struct stat st{};
        io(dir.fd >= 0 && fstatat(dir.fd, name.c_str(), &st, AT_SYMLINK_NOFOLLOW) == 0);
        require(S_ISREG(st.st_mode) && st.st_nlink == 1, "不支持链接和特殊文件");
        return st;
    }
    vector<pair<string, off_t>> entries() const {
        vector<pair<string, off_t>> names;
        if (dir.fd < 0)
            return names;
        int fd = openat(dir.fd, ".", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
        io(fd >= 0);
        auto closer = [](DIR *d) { closedir(d); };
        unique_ptr<DIR, decltype(closer)> stream(fdopendir(fd), closer);
        if (!stream) {
            close(fd);
            io(false);
        }
        while (names.size() < 120) {
            errno = 0;
            auto *e = readdir(stream.get());
            if (!e) {
                io(!errno);
                break;
            }
            try {
                names.emplace_back(e->d_name, metadata(e->d_name).st_size);
            } catch (const Error &) {
            }
        }
        sort(names.begin(), names.end());
        return names;
    }
    string read(const string &name) const {
        auto st = metadata(name);
        require(st.st_size >= 0 && uint64_t(st.st_size) <= file_limit, "文件超过 48 KB");
        Fd input(openat(dir.fd, name.c_str(), O_RDONLY | O_NONBLOCK | O_NOFOLLOW | O_CLOEXEC));
        struct stat now{};
        io(input.fd >= 0 && !fstat(input.fd, &now));
        require(st.st_ino == now.st_ino && st.st_dev == now.st_dev && S_ISREG(now.st_mode) &&
                    now.st_nlink == 1,
                "文件已变化，请重试");
        string data;
        data.reserve(st.st_size);
        char buf[4096];
        while (true) {
            ssize_t n = ::read(input.fd, buf, sizeof(buf));
            if (n < 0 && errno == EINTR)
                continue;
            io(n >= 0);
            if (!n)
                break;
            require(data.size() + n <= file_limit, "文件超过 48 KB");
            data.append(buf, n);
        }
        characters(data);
        return data;
    }
};
inline string digest(const string &data) {
    unsigned char out[EVP_MAX_MD_SIZE];
    unsigned n = 0;
    require(EVP_Digest(data.data(), data.size(), out, &n, EVP_sha256(), nullptr) == 1 && n == 32,
            "校验失败");
    string hex;
    static constexpr char digits[] = "0123456789abcdef";
    for (unsigned i = 0; i < n; ++i) {
        hex += digits[out[i] >> 4];
        hex += digits[out[i] & 15];
    }
    return hex;
}
} // namespace term
