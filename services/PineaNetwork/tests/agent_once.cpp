#define PINEA_TEST_ONLY
#include "model.hpp"
int main() {
    if (!getuid())
        return 70;
    alarm(52);
    native_agent::Job job("1");
    auto request = native_agent::make_request(job);
    native_agent::MAP send;
    goagent::Hooks hooks;
    hooks.alive = [&] { return job.active(); };
    hooks.model = [&](auto *req, int timeout) {
        auto result = send(req, timeout);
        auto root = native_agent::parse(result);
        auto choice = cJSON_GetArrayItem(cJSON_GetObjectItem(root.get(), "choices"), 0);
        auto msg = cJSON_GetObjectItem(choice, "message");
        auto reason = native_agent::str(choice, "finish_reason");
        cout << "stop=" << (reason == "stop") << " length=" << (reason == "length")
             << " content_bytes=" << native_agent::str(msg, "content").size()
             << " tools=" << cJSON_GetArraySize(cJSON_GetObjectItem(msg, "tool_calls")) << " tokens="
             << get(own(cJSON_Duplicate(cJSON_GetObjectItem(root.get(), "usage"), 1)),
                    "completion_tokens", "?")
             << endl;
        return result;
    };
    hooks.tool = [](const goagent::Call &) { return string("{}"); };
    auto answer = goagent::run(request.get(), hooks);
    job.complete(answer.state == "done" ? "done" : "failed",
                 send.error.empty() ? answer.text : send.error, answer.tokens);
}
