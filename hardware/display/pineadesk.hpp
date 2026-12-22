#pragma once

// Linux, C++17. One single-threaded foreground client per private Session.
#include <cerrno>
#include <cstddef>
#include <cstdint>
#include <fcntl.h>
#include <stdexcept>
#include <sys/mman.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <unistd.h>

namespace pineadesk {

struct Stopped {}; // The host requested exit. E has already been sent.
struct Touch {
    std::uint16_t x, y;
    bool down;
};

class Client {
  public:
    static constexpr std::size_t width = 640, height = 480;
    static constexpr std::size_t rgb_bytes = width * height * 3;
    static constexpr std::size_t rgba_bytes = width * height * 4;

    // Takes ownership of both descriptors. No files, devices or servers opened.
    Client(int frame_fd, int socket_fd) : link_(socket_fd) {
        if (frame_fd < 0 || socket_fd < 0 || frame_fd == socket_fd)
            throw std::invalid_argument("Invalid PineaDesk descriptors");
        try {
            if (::fcntl(frame_fd, F_SETFD, FD_CLOEXEC) < 0 || ::fcntl(link_, F_SETFD, FD_CLOEXEC) < 0)
                throw std::runtime_error("Cannot protect PineaDesk descriptors");

            const int seals = ::fcntl(frame_fd, F_GET_SEALS);
            constexpr int required = F_SEAL_GROW | F_SEAL_SHRINK;
            struct stat st{};
            if (seals < 0 || (seals & required) != required || ::fstat(frame_fd, &st) < 0 ||
                !S_ISREG(st.st_mode) || st.st_size != static_cast<off_t>(rgba_bytes))
                throw std::runtime_error("Invalid PineaDesk frame buffer");

            int type = 0;
            socklen_t len = sizeof(type);
            sockaddr_storage peer{};
            socklen_t peer_len = sizeof(peer);
            const timeval timeout{5, 0};
            if (::getsockopt(link_, SOL_SOCKET, SO_TYPE, &type, &len) < 0 || type != SOCK_SEQPACKET ||
                ::getpeername(link_, reinterpret_cast<sockaddr *>(&peer), &peer_len) < 0 ||
                peer.ss_family != AF_UNIX ||
                ::setsockopt(link_, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout)) < 0 ||
                ::setsockopt(link_, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof(timeout)) < 0)
                throw std::runtime_error("Invalid PineaDesk channel");

            buffer_ = ::mmap(nullptr, rgba_bytes, PROT_READ | PROT_WRITE, MAP_SHARED, frame_fd, 0);
            if (buffer_ == MAP_FAILED)
                throw std::runtime_error("Cannot map PineaDesk frame buffer");
            ack('I');
        } catch (...) {
            ::close(frame_fd);
            release();
            throw;
        }
        ::close(frame_fd);
    }

    Client(const Client &) = delete;
    Client &operator=(const Client &) = delete;
    ~Client() {
        release();
    }

    std::uint8_t *pixels() {
        if (buffer_ == MAP_FAILED)
            throw std::logic_error("Closed PineaDesk session");
        return static_cast<std::uint8_t *>(buffer_);
    }

    // Write packed RGB888 or RGBA8888 directly to pixels(), starting at byte 0.
    // Both calls wait for the host to consume the frame before allowing reuse.
    void show_rgb() {
        ack('R');
    }
    void show_rgba() {
        ack('Q');
    }

    Touch touch() {
        std::uint8_t data[5];
        exchange('T', data, sizeof(data));
        const auto x = static_cast<std::uint16_t>((data[0] << 8) | data[1]);
        const auto y = static_cast<std::uint16_t>((data[2] << 8) | data[3]);
        if (x >= width || y >= height || data[4] > 1)
            throw std::runtime_error("Invalid PineaDesk touch");
        return {x, y, data[4] != 0};
    }

    bool available() {
        std::uint8_t flag;
        exchange('A', &flag, 1);
        if (flag != '0' && flag != '1')
            throw std::runtime_error("Invalid PineaDesk input state");
        return flag == '1';
    }

    // Explicitly report normal exit. Unwinding after a fault must not report success.
    void finish() {
        if (link_ < 0)
            return;
        send('E');
        release();
    }

  private:
    int link_;
    void *buffer_ = MAP_FAILED;

    void release() noexcept {
        if (buffer_ != MAP_FAILED)
            ::munmap(buffer_, rgba_bytes);
        if (link_ >= 0)
            ::close(link_);
        buffer_ = MAP_FAILED;
        link_ = -1;
    }

    void send(char op) const {
        ssize_t n;
        do {
            n = ::send(link_, &op, 1, MSG_NOSIGNAL);
        } while (n < 0 && errno == EINTR);
        if (n != 1)
            throw std::runtime_error("PineaDesk send failed");
    }

    void exchange(char op, std::uint8_t *data, std::size_t size) {
        send(op);
        ssize_t n;
        do {
            // Linux returns the full packet length with MSG_TRUNC.
            n = ::recv(link_, data, size, MSG_TRUNC);
        } while (n < 0 && errno == EINTR);
        if (n == 1 && data[0] == 'X') {
            finish();
            throw Stopped{};
        }
        if (n != static_cast<ssize_t>(size))
            throw std::runtime_error("Invalid PineaDesk reply");
    }

    void ack(char op) {
        std::uint8_t reply;
        exchange(op, &reply, 1);
        if (reply != 'K')
            throw std::runtime_error("Expected PineaDesk ACK");
    }
};

} // namespace pineadesk
