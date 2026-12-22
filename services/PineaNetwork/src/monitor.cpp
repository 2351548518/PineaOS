// IPv4 uplink observation for PineaCAM. No keys, accounts, application data or UI polling.
#include <arpa/inet.h>
#include <curl/curl.h>
#include <linux/rtnetlink.h>
#include <net/if.h>
#include <poll.h>
#include <pwd.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <sys/un.h>
#include <sys/wait.h>
#include <unistd.h>

#include <algorithm>
#include <chrono>
#include <climits>
#include <cstdio>
#include <cstring>
#include <ctime>
#include <fstream>
#include <iostream>
#include <sstream>
#include <string>
#include <tuple>

namespace net {
using namespace std;
using Clock = chrono::steady_clock;

struct Route {
    string dev = "wlan0", ip, gw;
    int changes = -1;
    bool up = false;
    bool operator!=(const Route &r) const {
        return tie(dev, ip, gw, changes, up) != tie(r.dev, r.ip, r.gw, r.changes, r.up);
    }
    string state() const {
        if (!up)
            return dev == "wlan0" ? "no_wifi" : "no_route";
        if (ip.empty() || ip.rfind("169.254.", 0) == 0)
            return "no_ip";
        if (gw.empty())
            return "no_route";
        return "";
    }
};
static string ipv4(unsigned int ip) {
    char buf[INET_ADDRSTRLEN];
    return ip && inet_ntop(AF_INET, &ip, buf, sizeof(buf)) ? buf : "";
}
static Route routes(istream &in) {
    string line, dev;
    unsigned int dest, gw, flags, refs, use, metric, mask, best = UINT_MAX;
    Route r;
    while (getline(in, line)) {
        istringstream s(line);
        if (!(s >> dev >> hex >> dest >> gw >> flags >> dec >> refs >> use >> metric >> hex >> mask))
            continue;
        if (dest || mask || !(flags & 1) || (flags & 0x200) || metric >= best)
            continue;
        if (dev != "wlan0" && dev != "eth0")
            continue;
        r.dev = dev;
        r.gw = ipv4(gw);
        best = metric;
    }
    return r;
}
static Route link() {
    ifstream stream("/proc/net/route");
    Route r = routes(stream);
    string base = "/sys/class/net/" + r.dev + "/";
    ifstream(base + "carrier") >> r.up;
    ifstream(base + "carrier_changes") >> r.changes;
    if (!r.up)
        return r;
    int fd = socket(AF_INET, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    if (fd >= 0) {
        ifreq ifr{};
        snprintf(ifr.ifr_name, sizeof(ifr.ifr_name), "%s", r.dev.c_str());
        if (!ioctl(fd, SIOCGIFADDR, &ifr)) {
            sockaddr_in sa{};
            memcpy(&sa, &ifr.ifr_addr, sizeof(sa));
            r.ip = ipv4(sa.sin_addr.s_addr);
        }
        close(fd);
    }
    return r;
}
// Only blame the hotspot on a matching, unresolved neighbour. Many APs drop ping.
static bool unresolved(istream &in, const Route &r) {
    string line, addr, hw, mac, mask, dev;
    unsigned flags;
    while (getline(in, line)) {
        istringstream row(line);
        if (row >> addr >> hw >> hex >> flags >> mac >> mask >> dev && addr == r.gw && dev == r.dev)
            return !(flags & 2);
    }
    return false;
}
struct Probe {
    string state;
    long http = 0;
    curl_off_t dns = 0, tcp = 0, tls = 0, total = 0;
    void classify(CURLcode code, bool no_neighbour) {
        if (code == CURLE_OK) {
            // Unauthenticated GET to the realtime endpoint normally returns 401.
            state = (http == 401 || http == 405 || (http >= 200 && http < 300)) ? "online" : "service";
        } else if (code == CURLE_SSL_CONNECT_ERROR || code == CURLE_PEER_FAILED_VERIFICATION ||
                   code == CURLE_SSL_CACERT_BADFILE)
            state = "tls";
        else if (!tcp && no_neighbour)
            state = "gateway";
        else if (code == CURLE_COULDNT_RESOLVE_HOST || (code == CURLE_OPERATION_TIMEDOUT && !dns))
            state = "dns";
        else if (code == CURLE_COULDNT_CONNECT || (code == CURLE_OPERATION_TIMEDOUT && !tcp))
            state = "tcp";
        else if (code == CURLE_OPERATION_TIMEDOUT && !tls)
            state = "tls";
        else
            state = "timeout";
    }
};
static size_t discard(char *, size_t size, size_t count, void *) {
    return size * count;
}
static Probe check(const Route &r) {
    if (!r.state().empty())
        return {r.state()};
    CURL *h = curl_easy_init();
    if (!h)
        return {"service"};
    // Unauthenticated GET. Check the same host and path as text turns.
    curl_easy_setopt(h, CURLOPT_URL, "https://api.modelbest.cn/v1/chat/completions");
    curl_easy_setopt(h, CURLOPT_PROXY, "");
    curl_easy_setopt(h, CURLOPT_FOLLOWLOCATION, 0L);
    curl_easy_setopt(h, CURLOPT_SSL_VERIFYPEER, 1L);
    curl_easy_setopt(h, CURLOPT_SSL_VERIFYHOST, 2L);
    curl_easy_setopt(h, CURLOPT_IPRESOLVE, CURL_IPRESOLVE_V4);
    curl_easy_setopt(h, CURLOPT_INTERFACE, r.ip.c_str());
    curl_easy_setopt(h, CURLOPT_NOSIGNAL, 1L);
    curl_easy_setopt(h, CURLOPT_CONNECTTIMEOUT_MS, 7000L);
    curl_easy_setopt(h, CURLOPT_TIMEOUT_MS, 7000L);
    curl_easy_setopt(h, CURLOPT_WRITEFUNCTION, discard);
    curl_easy_setopt(h, CURLOPT_MAXFILESIZE_LARGE, curl_off_t(65536));
    auto code = curl_easy_perform(h);
    Probe p;
    curl_easy_getinfo(h, CURLINFO_RESPONSE_CODE, &p.http);
    curl_easy_getinfo(h, CURLINFO_NAMELOOKUP_TIME_T, &p.dns);
    curl_easy_getinfo(h, CURLINFO_CONNECT_TIME_T, &p.tcp);
    curl_easy_getinfo(h, CURLINFO_APPCONNECT_TIME_T, &p.tls);
    curl_easy_getinfo(h, CURLINFO_TOTAL_TIME_T, &p.total);
    curl_easy_cleanup(h);
    ifstream arp("/proc/net/arp");
    p.classify(code, unresolved(arp, r));
    return p;
}
static string record(const Route &r, const Probe &p) {
    ostringstream out;
    // Wall time can repeat within a second or move backwards on NTP sync.
    const auto generation =
        chrono::duration_cast<chrono::nanoseconds>(Clock::now().time_since_epoch()).count();
    out << "state=" << p.state << "\nupdated=" << time(nullptr) << "\ngeneration=" << generation
        << "\niface=" << r.dev << "\nip=" << r.ip << "\ngateway=" << r.gw << "\nhttp=" << p.http
        << "\ndns_ms=" << p.dns / 1000 << "\nconnect_ms=" << p.tcp / 1000 << "\ntls_ms=" << p.tls / 1000
        << "\ntotal_ms=" << p.total / 1000 << "\n";
    return out.str();
}
static bool publish(const Route &r, const Probe &p) {
    ofstream file("status.tmp");
    file << record(r, p);
    file.close();
    return file.good() && !rename("status.tmp", "status");
}
static int listen_checks() {
    int fd = socket(AF_UNIX, SOCK_DGRAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
    sockaddr_un addr{AF_UNIX, "/run/pinea-network/check.sock"};
    unlink(addr.sun_path);
    int yes = 1;
    if (fd < 0 || setsockopt(fd, SOL_SOCKET, SO_PASSCRED, &yes, sizeof(yes)) ||
        bind(fd, reinterpret_cast<sockaddr *>(&addr), sizeof(addr)) || chmod(addr.sun_path, 0666))
        return -1;
    return fd;
}
static bool requested(int fd, uid_t go) {
    bool asked = false;
    for (int n = 0; n < 32; n++) {
        char bytes[6];
        alignas(cmsghdr) char aux[CMSG_SPACE(sizeof(ucred))];
        iovec buf{bytes, sizeof(bytes)};
        msghdr msg{};
        msg.msg_iov = &buf;
        msg.msg_iovlen = 1;
        msg.msg_control = aux;
        msg.msg_controllen = sizeof(aux);
        auto got = recvmsg(fd, &msg, MSG_DONTWAIT);
        if (got < 0)
            break;
        if (got != 5 || memcmp(bytes, "check", 5))
            continue;
        for (auto *c = CMSG_FIRSTHDR(&msg); c; c = CMSG_NXTHDR(&msg, c)) {
            if (c->cmsg_level != SOL_SOCKET || c->cmsg_type != SCM_CREDENTIALS ||
                c->cmsg_len != CMSG_LEN(sizeof(ucred)))
                continue;
            ucred cred{};
            memcpy(&cred, CMSG_DATA(c), sizeof(cred));
            if (!cred.uid || cred.uid == go)
                asked = true;
        }
    }
    return asked;
}
static int watch() {
    int fd = socket(AF_NETLINK, SOCK_RAW | SOCK_NONBLOCK | SOCK_CLOEXEC, NETLINK_ROUTE);
    sockaddr_nl addr{};
    addr.nl_family = AF_NETLINK;
    addr.nl_groups = RTMGRP_LINK | RTMGRP_IPV4_IFADDR | RTMGRP_IPV4_ROUTE;
    if (fd >= 0 && bind(fd, reinterpret_cast<sockaddr *>(&addr), sizeof(addr))) {
        close(fd);
        return -1;
    }
    return fd;
}
// DNS and TLS allocations belong to a short-lived child. The monitor has
// only a small route snapshot and two event descriptors between probes.
enum Result { good, failed, changed, io_error };
static Result run_probe(const Route &r) {
    if (!r.state().empty())
        return publish(r, {r.state()}) ? good : io_error;
    if (!publish(r, {"checking"}))
        return io_error;
    pid_t pid = fork();
    if (pid < 0)
        return io_error;
    if (!pid) {
        alarm(9);
        Probe p = curl_global_init(CURL_GLOBAL_DEFAULT) ? Probe{"service"} : check(r);
        if (link() != r)
            _exit(changed);
        if (!publish(r, p))
            _exit(io_error);
        cerr << "probe " << r.dev << " " << p.state << " http=" << p.http << " dns_ms=" << p.dns / 1000
             << " connect_ms=" << p.tcp / 1000 << " tls_ms=" << p.tls / 1000
             << " total_ms=" << p.total / 1000 << endl;
        _exit(p.state == "online" ? good : failed);
    }
    int status = 0;
    while (waitpid(pid, &status, 0) < 0)
        if (errno != EINTR)
            return io_error;
    if (!WIFEXITED(status))
        return publish(r, {"timeout"}) ? failed : io_error;
    return static_cast<Result>(WEXITSTATUS(status));
}
static int monitor() {
    if (chdir("/run/pinea-network"))
        return 2;
    auto *user = getpwnam("minicpm-go");
    uid_t go = user ? user->pw_uid : 0;
    pollfd fds[] = {{listen_checks(), POLLIN, 0}, {watch(), POLLIN, 0}};
    if (fds[0].fd < 0)
        return 3;
    auto due = Clock::now(), earliest = due;
    Route last = link();
    int failures = 0;
    const int retry[] = {2, 12, 55};
    for (;;) {
        auto now = Clock::now();
        auto next = max(due, earliest);
        int limit = fds[1].fd < 0 ? 5000 : 30000;
        int wait =
            next == Clock::time_point::max()
                ? limit
                : int(clamp<long long>(chrono::duration_cast<chrono::milliseconds>(next - now).count(),
                                       0, limit));
        if (poll(fds, 2, wait) < 0 && errno != EINTR)
            return 4;
        bool manual = (fds[0].revents & POLLIN) && requested(fds[0].fd, go);
        if (fds[1].revents & POLLIN) {
            char buf[4096];
            for (int n = 0; n < 32 && recv(fds[1].fd, buf, sizeof(buf), MSG_DONTWAIT) > 0; n++) {
            }
        }
        auto r = link();
        now = Clock::now();
        if (r != last) {
            last = r;
            failures = 0;
            if (!publish(r, {r.state().empty() ? "checking" : r.state()}))
                return 5;
            due = now + chrono::milliseconds(400);
        }
        if (manual) {
            due = now;
            failures = 0;
        }
        if (now < max(earliest, due))
            continue;
        auto result = run_probe(r);
        now = Clock::now();
        earliest = now + chrono::milliseconds(900);
        if (result == changed || link() != r) {
            due = now;
            continue;
        }
        if (result == io_error)
            return 5;
        if (result == failed && failures < 3)
            due = now + chrono::seconds(retry[failures++]);
        else
            due = Clock::time_point::max(); // no background API traffic while stable
    }
}
} // namespace net
#ifndef PINEA_NETWORK_TEST
int main(int argc, char **argv) {
    if (argc == 2 && !strcmp(argv[1], "--once")) {
        if (curl_global_init(CURL_GLOBAL_DEFAULT))
            return 1;
        auto r = net::link();
        std::cout << net::record(r, net::check(r));
        return 0;
    }
    return argc == 1 ? net::monitor() : 2;
}
#endif
