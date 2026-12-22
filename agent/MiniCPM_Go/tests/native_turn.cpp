// Offline integration test. The user database, camera and network are never opened.
#include "../native/agent/runtime/run.hpp"
#include <cassert>
#include <cstdio>
using namespace native_agent;
int main() {
    char tmpl[] = "/tmp/mcg-turn63-XXXXXX";
    auto path = mkdtemp(tmpl);
    assert(path && chdir(path) == 0);
    {
        Store db;
        auto send = [&](const string &key, const string &content = "你好", string retry = "") {
            auto j = obj();
            add(j, "op", retry.empty() ? "local" : "retry");
            add(j, "request_id", key);
            add(j, "_sid", "1");
            if (retry.empty())
                add(j, "text", "agent-goal " + content);
            else
                add(j, "id", retry);
            return get(action(db, "agent", j, true, true), "id");
        };
        auto getJob = [&](const string &id) {
            auto j = obj();
            add(j, "op", "get");
            add(j, "id", id);
            return action(db, "tasks", j, true, true);
        };
        auto count = [&](string kind) {
            return stoi(db.query("SELECT count(*) n FROM events WHERE kind=?", {kind})[0]["n"]);
        };
        auto start = [&](const string &id) {
            db.query("UPDATE jobs SET state='running' WHERE id=? AND state='queued'", {id});
            assert(db.changed() == 1);
        };
        auto rejects = [](auto action) {
            try {
                action();
            } catch (const invalid_argument &) {
                return;
            }
            assert(false);
        };
        const string key(32, 'a');
        string id = send(key);
        assert(count("user") == 1 && send(key) == id && count("user") == 1);
        rejects([&] { send(key, "另一个目标"); });
        start(id);
        Job first(id);
        first.progress("正在连接", "private-debug");
        auto page = parse(R"({"turns":"yes","summary":"yes"})");
        auto data = pack(action(db, "timeline", page, true, true));
        assert(data.find("private-debug") == string::npos && data.find("正在连接") != string::npos);
        map_network::transfers = 1;
        map_network::undelivered = true;
        first.complete("failed", "MAP 建立连接超时");
        assert(get(getJob(id), "action") == "retry");
        string next = send(string(32, 'b'), "", id);
        assert(send(string(32, 'b'), "", id) == next);
        rejects([&] { send(string(32, 'c'), "", id); });
        assert(get(getJob(id), "action").empty());
        start(next);
        Job second(next);
        map_network::undelivered = false;
        second.complete("done", "你好", 0, "private-debug");
        second.complete("failed", "迟到的错误");
        assert(count("assistant") == 1 && count("error") == 1);
        assert(get(getJob(next), "state") == "done" && get(getJob(next), "trace") == "private-debug");
        data = pack(action(db, "timeline", page, true, true));
        assert(data.find("private-debug") == string::npos &&
               data.find("\"job_id\":\"" + next + "\"") != string::npos);
        id = send(string(32, 'd'), "带副作用");
        start(id);
        Job doneStep(id);
        doneStep.journal(1, 1, "write_file", "running", 0);
        doneStep.journal(1, 1, "write_file", "done", 3);
        map_network::undelivered = true;
        doneStep.complete("failed", "第二轮 TCP 超时");
        assert(get(getJob(id), "action").empty() &&
               get(getJob(id), "steps").find("写入") != string::npos);
        rejects([&] { send(string(32, 'e'), "", id); });
        id = send(string(32, 'f'), "拍照");
        start(id);
        Job shutter(id);
        shutter.evidence("abcdef0123456789", "check");
        db.query("UPDATE jobs SET state='cancelled' WHERE id=?", {id});
        shutter.complete("done", "已拍照");
        assert(count("assistant") == 1 && get(getJob(id), "state") == "cancelled");
        assert(get(getJob(id), "action") == "check");
        id = send(string(32, '1'), "拍照");
        start(id);
        Job photo(id);
        photo.complete("done", "已核实", 0, "only-local", "abcdef0123456788", "photo");
        assert(get(getJob(id), "action") == "photo");
        id = send(string(32, '2'), "需要补充");
        start(id);
        Job pending(id);
        pending.suspend("要写到哪里？", "{}", 1);
        assert(get(getJob(id), "action") == "reply");
        auto answer = obj();
        add(answer, "op", "reply");
        add(answer, "text", "新文件");
        add(answer, "id", id);
        add(answer, "request_id", string(32, '3'));
        action(db, "agent", answer, true, true);
        auto n = count("user");
        action(db, "agent", answer, true, true);
        assert(count("user") == n);
        id = send(string(32, '4'));
        start(id);
        Job uncertain(id);
        map_network::undelivered = false;
        uncertain.complete("failed", "等待回复超时");
        assert(get(getJob(id), "action").empty());
        auto budget = parse(R"({"op":"local","text":"agent-goal 你好","max_chat_posts":"1"})");
        auto bid = get(action(db, "agent", budget, true, true), "id");
        start(bid);
        Job bounded(bid);
        assert(bounded.reservePost());
        Job resumed(bid);
        assert(!resumed.reservePost());
        bounded.complete("done", "ok");
        auto media = parse(
            R"({"op":"add","text":"【文本附件】摘要\nprivate-example","kind":"chat","model":"MiniCPM5-2B","request_id":"55555555555555555555555555555555"})");
        auto mid = get(action(db, "tasks", media, true, true), "id");
        assert(get(action(db, "tasks", media, true, true), "id") == mid);
        assert(db.query("SELECT 1 FROM events WHERE instr(text,'private-example')>0").empty());
        db.query("UPDATE sessions SET active=0");
        db.query("INSERT INTO sessions VALUES(2,'test',1,0)");
        rejects([&] { send(key); });
        assert(db.query("PRAGMA quick_check")[0].begin()->second == "ok");
    }
    assert(chdir("/") == 0);
    fs::remove_all(path);
    puts(
        "PASS 63 durable turns, retry, late completion, cancellation, question, media and session isolation");
}
