#pragma once
#include "workspace.hpp"
#include <poll.h>
#include <signal.h>
#include <sys/prctl.h>
#include <sys/socket.h>
#include <sys/wait.h>

namespace sandbox {
namespace detail {
// go-plugin reads "<source byte count>\n<source><input>" up to EOF. A local
// socket pair lets the parent finish stdin and drain stdout on the same fd.
inline std::string lua(const std::string &source, const std::string &input) {
    using Clock = std::chrono::steady_clock;
    require(source.size() <= 7168 && !trim(source).empty() && utf8(source),
            "Lua 源码应为 1 至 7168 字节的 UTF-8 文本");
    require(input.size() <= 8192 && utf8(input), "Lua 输入应为 8192 字节以内的 UTF-8 文本");
    require(getuid() != 0 && geteuid() == getuid() && getegid() != 0, "Lua 需要普通用户运行");
    const string frame = std::to_string(source.size()) + "\n" + source + input;
    constexpr auto unavailable = "本机 Lua 运行器不可用";
    constexpr auto timeout = "Lua 运行超时，已停止";
    // Pin the checked executable. Neither PATH nor a replacement after the
    // check can select a different program for this invocation.
    Fd dir(::open("/opt", O_DIRECTORY | O_RDONLY | O_CLOEXEC | O_NOFOLLOW));
    struct stat st{};
    for (auto name : {"pineacam", "minicpm-go", "go-plugin"}) {
        require(!::fstat(dir.fd, &st) && S_ISDIR(st.st_mode) && !st.st_uid && !(st.st_mode & 0022),
                unavailable);
        int next = ::openat(dir.fd, name, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
        require(next >= 0, unavailable);
        ::close(dir.fd);
        dir.fd = next;
    }
    require(dir.fd >= 3 && !::fstat(dir.fd, &st) && S_ISREG(st.st_mode) && !st.st_uid &&
                st.st_nlink == 1 && !(st.st_mode & 06022) && (st.st_mode & 0111),
            unavailable);
    const long maxfd = ::sysconf(_SC_OPEN_MAX);
    require(maxfd > 3 && maxfd <= 1048576, unavailable);
    int pair[2];
    require(!::socketpair(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0, pair), unavailable);
    Fd host(pair[0]), peer(pair[1]);
    require(host.fd >= 3 && peer.fd >= 3, unavailable);
    auto deadline = Clock::now() + std::chrono::milliseconds(1600);
    const pid_t parent = ::getpid(), pid = ::fork();
    require(pid >= 0, unavailable);
    if (pid == 0) {
        if (::prctl(PR_SET_PDEATHSIG, SIGKILL) || ::getppid() != parent || ::chdir("/") ||
            ::dup2(peer.fd, 0) < 0 || ::dup2(peer.fd, 1) < 0 ||
            (dir.fd != 3 && ::dup3(dir.fd, 3, O_CLOEXEC) < 0))
            ::_exit(127);
        ::alarm(2);
        ::close(2);
#ifdef SYS_close_range
        if (::syscall(SYS_close_range, 4U, ~0U, 0U) < 0)
#endif
            for (int fd = 4; fd < maxfd; ++fd)
                ::close(fd);
        char path[] = "/opt/pineacam/minicpm-go/go-plugin";
        char *argv[] = {path, nullptr}, *env[] = {nullptr};
        ::fexecve(3, argv, env);
        ::_exit(127);
    }
    struct Reap {
        pid_t id;
        ~Reap() {
            if (id <= 0)
                return;
            ::kill(id, SIGKILL);
            while (::waitpid(id, nullptr, 0) < 0 && errno == EINTR) {
            }
        }
    } child{pid};
    ::close(peer.fd);
    peer.fd = -1;
    auto remaining = [&]() {
        auto ms =
            std::chrono::duration_cast<std::chrono::milliseconds>(deadline - Clock::now()).count();
        require(ms > 0, timeout);
        return int(ms);
    };
    string output;
    size_t sent = 0;
    for (;;) {
        const bool writing = sent < frame.size();
        pollfd io{host.fd, short(writing ? POLLOUT : POLLIN), 0};
        int ready = ::poll(&io, 1, remaining());
        if (ready < 0 && errno == EINTR)
            continue;
        require(ready > 0, ready == 0 ? timeout : unavailable);
        char buf[2048];
        ssize_t n = writing ? ::send(host.fd, frame.data() + sent, frame.size() - sent,
                                     MSG_DONTWAIT | MSG_NOSIGNAL)
                            : ::recv(host.fd, buf, sizeof(buf), MSG_DONTWAIT);
        if (n < 0 && (errno == EAGAIN || errno == EINTR))
            continue;
        if (n < 0 && (errno == EPIPE || errno == ECONNRESET))
            break;
        require(n >= 0, unavailable);
        if (!n)
            break;
        if (writing) {
            sent += size_t(n);
            if (sent == frame.size())
                require(!::shutdown(host.fd, SHUT_WR), unavailable);
        } else {
            require(output.size() + size_t(n) <= 8192, "Lua 输出超过 8192 字节");
            output.append(buf, size_t(n));
        }
    }
    int status = 0;
    for (;;) {
        pid_t result = ::waitpid(pid, &status, WNOHANG);
        if (result == pid) {
            child.id = -1;
            break;
        }
        if (result < 0 && errno == ECHILD)
            child.id = -1;
        require(result >= 0 || errno == EINTR, unavailable);
        ::poll(nullptr, 0, std::min(remaining(), 2));
    }
    require(WIFEXITED(status), "Lua 已被隔离环境停止");
    switch (WEXITSTATUS(status)) {
        case 0:
            break;
        case 12:
            throw std::invalid_argument("Lua 隔离环境不可用");
        case 13:
            throw std::invalid_argument("Lua 语法错误");
        case 14:
            throw std::invalid_argument("Lua 超出指令预算");
        case 15:
            throw std::invalid_argument("Lua 执行失败或内存不足");
        case 16:
            throw std::invalid_argument("Lua 需返回 1 至 8192 字节的字符串");
        default:
            throw std::invalid_argument(unavailable);
    }
    require(sent == frame.size() && utf8(output) && !trim(output).empty(), "Lua 需返回非空 UTF-8 文本");
    return output;
}
} // namespace detail
} // namespace sandbox
