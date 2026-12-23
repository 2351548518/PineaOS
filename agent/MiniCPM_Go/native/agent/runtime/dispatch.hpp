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
    // Only refer to field names from the frozen declaration. Do not echo
    // strings, commands, unexpected keys or arbitrary enum values into a retry.
    static bool matches(const cJSON *value, const cJSON *type, int depth = 0, string *issue = nullptr,
                        const char *field = nullptr) {
        auto invalid = [&](const string &why, const char *key = nullptr) {
            if (issue) {
                const string name = key ? key : field ? field : "";
                const bool safe =
                    !name.empty() && name.size() <= 48 &&
                    name.find_first_not_of(
                        "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-") ==
                        string::npos;
                *issue = (safe ? "字段 " + name + " " : "") + why;
            }
            return false;
        };
        if (!type || !value || depth > 12)
            return invalid("结构无效");
        auto kind = str(type, "type");
        if ((kind == "string" && !cJSON_IsString(value)) ||
            (kind == "number" && !cJSON_IsNumber(value)) ||
            (kind == "boolean" && !cJSON_IsBool(value)) ||
            (kind == "integer" &&
             (!cJSON_IsNumber(value) || std::trunc(value->valuedouble) != value->valuedouble)) ||
            (kind == "object" && !cJSON_IsObject(value)) || (kind == "array" && !cJSON_IsArray(value)))
            return invalid("需要 " + kind + " 类型");
        auto choices = cJSON_GetObjectItemCaseSensitive(type, "enum");
        if (choices) {
            bool ok = false;
            for (auto o = choices->child; o; o = o->next)
                if (cJSON_Compare(o, value, 1)) {
                    ok = true;
                    break;
                }
            if (!ok)
                return invalid("只能使用当前声明中的可选值");
        }
        if (cJSON_IsArray(value)) {
            auto item = cJSON_GetObjectItemCaseSensitive(type, "items");
            if (item)
                for (auto x = value->child; x; x = x->next)
                    if (!matches(x, item, depth + 1, issue, field))
                        return false;
        }
        if (cJSON_IsObject(value)) {
            auto props = cJSON_GetObjectItemCaseSensitive(type, "properties");
            auto req = cJSON_GetObjectItemCaseSensitive(type, "required");
            bool strict = cJSON_IsFalse(cJSON_GetObjectItemCaseSensitive(type, "additionalProperties"));
            if (req)
                for (auto f = req->child; f; f = f->next)
                    if (!cJSON_IsString(f) || !cJSON_GetObjectItemCaseSensitive(value, f->valuestring))
                        return invalid("为必填项", cJSON_GetStringValue(f));
            for (auto v = value->child; v; v = v->next) {
                if (!v->string || cJSON_GetObjectItemCaseSensitive(value, v->string) != v)
                    return invalid("含有重复或无效字段");
                auto spec = cJSON_GetObjectItemCaseSensitive(props, v->string);
                if (!spec && strict)
                    return invalid("含有未声明的字段，请移除多余参数");
                if (spec && !matches(v, spec, depth + 1, issue, spec->string))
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
                    string issue;
                    if (matches(c.args, cJSON_GetObjectItemCaseSensitive(fn, "parameters"), 0, &issue))
                        return {};
                    return "参数不符合本步声明，未执行。" + issue + "。";
                }
            }
        return "本步未提供此工具，未执行。请按最新工具列表与观察结果重新选择。";
    }
};
} // namespace runtime64
} // namespace native_agent
