// Offline. g++ -std=c++17 -Wall -Wextra tests/answer_delivery.cpp -lcjson -o delivery64
// Linux: run the resulting binary as a non-root user for the real sandbox test.
#ifdef NDEBUG
#undef NDEBUG
#endif
#include "../verification/delivery.hpp"
#include <cassert>
#include <iostream>
#include <memory>
#include <vector>
#include <cstdlib>

namespace rt = native_agent::runtime64;
namespace d = rt::delivery;
using d::Files;
using d::Names;
using std::string;

struct Objective {
    Names needs, outputs;
    bool executed = false;
    bool has(const char *kind) const {
        return needs.count(kind);
    }
};
struct State {
    Objective goalState;
    string goal;
    struct {
        int observedSide = -1;
    } display;
    bool runOK = false;
    struct {
        bool pending = false;
    } terminal;
};

static void selection() {
    {
        auto goal = "生成 daily.json，执行 cat daily.json 核对，只放在临时目录。不要碰其他文件。";
        auto scratch = d::select(goal, {}, -1, false);
        assert(scratch.active.empty() && scratch.scratch == Names{"daily.json"});
        assert(d::requiresRead(goal, "daily.json") &&
               !d::requiresRead("不要执行 cat daily.json", "daily.json"));
        for (const string s : {"先写 daily.json，然后单独读回 daily.json", "把 daily.json 重新读回",
                               "再单独读取 daily.json", "执行 cat daily.json"})
            assert(d::requiresRead(s, "daily.json"));
        for (const string s : {"不要读回 daily.json", "读回 notdaily.json", "回读 daily.json.bak",
                               "示例是读回 daily.json", "写入 daily.json，回读 raw.txt",
                               "禁止执行 cat daily.json", "执行 mycat daily.json"})
            assert(!d::requiresRead(s, "daily.json"));
        assert(d::readCommand("cat -- ./daily.json", "daily.json"));
        assert(!d::readCommand("echo cat daily.json", "daily.json") &&
               !d::readCommand("cat daily.json; true", "daily.json"));
        assert(!d::select("仅限沙盒，但写入工作区 a.txt", {}, -1, false).problem.empty());
        for (string wording :
             {"仅限于临时目录，创建 data.csv", "在沙盒里创建 data.csv", "只在 临时目录 保存 data.csv",
              "在临　时 文件夹里生成 data.csv", "放进 SANDBOX，写入 data.csv"}) {
            auto result = d::select(wording, {"data.csv"}, -1, false);
            assert(result.active.empty() && result.scratch.count("data.csv"));
        }
        State turn;
        turn.goal = goal;
        turn.goalState.outputs = {"daily.json"};
        auto expected = turn.goalState;
        assert(rt::deliveryMissing(turn, expected).empty() && expected.has("artifact") &&
               expected.outputs == Names{"daily.json"});
        Files out;
        auto tree = cJSON_CreateObject();
        assert(!d::contents(scratch, tree, out).empty());
        auto file = cJSON_AddStringToObject(tree, "daily.json", "{}");
        assert(d::contents(scratch, tree, out).empty() && out.empty());
        auto r = cJSON_Parse(R"({"stdout":"{}","exit_code":0,"timed_out":false,"truncated":false})");
        assert(d::readMatches(r, file));
        for (auto flag : {"ok", "dispatched"}) {
            cJSON_AddBoolToObject(r, flag, false);
            assert(!d::readMatches(r, file));
            cJSON_DeleteItemFromObjectCaseSensitive(r, flag);
        }
        cJSON_AddStringToObject(r, "state", "failed");
        assert(!d::readMatches(r, file));
        cJSON_DeleteItemFromObjectCaseSensitive(r, "state");
        cJSON_ReplaceItemInObjectCaseSensitive(r, "truncated", cJSON_CreateTrue());
        assert(!d::readMatches(r, file));
        cJSON_Delete(r);
        cJSON_Delete(tree);
    }
    const auto select = [](const string &goal) { return d::select(goal, {}, -1, false); };
    assert(select("创建 a.txt，创建 b.txt，再保存 c.json").active ==
           Names({"a.txt", "b.txt", "c.json"}));
    auto mixed = select("读取 old.txt，创建 new.txt，读取 readme.md，再保存为 report.txt");
    assert(mixed.problem.empty() && mixed.active == Names({"new.txt", "report.txt"}));
    assert(select("向 diary.txt 追加记录").active.empty());
    assert(select("创建 log.txt，创建 log.txt").active == Names({"log.txt"}));
    assert(select("将结果保存为 code.py，然后运行 code.py").active == Names({"code.py"}));
    assert(!select("新建 a.txt、b.txt").problem.empty()); // no grant for the second name
    assert(!select("创建 ok.txt，保存 ../oops.txt").problem.empty());
    assert(!select("创建 ok.txt，创建 other.pdf").problem.empty());
    assert(!select("创建 a.txt，保存 b.txt.bak").problem.empty());
    assert(!select("不要创建 nope.txt").problem.empty());
    assert(!d::select("创建 new.txt，读取 old.txt", {"old.txt"}, -1, false).problem.empty());
    assert(!d::select("保存 xlog.txt", {"log.txt"}, -1, false).problem.empty());
    assert(!d::select("保存 xlog.txt", {"xlog.txt", "extra.txt"}, -1, false).problem.empty());

    State t;
    t.goal = "先创建 common.md，如果选中的是绿色就保存 a.txt，否则保存 b.txt";
    t.goalState.needs = {"artifact", "window"};
    t.goalState.outputs = {"a.txt", "b.txt"};
    for (int side : {-1, 0, 1}) {
        t.display.observedSide = side;
        auto expected = t.goalState;
        auto why = rt::deliveryMissing(t, expected);
        if (side < 0)
            assert(!why.empty());
        else {
            assert(why.empty() && expected.outputs == Names({"common.md", side ? "b.txt" : "a.txt"}));
            assert(expected.has("window") && expected.has("artifact"));
        }
        assert(t.goalState.outputs == Names({"a.txt", "b.txt"})); // immutable checkpoint
    }
    t.goal = "先检查界面，如果选中的是红色就保存 a.txt，否则告诉我界面状态";
    t.goalState.outputs = {"a.txt"};
    auto inactive = t.goalState;
    assert(rt::deliveryMissing(t, inactive).empty() && !inactive.has("artifact") &&
           inactive.has("window"));
    assert(!select("如果程序输出大于零就保存 x.txt，否则保存 y.txt").problem.empty());
    assert(!select("如果程序运行成功就保存 x.txt，否则保存 y.txt").problem.empty());
    assert(!d::select("如果程序运行成功，且结果正确就保存 x.txt", {}, -1, true).problem.empty());
    assert(!d::select("如果程序运行成功，结果大于零，保存 x.txt", {}, -1, true).problem.empty());
    assert(d::select("如果程序运行成功，保存 x.txt", {}, -1, true).active == Names({"x.txt"}));
    assert(!select("如果选中的是绿色就保存 x.txt，若有空位就保存 z.txt").problem.empty());
    t.goal = "如果程序运行成功，就保存 report.txt";
    t.goalState.outputs = {"report.txt"};
    t.display.observedSide = -1;
    t.runOK = true;
    auto expected = t.goalState;
    assert(!rt::deliveryMissing(t, expected).empty());
    t.goalState.executed = true;
    assert(rt::deliveryMissing(t, expected).empty() && expected.outputs == Names({"report.txt"}));
    t.terminal.pending = true;
    assert(!rt::deliveryMissing(t, expected).empty());
}

struct MemoryStore {
    Files data;
    bool corrupt = false;
    size_t maxFiles = 120;
    void preflight(const string &name, const string &) {
        if (data.count(name))
            throw std::invalid_argument("exists");
    }
    void capacity(size_t count) {
        if (data.size() + count > maxFiles)
            throw std::invalid_argument("full");
    }
    void create(const string &name, const string &body) {
        if (!data.emplace(name, body).second)
            throw std::invalid_argument("exists");
    }
    string read(const string &name) {
        return corrupt ? "mismatch" : data.at(name);
    }
};
static void verify() {
    using Json = std::unique_ptr<cJSON, decltype(&cJSON_Delete)>;
    Json tree(cJSON_Parse(R"({"a.txt":"hello","b.txt":"世界","temp.py":"scratch"})"), cJSON_Delete);
    auto targets = d::select("创建 a.txt，创建 b.txt", {}, -1, false);
    Files files;
    auto missing = d::select("创建 a.txt，再创建 x.txt", {}, -1, false);
    assert(!d::contents(missing, tree.get(), files).empty());
    files.clear();
    assert(d::contents(targets, tree.get(), files).empty());
    assert(files.size() == 2 && !files.count("temp.py"));
    Names created;
    std::vector<string> notes;
    auto note = [&](const string &s) { notes.push_back(s); };
    auto check = [] {};
    MemoryStore store;
    store.data["b.txt"] = "old";
    assert(!d::publish(store, files, created, check, note).empty());
    assert(created.empty() && store.data.size() == 1 && store.data.at("b.txt") == "old");
    store.data.clear();
    store.maxFiles = 1;
    assert(!d::publish(store, files, created, check, note).empty() && store.data.empty());
    store.maxFiles = 120;
    assert(d::publish(store, files, created, check, note).empty());
    assert(created == targets.active && store.data == files && notes.size() == 2);
    store.data["b.txt"] = "changed";
    assert(!d::publish(store, files, created, check, note).empty() &&
           store.data.at("b.txt") == "changed");

    MemoryStore broken;
    broken.corrupt = true;
    created.clear();
    notes.clear();
    assert(!d::publish(broken, files, created, check, note).empty() && notes.empty());
    MemoryStore cancelled;
    int calls = 0;
    created.clear();
    assert(!d::publish(
                cancelled, files, created,
                [&] {
                    if (++calls == 3)
                        throw std::runtime_error("cancelled");
                },
                note)
                .empty());
    assert(cancelled.data.size() == 1 && created.size() == 1 && notes.empty());
}

#ifdef __linux__
static void testSandbox() {
    if (geteuid() == 0) {
        std::cout << "SKIP sandbox: run as non-root\n";
        return;
    }
    char dir[] = "/tmp/delivery64-XXXXXX";
    assert(::mkdtemp(dir));
    int fd = ::open(dir, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW);
    assert(fd >= 0);
    {
        d::Workspace store(fd);
        Names created;
        Files files{{"a.txt", "alpha"}, {"b.txt", "beta"}};
        auto submit = [&] { return d::publish(store, files, created, [] {}, [](const string &) {}); };
        assert(::symlinkat("nonexistent", fd, "b.txt") == 0);
        assert(!submit().empty() && created.empty());
        struct stat st{};
        assert(::fstatat(fd, "a.txt", &st, AT_SYMLINK_NOFOLLOW) < 0 && errno == ENOENT);
        assert(::unlinkat(fd, "b.txt", 0) == 0);
        assert(submit().empty() && store.read("a.txt") == "alpha" && store.read("b.txt") == "beta");
        created.clear();
        files["a.txt"] = "replacement";
        assert(!submit().empty() && store.read("a.txt") == "alpha");
        assert(::unlinkat(fd, "a.txt", 0) == 0 && ::unlinkat(fd, "b.txt", 0) == 0);
    }
    assert(::close(fd) == 0 && ::rmdir(dir) == 0);
    std::cout << "PASS Linux sandbox\n";
}
#endif
int main() {
    selection();
    verify();
#ifdef __linux__
    testSandbox();
#endif
    std::cout
        << "PASS delivery: selection, branches, authority, capacity, no overwrite, readback and cancellation\n";
}
