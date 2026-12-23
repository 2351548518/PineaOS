// Unprivileged, synthetic, offline. No model, device, shell execution or server.
#include "../native/agent/runtime/checkpoint.hpp"
#include <csignal>
#include <sys/wait.h>
using namespace native_agent;
namespace cp = native_agent::checkpoint51;
namespace {
struct Turn {
    Job &job;
    string trace, wait;
    struct Recall {
        void check() {}
        void save(cJSON *) {}
    } recall;
    struct Display {
        bool live = false, awaitingReceipt = false;
        bool opened() const {
            return live;
        }
        void save(cJSON *) {}
    } display;
    struct Evidence {
        void save(Json &) {}
    } evidence, repair;
    struct Terminal {
        bool pending = false;
        Json files = obj();
    } terminal;
    bool runOK = true;
    set<string> used, created;
    explicit Turn(Job &j) : job(j) {}
};
void expect(bool ok, const string &why) {
    if (!ok)
        throw runtime_error(why);
}
template <class Fn> void denied(Fn fn) {
    try {
        fn();
    } catch (const invalid_argument &) {
        return;
    }
    throw runtime_error("unexpected authorization");
}
void start(const string &id) {
    Store db;
    expect(db.query("PRAGMA synchronous").at(0).at("synchronous") == "2", "owner durability");
    db.query("INSERT INTO jobs(id,sid,kind,text,model,state,due,period,ts,verify)"
             " VALUES(?,1,'chat','agent-goal test','Local','running',0,0,1,4)",
             {id});
    db.query("INSERT INTO agent_resume(job,sid) VALUES(?,1)", {id});
}
string state(Store &db, const string &id) {
    return db.query("SELECT state FROM jobs WHERE id=?", {id}).at(0).at("state");
}
void claim(Store &db, const string &id) {
    db.query("UPDATE jobs SET state='running' WHERE id=? AND state='queued'", {id});
    expect(db.changed() == 1, "continuation not queued");
}
template <class Fn> void killWorker(Fn fn) {
    // Parent has no SQLite connections open at fork.
    auto pid = fork();
    expect(pid >= 0, "fork");
    if (!pid) {
        try {
            fn();
        } catch (const exception &err) {
            cerr << err.what() << endl;
            _exit(91);
        }
        _exit(92);
    }
    int status = 0;
    expect(waitpid(pid, &status, 0) == pid && WIFSIGNALED(status) && WTERMSIG(status) == SIGKILL,
           "unexpected child exit");
}
[[noreturn]] void crash() {
    raise(SIGKILL);
    _exit(93);
}
Json messages() {
    return parse(R"([{"role":"user","content":"test"}])");
}
goagent::loop_detail::Item append(Json &history, int seq, const string &name, const string &args,
                                  const string &result, const string &id = "same") {
    auto msg = parse(R"({"role":"assistant","tool_calls":[{"type":"function","function":{}}]})");
    auto *node = cJSON_GetObjectItemCaseSensitive(msg.get(), "tool_calls")->child;
    auto *fn = cJSON_GetObjectItemCaseSensitive(node, "function");
    cJSON_AddStringToObject(node, "id", id.c_str());
    cJSON_AddStringToObject(fn, "name", name.c_str());
    cJSON_AddStringToObject(fn, "arguments", args.c_str());
    auto item = goagent::loop_detail::decode(node, seq, 1);
    auto reply = obj();
    add(reply, "role", "tool");
    add(reply, "tool_call_id", id);
    add(reply, "content", result);
    cJSON_AddItemToArray(history.get(), msg.release());
    cJSON_AddItemToArray(history.get(), reply.release());
    return item;
}
auto writeStep(Json &history, int seq, const string &args = R"({"name":"probe","content":"one"})") {
    return append(history, seq, "write_file", args, R"({"state":"done"})");
}
void mark() {
    int fd = open("committed", O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0600);
    expect(fd >= 0 && write(fd, "x", 1) == 1 && !fsync(fd) && !::close(fd), "write marker");
}
void run() {
    start("1");
    killWorker([] {
        Job j("1");
        Turn t(j);
        expect(j.db.query("PRAGMA synchronous").at(0).at("synchronous") == "2", "worker durability");
        auto history = messages();
        auto first = writeStep(history, 1);
        cp::begin(j, first.call);
        mark();
        add(t.terminal.files, "probe", "one");
        cp::settle(t, first.call, "done", history.get(), 2, false);
        crash();
    });
    {
        Store db;
        expect(state(db, "1") == "queued", "committed result not recovered");
        claim(db, "1");
        Job j("1");
        auto frame = parse(j.context);
        expect(!cp::validate(j, frame) && j.cursor == 1 && j.round == 1, "bad continuation");
        auto history = own(cJSON_DetachItemFromObjectCaseSensitive(frame.get(), "messages"));
        expect(cp::recovery::text(cp::recovery::field(frame.get(), "workspace"), "probe") == "one",
               "lost file");
        auto scratch = messages();
        auto same = writeStep(scratch, 2, R"({"content":"one","name":"probe"})");
        denied([&] { cp::begin(j, same.call); });
        auto next = writeStep(history, 2, R"({"name":"probe","content":"two"})");
        cp::begin(j, next.call);
        Turn t(j);
        add(t.terminal.files, "probe", "two");
        cp::settle(t, next.call, "done", history.get(), 2, true);
        expect(state(db, "1") == "queued" && db.query("SELECT 1 FROM agent_steps").size() == 2,
               "duplicate executed or changed arguments rejected");
    }
    {
        Store db;
        claim(db, "1");
        Job j("1");
        auto frame = parse(j.context);
        expect(!cp::validate(j, frame) && j.cursor == 2 && j.round == 2, "double charge");
        cp::close(j);
        j.complete("done", "ok");
    }
    start("2");
    killWorker([] {
        Job j("2");
        auto history = messages();
        auto first = writeStep(history, 1);
        cp::begin(j, first.call);
        mark();
        Tx tx(j.db);
        j.journal(1, 1, "write_file", "done", 1);
        j.db.query("UPDATE agent_resume SET cursor=1 WHERE job=2");
        crash(); // transaction in progress, external write already completed
    });
    {
        Store db;
        expect(state(db, "2") == "failed" &&
                   db.query("SELECT 1 FROM agent_steps WHERE job=2 "
                            "AND state='running'")
                           .size() == 1 &&
                   db.query("SELECT 1 FROM agent_resume WHERE job=2").empty(),
               "uncommitted action was retried");
    }
    start("3");
    killWorker([] {
        Job j("3");
        Turn t(j);
        t.wait = "number?";
        auto history = messages();
        auto ask = append(history, 1, "go_ask", R"({"question":"number?"})",
                          R"({"state":"review","question":"number?"})");
        cp::begin(j, ask.call);
        cp::settle(t, ask.call, "review", history.get(), 0, false);
        crash();
    });
    {
        Store db;
        expect(state(db, "3") == "paused", "lost question");
        auto reply = parse(R"({"op":"reply","id":3,"text":"42"})");
        denied([&] { agent_queue::route(db, "2", reply, false); });
        agent_queue::route(db, "1", reply, false);
        denied([&] { agent_queue::route(db, "1", reply, false); });
        claim(db, "3");
    }
    killWorker([] {
        Job j("3");
        expect(cp::validate(j, parse(j.context)), "answer ignored");
        crash();
    });
    {
        Store db;
        claim(db, "3");
        Job j("3");
        expect(cp::validate(j, parse(j.context)) && j.answer == "42", "answer lost");
        expect(cp::defer(j, 10), "429 rejected answered checkpoint");
    }
    {
        Store db;
        claim(db, "3");
        Job j("3");
        auto frame = parse(j.context);
        expect(cp::validate(j, frame) && j.answer == "42" && j.round == 3, "lost answer after 429");
        auto history = own(cJSON_DetachItemFromObjectCaseSensitive(frame.get(), "messages"));
        cJSON_ReplaceItemInObjectCaseSensitive(history->child->prev, "content",
                                               cJSON_CreateString(R"({"state":"done","answer":"42"})"));
        auto cmd = append(history, 2, "bash", R"({"command":"echo 42"})",
                          R"({"exit_code":0,"timed_out":false,"stdout":"42"})", "new-id");
        cp::begin(j, cmd.call);
        Turn t(j);
        cp::settle(t, cmd.call, "done", history.get(), 0, true);
    }
    {
        Store db;
        claim(db, "3");
        Job j("3");
        expect(!cp::validate(j, parse(j.context)) && j.answer.empty() && j.question.empty(),
               "stale answer");
        cp::close(j);
        j.complete("done", "ok");
    }
    start("4");
    killWorker([] {
        Job j("4");
        Turn t(j);
        t.display.live = true;
        auto history = messages();
        auto app = append(history, 1, "open_app", R"({"app":"settings"})", R"({"state":"done"})");
        cp::begin(j, app.call);
        cp::settle(t, app.call, "done", history.get(), 1, true);
        expect(j.active(), "yielded live display");
        crash();
    });
    start("5");
    killWorker([] {
        Job j("5");
        Turn t(j);
        auto history = messages();
        auto first = writeStep(history, 1);
        cp::begin(j, first.call);
        cp::settle(t, first.call, "done", history.get(), 1, false);
        cp::close(j);
        crash(); // export barrier committed, terminal state not yet committed
    });
    {
        Store db;
        expect(state(db, "1") == "done" && state(db, "2") == "failed" && state(db, "3") == "done" &&
                   state(db, "4") == "failed" && state(db, "5") == "failed",
               "unsafe final state");
        expect(firstLine("committed") == "xx", "unexpected repeated marker write");
        expect(db.query("PRAGMA quick_check").at(0).at("quick_check") == "ok", "SQLite integrity");
    }
}
} // namespace
int main() {
    char root[] = "/tmp/qa52-agent.XXXXXX";
    if (!geteuid() || !mkdtemp(root) || chdir(root))
        return 2;
    int code = 0;
    try {
        run();
    } catch (const exception &err) {
        cerr << err.what() << endl;
        code = 1;
    }
    if (chdir("/"))
        return 3;
    fs::remove_all(root);
    if (!code)
        puts(
            "PASS 6 SIGKILL boundaries, FULL, replay guard, changed arguments, answered 429, live view and export barrier");
    return code;
}
