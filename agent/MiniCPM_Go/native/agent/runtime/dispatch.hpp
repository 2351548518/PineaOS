#pragma once
#include "../models/model.hpp"
#include <cmath>

namespace native_agent {
namespace runtime64 {
// Freeze the exact advertised schema for one model generation. Static loop
// admission alone does not account for new observations or consumed permits.
struct Dispatch {
    Json tools = own(nullptr);
    void bind(const cJSON *list) {
        tools = own(list ? cJSON_Duplicate(list, 1) : nullptr);
        if (list && !tools)
            throw bad_alloc();
    }
    static bool matches(const cJSON *value, const cJSON *type, int depth = 0) {
        if (!type || !value || depth > 12)
            return false;
        auto kind = str(type, "type");
        if ((kind == "string" && !cJSON_IsString(value)) ||
            (kind == "number" && !cJSON_IsNumber(value)) ||
            (kind == "boolean" && !cJSON_IsBool(value)) ||
            (kind == "integer" &&
             (!cJSON_IsNumber(value) || std::trunc(value->valuedouble) != value->valuedouble)) ||
            (kind == "object" && !cJSON_IsObject(value)) || (kind == "array" && !cJSON_IsArray(value)))
            return false;
        auto choices = cJSON_GetObjectItemCaseSensitive(type, "enum");
        if (choices) {
            bool ok = false;
            for (auto o = choices->child; o; o = o->next)
                if (cJSON_Compare(o, value, 1)) {
                    ok = true;
                    break;
                }
            if (!ok)
                return false;
        }
        if (cJSON_IsArray(value)) {
            auto item = cJSON_GetObjectItemCaseSensitive(type, "items");
            if (item)
                for (auto x = value->child; x; x = x->next)
                    if (!matches(x, item, depth + 1))
                        return false;
        }
        if (cJSON_IsObject(value)) {
            auto props = cJSON_GetObjectItemCaseSensitive(type, "properties");
            auto req = cJSON_GetObjectItemCaseSensitive(type, "required");
            bool strict = cJSON_IsFalse(cJSON_GetObjectItemCaseSensitive(type, "additionalProperties"));
            if (req)
                for (auto f = req->child; f; f = f->next)
                    if (!cJSON_IsString(f) || !cJSON_GetObjectItemCaseSensitive(value, f->valuestring))
                        return false;
            for (auto v = value->child; v; v = v->next) {
                if (!v->string || cJSON_GetObjectItemCaseSensitive(value, v->string) != v)
                    return false;
                auto spec = cJSON_GetObjectItemCaseSensitive(props, v->string);
                if (spec ? !matches(v, spec, depth + 1) : strict)
                    return false;
            }
        }
        return true;
    }
    string deny(const goagent::Call &c) const {
        if (tools)
            for (auto x = tools->child; x; x = x->next) {
                auto fn = cJSON_GetObjectItemCaseSensitive(x, "function");
                if (str(fn, "name") == c.name) {
                    if (matches(c.args, cJSON_GetObjectItemCaseSensitive(fn, "parameters")))
                        return {};
                    return "参数不符合本步声明，未执行。按当前字段与可选值修正。";
                }
            }
        return "本步未提供此工具，未执行。请按最新工具列表与观察结果重新选择。";
    }
};
} // namespace runtime64
} // namespace native_agent
