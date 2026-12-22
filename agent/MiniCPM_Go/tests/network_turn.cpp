// g++ -std=c++17 -O1 -Wall -Wextra tests/network_turn.cpp -lcurl -pthread -o /tmp/network_turn63
// Standalone loopback test. No API key, external DNS, MAP requests or device changes.
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <winsock2.h>
#include <ws2tcpip.h>
#else
#include <arpa/inet.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>
#endif
#include <curl/curl.h>
#include <algorithm>
#include <atomic>
#include <cerrno>
#include <chrono>
#include <cstdio>
#include <fstream>
#include <memory>
#include <sstream>
#include <stdexcept>
#include <string>
#include <thread>

#ifdef __linux__
// Only the inline header's probe sees this stub. It cannot create a datagram
// socket even when run as a privileged user. libcurl and the server see the
// real TCP socket API. Count probes to check the actual pre-send retry path.
static unsigned isolated_probes;
static int blocked_probe_socket(int family, int, int) noexcept {
    if (family == AF_UNIX)
        ++isolated_probes;
    errno = EACCES;
    return -1;
}
#define socket blocked_probe_socket
#endif
#include "../native/agent/models/map_network.hpp"
#ifdef __linux__
#undef socket
#endif

namespace {
using namespace std::chrono_literals;
using Socket = curl_socket_t;
const std::string payload = "synthetic-63";
enum class Scenario { refused, restored, dropped, partial, silent, ok };

void require(bool value, const char *why) {
    if (!value)
        throw std::runtime_error(why);
}
struct Fd {
    Socket fd;
    explicit Fd(Socket value) : fd(value) {}
    Fd(const Fd &) = delete;
    ~Fd() {
        if (fd == CURL_SOCKET_BAD)
            return;
#ifdef _WIN32
        closesocket(fd);
#else
        close(fd);
#endif
    }
};
bool readable(Socket fd) {
    fd_set set;
    FD_ZERO(&set);
    FD_SET(fd, &set);
    timeval tv{0, 25000};
    return select(int(fd) + 1, &set, nullptr, nullptr, &tv) > 0;
}

struct Peer {
    const Scenario mode;
    Fd server{::socket(AF_INET, SOCK_STREAM, IPPROTO_TCP)};
    sockaddr_in addr{};
    std::atomic<bool> ready{false}, stop{false};
    unsigned opens = 0, accepted = 0, received = 0;
    std::thread worker;
    explicit Peer(Scenario test) : mode(test) {
        require(server.fd != CURL_SOCKET_BAD, "server socket");
        addr.sin_family = AF_INET;
        addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
        require(!bind(server.fd, reinterpret_cast<sockaddr *>(&addr), sizeof addr), "bind");
#ifdef _WIN32
        int len = sizeof addr;
#else
        socklen_t len = sizeof addr;
        require(server.fd < FD_SETSIZE, "too many open fds for test");
#endif
        require(!getsockname(server.fd, reinterpret_cast<sockaddr *>(&addr), &len), "getsockname");
        // A bound but non-listening port cannot be taken by another process.
        if (mode != Scenario::refused && mode != Scenario::restored)
            require(start(), "listen");
        worker = std::thread([this] { serve(); });
    }
    bool start() {
        if (listen(server.fd, 4) != 0)
            return false;
        ready = true;
        return true;
    }
    void finish() {
        stop = true;
        if (worker.joinable())
            worker.join();
    }
    ~Peer() {
        finish();
    }
    static Socket openSocket(void *ptr, curlsocktype purpose, curl_sockaddr *to) {
        auto &p = *static_cast<Peer *>(ptr);
        const auto &dest = *reinterpret_cast<sockaddr_in *>(&to->addr);
        if (purpose != CURLSOCKTYPE_IPCXN || to->family != AF_INET ||
            dest.sin_addr.s_addr != p.addr.sin_addr.s_addr || dest.sin_port != p.addr.sin_port)
            return CURL_SOCKET_BAD;
        ++p.opens;
        // Start accepting only at the second real connect, never by a sleep
        // that might race the original request on a heavily loaded machine.
        if (p.mode == Scenario::restored && p.opens == 2 && !p.start())
            return CURL_SOCKET_BAD;
        return ::socket(to->family, to->socktype, to->protocol);
    }
    void serve() {
        while (!stop) {
            if (!ready) {
                std::this_thread::sleep_for(3ms);
                continue;
            }
            if (!readable(server.fd))
                continue;
            Fd client{accept(server.fd, nullptr, nullptr)};
            if (client.fd == CURL_SOCKET_BAD)
                continue;
#ifndef _WIN32
            if (client.fd >= FD_SETSIZE)
                return;
#endif
            ++accepted;
            std::string data;
            while (!stop && data.size() < 8192) {
                if (!readable(client.fd))
                    continue;
                char buf[1024];
                int n = int(recv(client.fd, buf, sizeof buf, 0));
                if (n <= 0)
                    break;
                data.append(buf, size_t(n));
                auto pos = data.find("\r\n\r\n");
                if (pos == std::string::npos || data.size() < pos + 4 + payload.size())
                    continue;
                if (data.compare(0, 5, "POST ") || data.substr(pos + 4) != payload)
                    break;
                ++received;
                if (mode == Scenario::silent) {
                    while (!stop)
                        std::this_thread::sleep_for(5ms);
                } else if (mode != Scenario::dropped) {
                    const std::string response =
                        mode == Scenario::partial
                            ? "HTTP/1.1 200 OK\r\nContent-Length: 9\r\nConnection: close\r\n\r\nx"
                            : "HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok";
                    int flags = 0;
#ifdef MSG_NOSIGNAL
                    flags = MSG_NOSIGNAL;
#endif
                    (void)send(client.fd, response.c_str(), int(response.size()), flags);
                }
                break;
            }
        }
    }
};
size_t receive(char *data, size_t size, size_t count, void *dest) {
    static_cast<std::string *>(dest)->append(data, size * count);
    return size * count;
}
void run(Scenario mode, const char *name) {
    Peer peer(mode);
    std::unique_ptr<CURL, decltype(&curl_easy_cleanup)> handle(curl_easy_init(), curl_easy_cleanup);
    auto h = handle.get();
    require(h != nullptr, "curl_easy_init");
    std::string url = "http://127.0.0.1:" + std::to_string(ntohs(peer.addr.sin_port)) + "/test",
                response;
    require(!curl_easy_setopt(h, CURLOPT_URL, url.c_str()) && !curl_easy_setopt(h, CURLOPT_PROXY, "") &&
                !curl_easy_setopt(h, CURLOPT_FOLLOWLOCATION, 0L) &&
                !curl_easy_setopt(h, CURLOPT_NOSIGNAL, 1L) &&
                !curl_easy_setopt(h, CURLOPT_POSTFIELDS, payload.c_str()) &&
                !curl_easy_setopt(h, CURLOPT_POSTFIELDSIZE, long(payload.size())) &&
                !curl_easy_setopt(h, CURLOPT_WRITEFUNCTION, &receive) &&
                !curl_easy_setopt(h, CURLOPT_WRITEDATA, &response) &&
                !curl_easy_setopt(h, CURLOPT_OPENSOCKETFUNCTION, &Peer::openSocket) &&
                !curl_easy_setopt(h, CURLOPT_OPENSOCKETDATA, &peer),
            "curl setup");
    const bool retry = mode == Scenario::restored || mode == Scenario::refused;
    map_network::timings.clear();
    map_network::transfers = 0;
#ifdef __linux__
    isolated_probes = 0;
#endif
    const auto code = map_network::perform(h, mode == Scenario::silent ? 600 : 8500, 3100);
    peer.finish();
    const auto &trace = map_network::timings;
    long status = 0;
    require(!curl_easy_getinfo(h, CURLINFO_RESPONSE_CODE, &status), "HTTP status");
    std::printf("%s curl=%d opens=%u requests=%u undelivered=%d\n", name, int(code), peer.opens,
                peer.received, int(map_network::undelivered));
    require(map_network::transfers == 1 &&
                std::count(trace.begin(), trace.end(), '\n') == (retry ? 2 : 1),
            "logical transfer or attempt count");
    require(peer.opens == (retry ? 2U : 1U), "unexpected fresh TCP connection");
    require(peer.accepted == (mode == Scenario::refused ? 0U : 1U) && peer.received == peer.accepted,
            "missing or duplicate POST body");
    require(map_network::undelivered == (mode == Scenario::refused),
            "incorrect delivery classification");
#ifdef __linux__
    require(isolated_probes == (retry ? 1U : 0U), "unexpected probe count");
#endif
    if (retry)
        require(trace.find("MAP 1.2 ") != std::string::npos &&
                    trace.find("http=0 curl=" + std::to_string(int(CURLE_COULDNT_CONNECT)) + "\n") !=
                        std::string::npos,
                "first attempt should be refused");
    switch (mode) {
        case Scenario::refused:
            require(code == CURLE_COULDNT_CONNECT && status == 0, "refusal");
            break;
        case Scenario::restored:
        case Scenario::ok:
            require(code == CURLE_OK && status == 200 && response == "ok", "response incomplete");
            break;
        case Scenario::dropped:
            require(code != CURLE_OK && !status, "lost reply");
            break;
        case Scenario::partial:
            require(code != CURLE_OK && status == 200 && response == "x", "partial body");
            break;
        case Scenario::silent:
            require(code == CURLE_OPERATION_TIMEDOUT && !status, "timeout after send");
            break;
    }
}
} // namespace

int main() {
    if (curl_global_init(CURL_GLOBAL_DEFAULT) != CURLE_OK)
        return 2;
    int rc = 0;
    try {
        auto *info = curl_version_info(CURLVERSION_NOW);
        require(info && info->version_num >= 0x075000 && LIBCURL_VERSION_NUM >= 0x075000,
                "requires libcurl >= 7.80.0");
        run(Scenario::refused, "refused");
        run(Scenario::restored, "recovered");
        run(Scenario::dropped, "POST accepted, no reply");
        run(Scenario::partial, "truncated reply");
        run(Scenario::silent, "POST accepted, stalled");
        run(Scenario::ok, "success");
        std::puts("PASS pre-send retry, single delivery and uncertain outcomes");
    } catch (const std::exception &e) {
        std::fprintf(stderr, "FAIL: %s\n%s", e.what(), map_network::timings.c_str());
        rc = 1;
    }
    curl_global_cleanup();
    return rc;
}
