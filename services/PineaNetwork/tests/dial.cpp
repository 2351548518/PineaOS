// Real Agent libcurl options, public reachability probe only. No token and no chat POST.
#include "map_network.hpp"
#include <ctime>
#include <iostream>
static size_t drop(char *, size_t a, size_t b, void *) {
    return a * b;
}
static int count_dial(void *count, curl_socket_t, curlsocktype purpose) {
    if (purpose == CURLSOCKTYPE_IPCXN)
        ++*static_cast<int *>(count);
    return CURL_SOCKOPT_OK;
}
int main() {
    if (curl_global_init(CURL_GLOBAL_DEFAULT))
        return 1;
    int success = 0;
    for (int i = 0; i < 6; i++) {
        auto h = curl_easy_init();
        int n = 0;
        auto start = std::chrono::steady_clock::now();
        curl_easy_setopt(h, CURLOPT_URL, "https://api.modelbest.cn/v1/realtime");
        curl_easy_setopt(h, CURLOPT_PROXY, "");
        curl_easy_setopt(h, CURLOPT_NOSIGNAL, 1L);
        curl_easy_setopt(h, CURLOPT_WRITEFUNCTION, drop);
        curl_easy_setopt(h, CURLOPT_SOCKOPTFUNCTION, count_dial);
        curl_easy_setopt(h, CURLOPT_SOCKOPTDATA, &n);
        auto code = map_network::perform(h, 15000, 7000);
        long status = 0;
        curl_easy_getinfo(h, CURLINFO_RESPONSE_CODE, &status);
        auto d = std::chrono::duration_cast<std::chrono::milliseconds>(
            std::chrono::steady_clock::now() - start);
        if (code == CURLE_OK && status == 401)
            success++;
        std::cout << "rc=" << int(code) << " http=" << status << " sockets=" << n << " ms=" << d.count()
                  << std::endl;
        curl_easy_cleanup(h);
        std::this_thread::sleep_for(std::chrono::seconds(1));
    }
    std::cout << "reachable=" << success << "/6\n";
}
