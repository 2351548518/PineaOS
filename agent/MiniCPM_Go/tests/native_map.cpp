// Offline cases only. This test never opens a socket, reads MAP credentials or
// sends a model request. Build with g++ -std=c++17 native_map.cpp -lcurl.
#include "../native/agent/models/map_network.hpp"
#include <cassert>
#include <cstdio>

int main() {
    using namespace map_network;
    std::istringstream empty("");
    assert(!routed6(empty));
    std::istringstream reject("00000000000000000000000000000000 00 src 00 gw x x x 00200200 lo\n");
    assert(!routed6(reject));
    std::istringstream available(
        "00000000000000000000000000000000 00 src 00 gw x x x 00000003 wlan0\n");
    assert(routed6(available));
    assert(budget(35000, 7000, 1) == 7000 && budget(23000, 7000, 2) == 16000 &&
           budget(1300, 7000, 2) == 1300);
    constexpr auto expires = CURLE_OPERATION_TIMEDOUT;
    Progress p{};
    int cases = 0;
    const auto check = [&](CURLcode code, long status, const char *needle) {
        std::string message = describe(code, status, p, 128);
        assert(message.size() <= 120 && message.find(needle) != std::string::npos);
        ++cases;
    };
    assert(describe(CURLE_OK, 200, p, 128).empty());
    assert(describe(CURLE_OK, 429, p, 128) == "MAP HTTP 429");
    check(CURLE_OK, 401, "密钥");
    check(CURLE_OK, 403, "权限");
    check(CURLE_OK, 503, "服务暂时不可用");
    check(CURLE_COULDNT_RESOLVE_HOST, 0, "域名解析失败");
    check(CURLE_COULDNT_CONNECT, 0, "无法建立连接");
    check(CURLE_PEER_FAILED_VERIFICATION, 0, "证书");
    check(CURLE_SSL_CONNECT_ERROR, 0, "握手失败");
    check(expires, 0, "域名解析超时");
    p.dns = 1000;
    check(expires, 0, "建立连接超时");
    p.tcp = 8000;
    check(expires, 0, "握手超时");
    p.tls = 15000;
    check(expires, 0, "发送请求超时");
    p.ready = 20000;
    p.request = 400;
    p.uploaded = 73;
    check(expires, 0, "传输超时");
    p.uploaded = 128;
    check(expires, 0, "等待回复超时");
    check(expires, 200, "接收回复超时");
    check(CURLE_RECV_ERROR, 200, "未自动重发");
    check(CURLE_SEND_ERROR, 0, "未自动重发");
    check(CURLE_WRITE_ERROR, 200, "本机接收失败");
    // libcurl may report zero DNS/TCP/TLS times for connection reuse.
    p = {};
    p.request = 512;
    p.uploaded = 128;
    check(expires, 0, "等待回复超时");
    check(expires, 100, "等待回复超时");
    check(expires, 200, "接收回复超时");
    auto retry = [&](bool expected, CURLcode code = CURLE_OPERATION_TIMEDOUT, bool before = true,
                     long status = 0) {
        assert(retry_connect(code, before, status, p) == expected);
        ++cases;
    };
    retry(false); // HTTP keep-alive, request already sent
    p = {};
    retry(true, CURLE_COULDNT_RESOLVE_HOST);
    retry(true, CURLE_COULDNT_CONNECT);
    retry(true);
    retry(false, CURLE_OPERATION_TIMEDOUT, false); // callback fired before issue
    retry(false, CURLE_OPERATION_TIMEDOUT, true, 429);
    retry(false, CURLE_SSL_CONNECT_ERROR);
    retry(false, CURLE_PEER_FAILED_VERIFICATION);
    retry(false, CURLE_RECV_ERROR);
    retry(false, CURLE_SEND_ERROR);
    p.dns = 100;
    retry(true);
    p.tcp = 500;
    retry(false);
    p = {};
    p.request = 1;
    retry(false);
    p = {};
    p.uploaded = 1;
    retry(false);
    p = {};
    p.valid = false;
    retry(false);
    check(expires, 0, "请求超时");
    std::printf("MAP offline diagnosis: %d checks passed\n", cases + 2);
}
