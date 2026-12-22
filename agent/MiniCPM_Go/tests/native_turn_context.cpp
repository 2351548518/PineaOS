// Linux standalone. Reuse only the temporary fixture, no real UI or network.
// g++ -std=c++17 -O2 -I native/agent tests/native_turn_context.cpp -lcjson -o build/context51
#define main previous_context48_main
#include "native_tool_context.cpp"
#undef main
#include "../native/agent/context/turn_context.hpp"

namespace {
using goctx51::Context;
template <typename Action> bool refused(Action action) {
    try {
        action();
    } catch (const std::invalid_argument &) {
        return true;
    }
    return false;
}
Json request51() {
    return parse(
        R"({"messages":[{"role":"system","content":"control"},{"role":"user","content":"比较内存和存储"}]})");
}
string outgoing(const Context &recall) {
    auto req = request51();
    recall.inject(req.get());
    auto *messages = field(req, "messages");
    require(cJSON_GetArraySize(messages) == 2 &&
                text(cJSON_GetObjectItemCaseSensitive(cJSON_GetArrayItem(messages, 0), "content")) ==
                    "control",
            "original system message");
    return text(cJSON_GetObjectItemCaseSensitive(cJSON_GetArrayItem(messages, 1), "content"));
}
void verify51() {
    const string goal = "比较内存和存储";
    Context recall;
    recall.start("21", goal);
    require(recall.memory() && recall.skills(), "shared domains");
    require(recall.relevantSkills(), "matching skill offered");
    Context casual;
    casual.start("21", "你好");
    require(casual.skills() && !casual.relevantSkills() &&
                outgoing(casual).find("go_skill") == string::npos &&
                outgoing(casual).find("custom-memo") == string::npos,
            "greetings do not request skill loading");
    casual.start("21", "列出全部技能");
    require(casual.relevantSkills() && outgoing(casual).find("custom-memo") != string::npos,
            "explicit skill discovery");
    auto user = outgoing(recall);
    require(user.find("输出请用表格回答") != string::npos && user.find("内存用 MiB") != string::npos &&
                user.find("unrelated") == string::npos && user.find("雪山") == string::npos,
            "relevant plus style");
    require(user.find("custom-memo") != string::npos && user.find("分析内存") != string::npos &&
                user.find("PRIVATE_BODY") == string::npos && user.find("body screen") == string::npos,
            "catalog only");
    require(user.size() >= goal.size() && user.substr(user.size() - goal.size()) == goal,
            "preserve input");
    require(user == outgoing(recall), "fresh copies do not duplicate material");
    auto page = invoke("21", "go_skill", R"({"op":"load","name":"custom-memo"})");
    require(text(field(page, "text")) == "PRIVATE_BODY", "body only on authorized load");
    auto frame = parse("{}");
    recall.save(frame.get());
    auto saved = goctx::detail::dump(frame);
    require(saved.find("表格") == string::npos && saved.find("custom-memo") == string::npos,
            "no catalog or memory in revision");
    Context resumed;
    resumed.start("21", goal);
    resumed.restore(frame.get());
    require(outgoing(resumed) == user, "immutable resume");
    auto old = parse(
        R"({"messages":[{"role":"assistant","tool_calls":[{"function":{"name":"go_memory"}}]}]})");
    require(refused([&] { resumed.restore(old.get()); }), "unversioned old receipt");
    auto oldSafe = request51();
    resumed.restore(oldSafe.get());
    Context empty;
    empty.start("2", goal);
    require(!empty.skills() && !empty.memory() && outgoing(empty) == goal, "disabled snapshots");
    require(refused([&] { empty.restore(frame.get()); }), "reject different sid");
    require(refused([&] { empty.start("../21", goal); }), "reject untrusted sid");
    Context other;
    other.start("1", goal);
    auto otherUser = outgoing(other);
    require(otherUser.find("custom-memo") == string::npos &&
                otherUser.find("内存用 MiB") == string::npos,
            "cross-session isolation");
    Context malformed;
    malformed.start("3", goal);
    require(!malformed.memory() && malformed.skills(), "bad ACL isolated");
    sys(::rename("disable-memory.json", "memory-shared-21.json") == 0, "memory revoke");
    require(refused([&] { outgoing(recall); }) && refused([&] { resumed.check(); }),
            "changed while active");
    Context next;
    next.start("21", goal);
    require(!next.memory() && next.skills() && outgoing(next).find("内存用 MiB") == string::npos,
            "withdrawn memory absent");
    require(refused([&] { next.restore(frame.get()); }), "withdrawn memory cannot resume");
    auto frame2 = parse("{}");
    next.save(frame2.get());
    sys(::rename("disable-skills.json", "skills-shared-21.json") == 0, "skill revoke");
    require(refused([&] { outgoing(next); }), "withdrawn skill blocks retry");
    next.start("21", goal);
    require(!next.memory() && !next.skills() && outgoing(next) == goal, "fully revoked");
    require(refused([&] { next.restore(frame2.get()); }), "stale skill resume");
    auto denied = invoke("21", "go_skill", R"({"op":"load","name":"custom-memo"})");
    require(field(denied, "error") != nullptr, "revoked body not readable");
    std::map<int, string> many;
    for (int i = 1; i < 30; ++i)
        many.emplace(i, "回答格式" + std::to_string(i));
    auto limited = goctx51::detail::recall({}, many);
    require(cJSON_GetArraySize(limited.get()) == 2, "bounded general preferences");
    auto first = cJSON_GetArrayItem(limited.get(), 0);
    require(text(cJSON_GetObjectItemCaseSensitive(first, "text")) == "回答格式29", "newest first");
    auto q = goctx51::detail::terms("Test PLAN，图🐈");
    require(q.count("test") && q.count("plan") && q.count("图🐈"), "word and Unicode terms");
}
} // namespace
int main() {
    try {
        require(!::geteuid(), "run as root only for synthetic chroot creation");
        Fixture fixture;
        fixture.prepare();
        fixture.file(
            "/work/memory-shared-21.json",
            R"({"enabled":true,"items":{"1":"输出请用表格回答","2":"内存用 MiB","3":"unrelated","4":"雪山"}})");
        fixture.file("/work/skills-shared-21.json",
                     R"({"enabled":true,"items":{"custom-memo":["分析内存","PRIVATE_BODY"]}})");
        fixture.file("/work/disable-memory.json", R"({"enabled":false,"items":{}})");
        fixture.file("/work/disable-skills.json", R"({"enabled":false,"items":{}})");
        pid_t pid = ::fork();
        sys(pid >= 0, "fork");
        if (!pid) {
            try {
                sys(!::chroot(fixture.root.c_str()) && !::chdir("/work"), "chroot");
                sys(!::setgroups(0, nullptr) && !::setgid(group_id) && !::setuid(worker), "drop");
                verify51();
                ::_exit(0);
            } catch (const std::exception &e) {
                std::fprintf(stderr, "context51 worker: %s\n", e.what());
                ::_exit(2);
            }
        }
        if (wait_status(pid) != 0)
            return 1;
        std::puts(
            "PASS context51: scoped automatic recall, lazy catalog, ACL, Unicode, pause, revoke, isolation");
        return 0;
    } catch (const std::exception &e) {
        std::fprintf(stderr, "context51: %s\n", e.what());
        return 1;
    }
}
