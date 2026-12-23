#pragma once
#include <cjson/cJSON.h>
#include <cstring>

namespace native_agent::runtime64 {
// A command can print a plausible answer before failing. Share one rule for
// branch selection, independent file readback and the final evidence report.
inline bool confirmedCommand(const cJSON *r) {
    auto field = [&](const char *key) { return cJSON_GetObjectItemCaseSensitive(r, key); };
    const auto code = field("exit_code"), state = field("state");
    return cJSON_IsNumber(code) && code->valuedouble == 0 && cJSON_IsFalse(field("timed_out")) &&
           cJSON_IsFalse(field("truncated")) && !field("error") &&
           (!field("dispatched") || cJSON_IsTrue(field("dispatched"))) &&
           (!field("ok") || cJSON_IsTrue(field("ok"))) &&
           (!state || (cJSON_IsString(state) && std::strcmp(state->valuestring, "done") == 0));
}
} // namespace native_agent::runtime64
