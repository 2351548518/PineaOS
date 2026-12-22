#pragma once
#include "../memory/records.hpp"
#include "../skills/packages.hpp"

namespace goctx {
namespace detail {
inline string lookup(const string &sid, const string &tool, const cJSON *args) {
    check(cJSON_IsObject(args));
    auto op = value(at(args, "op"));
    if (tool == "go_skill")
        return skills(sid, args, op);
    check(tool == "go_memory");
    return memory_lookup(sid, args, op);
}
} // namespace detail

inline std::string invoke(const std::string &sid, const std::string &tool, const cJSON *args) {
    try {
        return detail::lookup(sid, tool, args);
    } catch (const std::exception &) {
        return R"({"error":"只可读取当前会话中已共享的记忆和已启用的技能，请检查名称或分页位置"})";
    }
}

} // namespace goctx
