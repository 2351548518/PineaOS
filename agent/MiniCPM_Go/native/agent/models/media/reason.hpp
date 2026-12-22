#pragma once
#include "../registry.hpp"
// A single, non-streaming MAP turn. The caller owns the key and the decision
// to send this specific input. No files, history, tools or retries are added.
#include <cjson/cJSON.h>
#include <curl/curl.h>
#include "../map_network.hpp"
#include <openssl/evp.h>
#include <algorithm>
#include <memory>
#include <stdexcept>
#include <string>

namespace goflow {
namespace map_detail {
using std::string;
using Doc = std::unique_ptr<cJSON, decltype(&cJSON_Delete)>;

inline void ensure(bool ok, const char *message = "MAP 返回格式无效") {
    if (!ok)
        throw std::invalid_argument(message);
}
inline string trim(const string &s) {
    auto start = s.find_first_not_of(" \t\r\n");
    return start == string::npos ? string()
                                 : s.substr(start, s.find_last_not_of(" \t\r\n") - start + 1);
}
inline bool valid_text(const string &s) {
    for (size_t i = 0; i < s.size();) {
        unsigned char c = s[i++];
        if (c < 128) {
            if ((c < 32 && c != '\n' && c != '\r' && c != '\t') || c == 127)
                return false;
            continue;
        }
        if (c < 194 || c > 244)
            return false;
        unsigned count = c < 224 ? 1 : c < 240 ? 2 : 3;
        if (count > s.size() - i)
            return false;
        unsigned char d = s[i];
        if ((c == 224 && d < 160) || (c == 237 && d >= 160) || (c == 240 && d < 144) ||
            (c == 244 && d >= 144))
            return false;
        while (count--)
            if ((s[i++] & 192) != 128)
                return false;
    }
    return true;
}
inline cJSON *added(cJSON *value) {
    if (!value)
        throw std::bad_alloc();
    return value;
}
inline cJSON *append(cJSON *array) {
    Doc item(added(cJSON_CreateObject()), cJSON_Delete);
    if (!cJSON_AddItemToArray(array, item.get()))
        throw std::bad_alloc();
    return item.release();
}
inline string payload(const string *jpeg, const string &prompt) {
    ensure(prompt.size() <= 16384 && valid_text(prompt) && !trim(prompt).empty(),
           "请提供 16 KiB 以内的 UTF-8 提示");
    Doc body(added(cJSON_CreateObject()), cJSON_Delete);
    added(cJSON_AddStringToObject(body.get(), "model",
                                  jpeg ? pinea_models::vision : pinea_models::reason));
    added(cJSON_AddBoolToObject(body.get(), "stream", 0));
    added(cJSON_AddNumberToObject(body.get(), "temperature", 0.1));
    added(cJSON_AddNumberToObject(body.get(), "max_tokens", jpeg ? 768 : 512));
    auto options = added(cJSON_AddObjectToObject(body.get(), "chat_template_kwargs"));
    added(cJSON_AddBoolToObject(options, "enable_thinking", 0));
    auto user = append(added(cJSON_AddArrayToObject(body.get(), "messages")));
    added(cJSON_AddStringToObject(user, "role", "user"));
    if (jpeg) {
        const string &raw = *jpeg;
        ensure(raw.size() >= 5 && raw.size() <= 2 * 1024 * 1024 && !raw.compare(0, 3, "\xff\xd8\xff") &&
                   !raw.compare(raw.size() - 2, 2, "\xff\xd9"),
               "请输入不超过 2 MiB 的 JPEG");
        string uri = "data:image/jpeg;base64,";
        const auto start = uri.size(), bytes = 4 * ((raw.size() + 2) / 3);
        uri.resize(start + bytes + 1);
        int n = EVP_EncodeBlock(reinterpret_cast<unsigned char *>(uri.data() + start),
                                reinterpret_cast<const unsigned char *>(raw.data()), int(raw.size()));
        ensure(n == int(bytes), "图像编码失败");
        auto parts = added(cJSON_AddArrayToObject(user, "content"));
        auto image = append(parts);
        added(cJSON_AddStringToObject(image, "type", "image_url"));
        auto url = added(cJSON_AddObjectToObject(image, "image_url"));
        added(cJSON_AddStringToObject(url, "url", uri.c_str()));
        auto question = append(parts);
        added(cJSON_AddStringToObject(question, "type", "text"));
        added(cJSON_AddStringToObject(question, "text", prompt.c_str()));
    } else
        added(cJSON_AddStringToObject(user, "content", prompt.c_str()));
    std::unique_ptr<char, decltype(&cJSON_free)> data(cJSON_PrintUnformatted(body.get()), cJSON_free);
    if (!data)
        throw std::bad_alloc();
    return data.get();
}

inline const cJSON *field(const cJSON *node, const char *key) {
    return cJSON_IsObject(node) ? cJSON_GetObjectItemCaseSensitive(node, key) : nullptr;
}
inline string value(const cJSON *item) {
    ensure(cJSON_IsString(item) && item->valuestring);
    return item->valuestring;
}
inline string answer(const string &raw) {
    ensure(raw.size() <= 262144 && raw.find('\0') == string::npos &&
           raw.find("\\u0000") == string::npos);
    Doc root(cJSON_ParseWithOpts(raw.c_str(), nullptr, 1), cJSON_Delete);
    auto choices = field(root.get(), "choices");
    auto error = field(root.get(), "error");
    ensure((!error || cJSON_IsNull(error)) && cJSON_IsArray(choices) && choices->child);
    auto choice = choices->child;
    auto stop = field(choice, "finish_reason");
    ensure(!stop || cJSON_IsNull(stop) || value(stop) == "stop", "MAP 回复被截断或未正常结束");
    auto msg = field(choice, "message");
    auto role = field(msg, "role"), tools = field(msg, "tool_calls"), fn = field(msg, "function_call");
    ensure((!role || value(role) == "assistant") && (!fn || cJSON_IsNull(fn)) &&
           (!tools || cJSON_IsNull(tools) || (cJSON_IsArray(tools) && !tools->child)));
    auto content = field(msg, "content");
    string text;
    if (cJSON_IsArray(content)) {
        for (auto part = content->child; part; part = part->next) {
            ensure(value(field(part, "type")) == "text");
            text += value(field(part, "text"));
        }
    } else
        text = value(content);
    text = trim(text);
    // Some MAP templates prepend an empty thinking block even when disabled.
    if (text.compare(0, 7, "<think>") == 0) {
        auto close = text.find("</think>", 7);
        ensure(close != string::npos, "MAP 未返回最终答案");
        text = trim(text.substr(close + 8));
    }
    ensure(!text.empty() && text.size() <= 16384 && valid_text(text) &&
               text.find("<think>") == string::npos && text.find("</think>") == string::npos,
           "MAP 未返回有效文本");
    return text;
}

inline size_t receive(char *ptr, size_t size, size_t count, void *data) noexcept {
    auto &out = *static_cast<string *>(data);
    if (!size || count > (262144 - out.size()) / size)
        return 0;
    try {
        out.append(ptr, size * count);
        return size * count;
    } catch (...) {
        return 0;
    }
}
inline string complete(const string &key, const string *jpeg, const string &prompt) {
    ensure(key.size() >= 8 && key.size() < 2048 &&
               std::all_of(key.begin(), key.end(), [](unsigned char c) { return c >= 33 && c <= 126; }),
           "请检查个人 MAP 配置");
    const auto data = payload(jpeg, prompt);
    string result;
    std::unique_ptr<curl_slist, decltype(&curl_slist_free_all)> headers(nullptr, curl_slist_free_all);
    for (const auto &line :
         {string("Content-Type: application/json"), "Authorization: Bearer " + key}) {
        auto next = curl_slist_append(headers.get(), line.c_str());
        if (!next)
            throw std::bad_alloc();
        headers.release();
        headers.reset(next);
    }
    std::unique_ptr<CURL, decltype(&curl_easy_cleanup)> h(curl_easy_init(), curl_easy_cleanup);
    ensure(h != nullptr, "MAP 连接初始化失败");
    auto set = [&](CURLoption option, auto arg) {
        ensure(curl_easy_setopt(h.get(), option, arg) == CURLE_OK, "MAP 连接参数不可用");
    };
    set(CURLOPT_URL, "https://api.modelbest.cn/v1/chat/completions");
#if LIBCURL_VERSION_NUM >= 0x075500
    set(CURLOPT_PROTOCOLS_STR, "https");
#else
    set(CURLOPT_PROTOCOLS, long(CURLPROTO_HTTPS));
#endif
    set(CURLOPT_PROXY, "");
    set(CURLOPT_NOPROXY, "*");
    set(CURLOPT_NETRC, long(CURL_NETRC_IGNORED));
    set(CURLOPT_FOLLOWLOCATION, 0L);
    set(CURLOPT_SSL_VERIFYPEER, 1L);
    set(CURLOPT_SSL_VERIFYHOST, 2L);
    set(CURLOPT_NOSIGNAL, 1L);
    set(CURLOPT_HTTPHEADER, headers.get());
    set(CURLOPT_POSTFIELDSIZE, long(data.size()));
    set(CURLOPT_POSTFIELDS, data.c_str());
    set(CURLOPT_WRITEFUNCTION, &receive);
    set(CURLOPT_WRITEDATA, &result);
    const auto code = map_network::perform(h.get(), 20000L, 6000L);
    long status = 0;
    if (curl_easy_getinfo(h.get(), CURLINFO_RESPONSE_CODE, &status) != CURLE_OK)
        status = 0;
    if (code != CURLE_OK || status != 200)
        throw std::runtime_error(map_network::failure(h.get(), code, status, data.size()));
    return answer(result);
}
} // namespace map_detail

inline std::string vision(const std::string &key, const std::string &jpeg, const std::string &prompt) {
    return map_detail::complete(key, &jpeg, prompt);
}
inline std::string reason(const std::string &key, const std::string &prompt) {
    return map_detail::complete(key, nullptr, prompt);
}
} // namespace goflow
