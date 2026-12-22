// Offline coverage for independent memory selection, skill paging and input boundaries.
#include "../memory/recall.hpp"
#include "../skills/discovery.hpp"
#include "../context/context.hpp"
#include <cassert>
#include <iostream>

int main() {
    using namespace goctx51::detail;
    namespace wire = goctx::detail;
    auto query = terms("比较 memory 和存储，MEMORY 不重复");
    assert(query.count("memory") == 1 && query.count("存储") == 1);
    const std::map<int, std::string> rows{{1, "memory 存储"}, {2, "memory 存储"}, {3, "unrelated"},
                                          {4, "用中文回答"},  {5, "叫我同学"},    {6, "保持简洁"}};
    auto chosen = recall(query, rows);
    assert(cJSON_GetArraySize(chosen.get()) == 3);
    assert(wire::number(wire::at(cJSON_GetArrayItem(chosen.get(), 0), "id"), 1, 6) == 2);
    assert(wire::dump(chosen).find("unrelated") == std::string::npos);

    std::string full;
    for (int i = 0; i < 1200; i++)
        full += "甲乙丙";
    auto first = wire::parsed(wire::page("sample", full, 0));
    auto next = wire::number(wire::at(first.get(), "next_offset"), 1, 2200);
    auto second = wire::parsed(wire::page("sample", full, next));
    assert(wire::value(wire::at(first.get(), "text")) + wire::value(wire::at(second.get(), "text")) ==
           full);
    assert(!wire::at(second.get(), "next_offset"));
    auto args = wire::parsed(R"({"op":"load","name":"sample"})");
    for (auto key : {"go_memory", "go_skill", "unknown"}) {
        auto rejected = wire::parsed(goctx::invoke("../unsafe", key, args.get()));
        assert(wire::at(rejected.get(), "error"));
    }
    std::cout << "PASS memory ranking, permission boundaries and Unicode skill paging\n";
}
