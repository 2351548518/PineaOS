// Build with g++ -std=c++17 tests/mcp.cpp -lcjson -lsqlite3 -o /tmp/test-mcp51
// Run as minicpm-go, not root. No model calls, user files or sensor access.
#include "../native/agent/tools/mcp.hpp"
#include <cassert>
int main() {
    using namespace native_agent;
    using namespace native_agent::mcp51;
    if (geteuid() == 0)
        return 64;
    try {
        auto tools = own(cJSON_CreateArray());
        Catalog idle;
        idle.offer(tools.get(), "3", "早上好");
        assert(!idle.available());
        Catalog no;
        no.offer(tools.get(), "3", "不要调用 MCP 插件");
        assert(!no.available());
        Catalog c;
        c.offer(tools.get(), "3",
                "请使用 MCP 插件把 3723000 毫秒换算时长，再用测量摘要统计 12、16、20");
        assert(c.available() && c.has("mcp_duration") && c.has("mcp_measure"));
        assert(!c.has("mcp_list") && !c.has("bash"));
        assert(c.pending({}) && c.pending({"mcp_measure"}) &&
               !c.pending({"mcp_measure", "mcp_duration"}));
        std::cout << "definitions " << pack(tools) << std::endl;
        auto duration = c.call("mcp_duration", parse(R"({"milliseconds":3723000})").get());
        std::cout << duration << std::endl;
        assert(duration.find("1h 2m 3s") != string::npos);
        auto result = c.call("mcp_measure", parse(R"({"text":"12#16#20"})").get());
        std::cout << result << std::endl;
        assert(result.find("16.00") != string::npos);
        bool blocked = false;
        try {
            c.call("mcp_duration", parse(R"({"milliseconds":3.5})").get());
        } catch (const invalid_argument &) {
            blocked = true;
        }
        assert(blocked);
        bool unknown = false;
        try {
            c.call("mcp_undefined", obj().get());
        } catch (const invalid_argument &) {
            unknown = true;
        }
        assert(unknown);
        Catalog ls;
        auto listing = own(cJSON_CreateArray());
        ls.offer(listing.get(), "3", "请列出 MCP 插件清单");
        assert(ls.pending({}) && !ls.pending({"mcp_list"}));
        const auto names = ls.call("mcp_list", obj().get());
        assert(names.find("mcp_measure") != string::npos && names.find("mcp_duration") != string::npos);
        std::cout
            << "PASS MCP initialization, Cordis discovery, dispatch, schema, grants, pending receipts\n";
        return 0;
    } catch (const std::exception &e) {
        std::cerr << "MCP failed " << e.what() << '\n';
        return 1;
    }
}
