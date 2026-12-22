// Run only with explicit permission. Uses the real Agent transport on the board.
#include "transport.hpp"
#include <iostream>
int main() {
    using namespace native_agent;
    if (!getuid() || curl_global_init(CURL_GLOBAL_DEFAULT))
        return 70;
    auto t = Clock::now();
    try {
        MAP send;
        auto req = parse(
            R"({"model":"MiniCPM5-2B","messages":[{"role":"user","content":"只回答数字，六加七是多少？"}],"max_tokens":1500,"temperature":0.1,"stream":false})");
        try {
            auto reply = parse(send(req.get(), 35000));
            auto item = cJSON_GetArrayItem(cJSON_GetObjectItemCaseSensitive(reply.get(), "choices"), 0);
            auto content = str(cJSON_GetObjectItemCaseSensitive(item, "message"), "content");
            cout << "MiniCPM5-2B reply=" << !content.empty()
                 << " expected=" << (content.find("13") != string::npos)
                 << " stop=" << (str(item, "finish_reason") == "stop") << " elapsed_ms="
                 << chrono::duration_cast<chrono::milliseconds>(Clock::now() - t).count() << endl;
            return content.empty() ? 1 : 0;
        } catch (...) {
            cout << "failed " << send.error << endl;
            return 1;
        }
    } catch (...) {
        return 2;
    }
}
