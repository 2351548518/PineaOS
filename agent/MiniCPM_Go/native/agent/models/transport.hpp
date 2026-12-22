#pragma once
#include "../runtime/run.hpp"
#include "map_network.hpp"
#include <curl/curl.h>
namespace native_agent {
// Only the first-party MiniCPM endpoint. No redirects, proxies or CLI secrets.
class MAP {
    unique_ptr<CURL, decltype(&curl_easy_cleanup)> conn{curl_easy_init(), curl_easy_cleanup};
    struct curl_slist *headers = nullptr;
    static size_t receive(char *buf, size_t size, size_t n, void *user) noexcept {
        auto &body = *static_cast<string *>(user);
        if (size && n > (1048576 - body.size()) / size)
            return 0;
        try {
            body.append(buf, size * n);
            return size * n;
        } catch (...) {
            return 0;
        }
    }

  public:
    string error;
    curl_off_t retryAfter = 0;
    MAP() {
        if (!conn)
            throw runtime_error("curl");
#ifdef PINEA_TEST_ONLY
        auto key = firstLine("/proc/self/fd/3");
        close(3);
#else
        auto key = firstLine("map.key");
#endif
        check(key.size() >= 8 && key.size() < 2048 && key.find_first_of(" \r\n\t") == string::npos,
              "请检查个人 MAP 配置");
        headers = curl_slist_append(nullptr, "Content-Type: application/json");
        auto *next = curl_slist_append(headers, ("Authorization: Bearer " + key).c_str());
        if (!next || !headers) {
            curl_slist_free_all(headers);
            throw bad_alloc();
        }
        headers = next;
        auto h = conn.get();
        curl_easy_setopt(h, CURLOPT_URL, "https://api.modelbest.cn/v1/chat/completions");
        curl_easy_setopt(h, CURLOPT_HTTPHEADER, headers);
        curl_easy_setopt(h, CURLOPT_PROXY, "");
        curl_easy_setopt(h, CURLOPT_ACCEPT_ENCODING, "");
        curl_easy_setopt(h, CURLOPT_SSL_VERIFYPEER, 1L);
        curl_easy_setopt(h, CURLOPT_SSL_VERIFYHOST, 2L);
        curl_easy_setopt(h, CURLOPT_FOLLOWLOCATION, 0L);
        curl_easy_setopt(h, CURLOPT_NOSIGNAL, 1L);
        curl_easy_setopt(h, CURLOPT_WRITEFUNCTION, &MAP::receive);
    }
    MAP(const MAP &) = delete;
    ~MAP() {
        curl_slist_free_all(headers);
    }
    string operator()(const cJSON *body, int timeout) {
        error.clear();
        retryAfter = 0;
        auto h = conn.get();
        const auto data = dump(body);
        if (data.size() > 640 * 1024 || timeout <= 0)
            throw runtime_error("payload");
        string result;
        curl_easy_setopt(h, CURLOPT_WRITEDATA, &result);
        curl_easy_setopt(h, CURLOPT_POSTFIELDSIZE, long(data.size()));
        curl_easy_setopt(h, CURLOPT_POSTFIELDS, data.data());
#ifdef PINEA_TEST_ONLY
        // Test driver owns a single private working directory for all test cases.
#ifdef PINEA_QA53
        int count = open("../.calls", O_WRONLY | O_APPEND | O_NOFOLLOW | O_CLOEXEC, 0600);
        constexpr long quota = 537;
#else
        int count = open(".calls", O_WRONLY | O_APPEND | O_CREAT | O_NOFOLLOW | O_CLOEXEC, 0600);
        constexpr long quota = 30;
#endif
        struct stat st{};
        bool permitted =
            count >= 0 && !fstat(count, &st) && st.st_size < quota && write(count, "+", 1) == 1;
        if (count >= 0)
            close(count);
        if (!permitted)
            throw runtime_error("synthetic quota");
#endif
        auto code = map_network::perform(h, min(timeout, 35000), 7000L);
        long status = 0;
        curl_easy_getinfo(h, CURLINFO_RESPONSE_CODE, &status);
        if (code != CURLE_OK || status != 200) {
            if (code == CURLE_OK && status == 429)
                curl_easy_getinfo(h, CURLINFO_RETRY_AFTER, &retryAfter);
            error = map_network::failure(h, code, status, data.size());
            throw runtime_error("MAP");
        }
        return result;
    }
};
} // namespace native_agent
