#pragma once
#include <curl/curl.h>
#include <algorithm>
#include <chrono>
#include <string>
#include <thread>
#include <fstream>
#include <sstream>
#ifdef __linux__
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>
#endif

// One diagnostic for both agent and media POSTs. Never expose raw error buffers,
// request headers, payloads or addresses in the job transcript.
namespace map_network {
struct Progress {
    curl_off_t dns = 0, tcp = 0, tls = 0, ready = 0, first = 0, uploaded = 0;
    long request = 0;
    bool valid = true;
};

inline Progress progress(CURL *h) {
    Progress p;
    p.valid = curl_easy_getinfo(h, CURLINFO_NAMELOOKUP_TIME_T, &p.dns) == CURLE_OK &&
              curl_easy_getinfo(h, CURLINFO_CONNECT_TIME_T, &p.tcp) == CURLE_OK &&
              curl_easy_getinfo(h, CURLINFO_APPCONNECT_TIME_T, &p.tls) == CURLE_OK &&
              curl_easy_getinfo(h, CURLINFO_PRETRANSFER_TIME_T, &p.ready) == CURLE_OK &&
              curl_easy_getinfo(h, CURLINFO_STARTTRANSFER_TIME_T, &p.first) == CURLE_OK &&
              curl_easy_getinfo(h, CURLINFO_SIZE_UPLOAD_T, &p.uploaded) == CURLE_OK &&
              curl_easy_getinfo(h, CURLINFO_REQUEST_SIZE, &p.request) == CURLE_OK;
    return p;
}

// Request a fresh probe without waiting for a response. Cached health is not
// evidence about this transfer. The worker must also work without the probe.
inline void request_check() noexcept {
#ifdef __linux__
    int fd = ::socket(AF_UNIX, SOCK_DGRAM | SOCK_NONBLOCK | SOCK_CLOEXEC, 0);
    if (fd < 0)
        return;
    const sockaddr_un dst{AF_UNIX, "/run/pinea-network/check.sock"};
    (void)::sendto(fd, "check", 5, MSG_NOSIGNAL, reinterpret_cast<const sockaddr *>(&dst), sizeof(dst));
    ::close(fd);
#endif
}

inline bool retry_connect(CURLcode code, bool before_request, long status, const Progress &p) {
    if (!before_request || !p.valid || status != 0 || p.request || p.uploaded || p.first || p.ready ||
        p.tls || p.tcp)
        return false;
    return code == CURLE_COULDNT_RESOLVE_HOST || code == CURLE_COULDNT_CONNECT ||
           code == CURLE_OPERATION_TIMEDOUT;
}

#if LIBCURL_VERSION_NUM >= 0x075000
inline int on_connected(void *flag, char *, char *, int, int) {
    *static_cast<bool *>(flag) = true;
    return CURL_PREREQFUNC_OK;
}
#endif

// Worker processes run one turn. The status belongs to this thread and never
// comes from the connectivity indicator or from natural-language errors.
inline thread_local bool undelivered = false;
inline thread_local unsigned transfers = 0;
inline thread_local std::string timings;
inline bool routed6(std::istream &routes) {
    if (!routes)
        return true; // Unknown platform: leave address selection to curl.
    std::string line;
    while (std::getline(routes, line)) {
        std::istringstream row(line);
        std::string dst, mask, src, srcmask, gw, metric, ref, use, dev;
        unsigned flags = 0;
        if (row >> dst >> mask >> src >> srcmask >> gw >> metric >> ref >> use >> std::hex >> flags >>
            dev) {
            if (mask == "00" && dst == std::string(32, '0') && (flags & 1) && !(flags & 0x200) &&
                dev != "lo")
                return true;
        }
    }
    return false;
}
inline long budget(long left, long initial, int attempt) {
    // curl 7.81 may split connect time across candidates. Leave the second
    // attempt enough time for the 1+2+4s SYN retransmission schedule.
    return std::min(left, attempt == 1 ? initial : std::max(initial, 16000L));
}
inline void measure(CURL *h, int n, CURLcode code) {
    const auto p = progress(h);
    long fresh = 0, status = 0;
    char *ip = nullptr;
    curl_easy_getinfo(h, CURLINFO_NUM_CONNECTS, &fresh);
    curl_easy_getinfo(h, CURLINFO_PRIMARY_IP, &ip);
    curl_easy_getinfo(h, CURLINFO_RESPONSE_CODE, &status);
    if (timings.size() >= 2600)
        return;
    // Cumulative milliseconds since start. Never record the address itself.
    timings += "MAP " + std::to_string(transfers) + "." + std::to_string(n) + " " +
               (!ip || !*ip                                      ? "-"
                : std::string(ip).find(':') == std::string::npos ? "v4"
                                                                 : "v6") +
               (fresh ? " new" : "") + " dns=" + std::to_string(p.dns / 1000) +
               " tcp=" + std::to_string(p.tcp / 1000) + " tls=" + std::to_string(p.tls / 1000) +
               " first=" + std::to_string(p.first / 1000) + " ms http=" + std::to_string(status) +
               " curl=" + std::to_string(int(code)) + "\n";
}
// One additional chance for DNS/TCP only. Never infer non-delivery from
// CURLE_OPERATION_TIMEDOUT or missing response data alone. On older curl, or
// if the before-request callback is unavailable, do the original single try.
inline CURLcode perform(CURL *h, long total_ms, long connect_ms) {
    using namespace std::chrono;
    undelivered = false;
    ++transfers;
    std::ifstream routes("/proc/net/ipv6_route");
    curl_easy_setopt(h, CURLOPT_IPRESOLVE,
                     routed6(routes) ? long(CURL_IPRESOLVE_WHATEVER) : long(CURL_IPRESOLVE_V4));
    curl_easy_setopt(h, CURLOPT_TCP_KEEPALIVE, 1L);
    auto attempt = [&](long ms, int n) {
        if (ms < 1 ||
            curl_easy_setopt(h, CURLOPT_CONNECTTIMEOUT_MS, budget(ms, connect_ms, n)) != CURLE_OK ||
            curl_easy_setopt(h, CURLOPT_TIMEOUT_MS, ms) != CURLE_OK)
            return CURLE_FAILED_INIT;
        auto code = curl_easy_perform(h);
        measure(h, n, code);
        return code;
    };
#if LIBCURL_VERSION_NUM >= 0x075000
    auto end = steady_clock::now() + milliseconds(total_ms);
    bool reached = false;
    bool guarded = curl_easy_setopt(h, CURLOPT_PREREQDATA, &reached) == CURLE_OK &&
                   curl_easy_setopt(h, CURLOPT_PREREQFUNCTION, &on_connected) == CURLE_OK;
    auto before = [&](CURLcode code) {
        long status = 0;
        return guarded && !reached && code != CURLE_OK &&
               curl_easy_getinfo(h, CURLINFO_RESPONSE_CODE, &status) == CURLE_OK &&
               retry_connect(code, true, status, progress(h));
    };
    auto code = attempt(total_ms, 1);
    if (before(code) && steady_clock::now() + milliseconds(1750) < end) {
        request_check();
        std::this_thread::sleep_for(milliseconds(250));
        auto left = duration_cast<milliseconds>(end - steady_clock::now()).count();
        if (left >= 1500)
            code = attempt(long(left), 2);
    }
    undelivered = before(code);
    curl_easy_setopt(h, CURLOPT_PREREQFUNCTION, nullptr);
    curl_easy_setopt(h, CURLOPT_PREREQDATA, nullptr);
    return code;
#else
    return attempt(total_ms, 1);
#endif
}

inline std::string describe(CURLcode code, long status, const Progress &p, curl_off_t body_bytes) {
    if (code == CURLE_OK) {
        if (status == 200)
            return {};
        // Preserve the exact 429 token. Only the scheduler owns rate-limit retries.
        std::string message = "MAP HTTP " + std::to_string(status);
        if (status == 401)
            return message + "，请检查个人密钥";
        if (status == 403)
            return message + "，请检查模型访问权限";
        if (status >= 500 && status < 600)
            return message + "，服务暂时不可用";
        return message;
    }
    switch (code) {
        case CURLE_COULDNT_RESOLVE_HOST:
            return "MAP 域名解析失败，请检查网络 DNS";
        case CURLE_COULDNT_CONNECT:
            return "MAP 无法建立连接，请在设置中检查网络";
        case CURLE_SSL_CONNECT_ERROR:
            return "MAP 安全连接握手失败";
        case CURLE_PEER_FAILED_VERIFICATION:
        case CURLE_SSL_CACERT_BADFILE:
            return "MAP 证书验证失败，请检查系统时间和证书";
        case CURLE_OPERATION_TIMEDOUT:
            // On a reused HTTP connection tcp/tls can both be zero. Request and
            // body counters take precedence. Do not replay a timed-out POST.
            if (status >= 200)
                return "MAP 接收回复超时，未自动重发";
            if (!p.valid)
                return "MAP 请求超时，未自动重发";
            if (p.uploaded >= body_bytes && body_bytes > 0)
                return "MAP 等待回复超时，未自动重发";
            if (p.uploaded > 0 || p.request > 0 || p.first > 0)
                return "MAP 传输超时，未自动重发";
            if (p.ready > 0 || p.tls > 0)
                return "MAP 发送请求超时";
            if (p.tcp > 0)
                return "MAP 安全连接握手超时";
            if (p.dns > 0)
                return "MAP 建立连接超时，请在设置中检查网络";
            return "MAP 域名解析超时，请检查热点和 DNS";
        case CURLE_WRITE_ERROR:
            return "MAP 回复过大或本机接收失败";
        case CURLE_SEND_ERROR:
            return "MAP 发送中断，未自动重发";
        case CURLE_PARTIAL_FILE:
        case CURLE_GOT_NOTHING:
        case CURLE_RECV_ERROR:
            return "MAP 回复中断，未自动重发";
        default:
            return "MAP 请求失败 " + std::to_string(int(code));
    }
}

inline std::string failure(CURL *h, CURLcode code, long status, curl_off_t body_bytes) {
    if ((code != CURLE_OK && code != CURLE_WRITE_ERROR) || status >= 500)
        request_check();
    return describe(code, status, progress(h), body_bytes);
}
} // namespace map_network
