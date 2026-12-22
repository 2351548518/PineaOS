#pragma once
// Caller owns the open per-session directory and the returned cJSON object.
// Validate raw JSON for embedded NULs before cJSON parsing. Invoke writes only
// after the caller's permission check. Treat all returned text as untrusted data.
#include "commands.hpp"
#include "lua.hpp"
#include <cjson/cJSON.h>

namespace sandbox {
namespace detail {
using Params = std::map<string, string>;
using JsonPtr = std::unique_ptr<cJSON, decltype(&cJSON_Delete)>;
inline Params fields(const cJSON *args) {
    require(cJSON_IsObject(args), "需要参数对象");
    Params p;
    for (auto arg = args->child; arg; arg = arg->next) {
        require(p.size() < 4 && arg->string && cJSON_IsString(arg) && arg->valuestring &&
                    !p.count(arg->string),
                "参数格式无效或重复");
        p.emplace(arg->string, arg->valuestring);
    }
    return p;
}
inline void exact(const Params &p, std::initializer_list<const char *> keys) {
    require(p.size() == keys.size(), "工具参数数量不符");
    for (auto key : keys)
        require(p.count(key), "工具缺少必要字段");
}
inline string files(const Workspace &ws, const Params &p, cJSON *out) {
    require(p.count("op"), "请指定文件操作");
    const auto &op = p.at("op");
    if (op == "list") {
        exact(p, {"op"});
        auto items = ws.list();
        auto array = cJSON_AddArrayToObject(out, "files");
        require(array, "内存不足");
        for (const auto &item : items) {
            auto row = cJSON_CreateObject();
            require(row, "内存不足");
            cJSON_AddItemToArray(array, row);
            cJSON_AddStringToObject(row, "name", item.name.c_str());
            cJSON_AddNumberToObject(row, "size", double(item.size));
        }
        return listing(items, false);
    }
    if (op == "read") {
        exact(p, {"op", "name"});
        auto data = ws.read(p.at("name"));
        cJSON_AddNumberToObject(out, "size", double(data.size()));
        return data;
    }
    if (op == "replace")
        exact(p, {"op", "name", "text", "original"});
    else {
        require(op == "create" || op == "append", "不支持此文件操作");
        exact(p, {"op", "name", "text"});
    }
    const auto size =
        ws.write(p.at("name"), op, p.at("text"), op == "replace" ? p.at("original") : string());
    cJSON_AddNumberToObject(out, "size", double(size));
    return "写入后已回读核对，" + std::to_string(size) + " 字节";
}
inline string dispatch(int dirfd, const string &tool, const cJSON *args, cJSON *out) {
    const auto p = fields(args);
    Workspace ws(dirfd);
    if (tool == "files")
        return files(ws, p, out);
    if (tool == "exec") {
        exact(p, {"command"});
        return pipeline(ws, p.at("command"));
    }
    require(tool == "code", "未知工具");
    if (p.count("name")) {
        exact(p, {"name"});
        return Program().evaluate(ws.read(p.at("name")));
    }
    exact(p, {"code"});
    if (p.at("code").rfind("lua:", 0) == 0)
        return lua(p.at("code").substr(4), "");
    return Program().evaluate(p.at("code"));
}
} // namespace detail
inline cJSON *run(int dirfd, const std::string &tool, const cJSON *args) {
    detail::JsonPtr result(cJSON_CreateObject(), cJSON_Delete);
    if (!result)
        return nullptr;
    try {
        const auto text = detail::dispatch(dirfd, tool, args, result.get());
        cJSON_AddBoolToObject(result.get(), "ok", 1);
        cJSON_AddStringToObject(result.get(), "text", text.c_str());
    } catch (const std::exception &e) {
        cJSON_AddBoolToObject(result.get(), "ok", 0);
        cJSON_AddStringToObject(result.get(), "error", e.what());
    }
    return result.release();
}
} // namespace sandbox
