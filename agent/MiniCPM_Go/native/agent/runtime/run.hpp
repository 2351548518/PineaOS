#pragma once
#include "../../actions.hpp"
#include "../models/map_network.hpp"
#include "../sandbox/tools.hpp"
#include <stdexcept>
#include <thread>
namespace native_agent {
using Clock = chrono::steady_clock;
inline string str(const cJSON *j, const char *k) {
    auto x = cJSON_GetObjectItemCaseSensitive(j, k);
    return cJSON_IsString(x) ? string(x->valuestring) : "";
}
inline string dump(const cJSON *j) {
    auto p = unique_ptr<char, decltype(&cJSON_free)>(cJSON_PrintUnformatted(j), cJSON_free);
    if (!p)
        throw bad_alloc();
    return p.get();
}
inline Json parse(const string &raw) {
    check(raw.find('\0') == string::npos && raw.find("\\u0000") == string::npos, "无效的 JSON");
    auto doc = own(cJSON_ParseWithOpts(raw.c_str(), nullptr, 1));
    check(doc != nullptr, "无效的 JSON");
    return doc;
}
inline string trim(string s) {
    auto i = s.find_first_not_of(" \t\n\r");
    return i == string::npos ? "" : s.substr(i, s.find_last_not_of(" \t\n\r") - i + 1);
}
struct Tx {
    Store &db;
    bool committed = false;
    explicit Tx(Store &d) : db(d) {
        db.query("BEGIN IMMEDIATE");
    }
    void commit() {
        db.query("COMMIT");
        committed = true;
    }
    ~Tx() {
        if (!committed)
            try {
                db.query("ROLLBACK");
            } catch (...) {
            }
    }
};
struct Job {
    Store db{false};
    string id, sid, question, answer, context, model, input, mode;
    int cursor = 0, round = 0, fd = -1;
    bool turn = false;
    bool capped = false;
    string userEvent;
    explicit Job(string jid) : id(std::move(jid)) {
        check(!id.empty() && id.size() < 19 && id.find_first_not_of("0123456789") == string::npos,
              "无效任务编号");
        auto rows = db.query(
            "SELECT j.*,r.* FROM jobs j JOIN agent_resume r ON j.id=r.job AND j.sid=r.sid WHERE j.id=? AND kind='chat' AND state='running' AND j.verify IN (4,5)",
            {id});
        check(rows.size() == 1, "任务已停止");
        Row &r = rows[0];
        sid = r["sid"];
        question = r["question"];
        answer = r["answer"];
        context = r["context"];
        model = r["model"];
        input = r["text"];
        mode = r["verify"];
        cursor = stoi(r["cursor"]);
        round = stoi(r["rounds"]);
        check(!sid.empty() && sid.find_first_not_of("0123456789") == string::npos, "会话无效");
        if (mode == "5" || input.rfind("agent-goal ", 0) == 0) {
            if (!db.hasTurns())
                db.turns();
            auto t = db.query("SELECT user_event FROM agent_turns WHERE job=? AND sid=?", {id, sid});
            if (t.empty()) {
                // Old queued goals have no client identifier. A restored job
                // may already have emitted its user event under the old build.
                Tx tx(db);
                verify();
                if (!round && !cursor && context.empty())
                    turns63::accept(db, sid, id, "",
                                    mode == "4" ? input.substr(11)
                                                : input.substr(0, input.find("\n#skill:")));
                else
                    db.query("INSERT INTO agent_turns(job,sid) VALUES(?,?)", {id, sid});
                tx.commit();
                t = db.query("SELECT user_event FROM agent_turns WHERE job=? AND sid=?", {id, sid});
            }
            turn = true;
            userEvent = t.at(0).at("user_event");
            capped = !db.query("SELECT 1 FROM turn_post_budget WHERE job=?", {id}).empty();
        }
        int parent = open("files", O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
        if (parent < 0)
            throw runtime_error("workspace");
        if (mkdirat(parent, sid.c_str(), 0700) == 0 || errno == EEXIST)
            fd = openat(parent, sid.c_str(), O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
        close(parent);
        check(fd >= 0, "工作区未就绪");
    }
    Job(const Job &) = delete;
    ~Job() {
        if (fd >= 0)
            close(fd);
    }
    bool active() {
        return !db.query("SELECT 1 FROM jobs WHERE id=? AND sid=? AND state='running'", {id, sid})
                    .empty();
    }
    void verify() {
        check(active(), "任务已取消");
    }
    bool reservePost() {
        if (!capped)
            return true;
        db.query("UPDATE turn_post_budget SET used=used+1 WHERE job=? AND used<lim AND "
                 "EXISTS(SELECT 1 FROM jobs WHERE id=? AND sid=? AND state='running')",
                 {id, id, sid});
        return db.changed() == 1;
    }
    void journal(int seq, int ord, const string &tool, const string &state, int ms) {
        verify();
        if (state == "running")
            db.query(
                "INSERT INTO agent_steps(job,sid,seq,ord,tool,state,elapsed,ts) VALUES(?,?,?,?,?,?,?,?)",
                {id, sid, to_string(seq), to_string(ord), tool, state, "0", now()});
        else
            db.query(
                "UPDATE agent_steps SET state=?,elapsed=? WHERE job=? AND sid=? AND seq=? AND ord=? AND state='running'",
                {state, to_string(ms), id, sid, to_string(seq), to_string(ord)});
        check(db.changed() == 1, "步骤已有记录，未重放");
    }
    void progress(const string &label, const string &trace = "") {
        if (!turn)
            return;
        db.query(
            "UPDATE agent_turns SET progress=?,trace=coalesce(nullif(?,''),trace) WHERE job=? AND sid=? "
            "AND EXISTS(SELECT 1 FROM jobs WHERE id=? AND state='running')",
            {clip(label, 180), clip(trace, 24000), id, sid, id});
    }
    void evidence(const string &token, const string &outcome) {
        if (!turn)
            return;
        check(token.empty() ||
                  (token.size() == 16 && token.find_first_not_of("0123456789abcdef") == string::npos),
              "本次照片凭证无效");
        // Cancellation can race a shutter already in flight. Keep its receipt
        // without reviving the job or publishing a late assistant message.
        db.query("UPDATE agent_turns SET photo=coalesce(nullif(?,''),photo),outcome=? "
                 "WHERE job=? AND sid=? AND (photo='' OR photo=? OR ?='')",
                 {token, outcome, id, sid, token, token});
        check(db.changed() == 1, "照片凭证不一致");
    }
    void complete(const string &state, const string &text, int tokens = 0, const string &trace = "",
                  const string &artifact = "", string outcome = "") {
        Tx tx(db);
        db.query("UPDATE jobs SET state=?,output=? WHERE id=? AND sid=? AND state='running'",
                 {state, clip(text, 11996), id, sid});
        if (db.changed()) {
            db.query("DELETE FROM agent_resume WHERE job=? AND sid=?", {id, sid});
            if (turn && mode == "4" && state == "failed" && outcome.empty() && artifact.empty() &&
                !round && !cursor && map_network::undelivered && map_network::transfers == 1 &&
                db.query("SELECT 1 FROM agent_steps WHERE job=? LIMIT 1", {id}).empty())
                outcome = "retry";
            // Local files, code output and diagnostics must not become MAP history.
            if (!turn && mode == "4")
                db.log(sid, "tool",
                       "#" + id + " 本机任务" + (state == "done" ? "已完成" : "未完成") +
                           "，结果见任务页");
            else {
                if ((outcome == "retry" || outcome == "missed") && !artifact.empty())
                    outcome = "check";
                if (!artifact.empty() || !outcome.empty())
                    evidence(artifact, outcome);
                db.log(sid, state == "done" ? "assistant" : "error", clip(text, 6000));
                db.query(
                    "UPDATE agent_turns SET reply_event=?,progress='',trace=coalesce(nullif(?,''),trace)||? WHERE job=? AND sid=?",
                    {db.last(), clip(trace, 24000),
                     map_network::timings.empty() ? "" : "\n" + map_network::timings, id, sid});
                if (tokens)
                    db.log(sid, "usage", model + " · " + to_string(tokens) + " tokens");
            }
        }
        tx.commit();
    }
    void suspend(const string &q, const string &saved, int next, long delay = -1) {
        verify();
        check(round < 32 && saved.size() <= 524288, "任务分段或上下文超过限制");
        db.query(
            "UPDATE agent_resume SET question=?,answer='',context=?,cursor=?,rounds=rounds+1 WHERE job=? AND sid=?",
            {q, saved, to_string(next), id, sid});
        check(db.changed() == 1, "任务已取消");
        const string message =
            delay >= 0 ? "已完成第 " + to_string(next) + " 步，等待 " + to_string(delay) + " 秒"
                       : clip(q, 640) + "\n请在聊天框输入「继续任务 " + id + " 你的回答」";
        db.query("UPDATE jobs SET state=?,due=?,output=? WHERE id=? AND sid=? AND state='running'",
                 {delay >= 0 ? "queued" : "paused", to_string(time(nullptr) + max(0L, delay)), message,
                  id, sid});
        if (delay < 0 && !turn)
            db.log(sid, "tool", "#" + id + " " + message);
    }
};
inline int elapsed(Clock::time_point start) {
    return int(chrono::duration_cast<chrono::milliseconds>(Clock::now() - start).count());
}
inline string fieldText(const Json &v) {
    if (!v)
        throw runtime_error("缺少返回值");
    auto error = str(v.get(), "error");
    if (!error.empty())
        throw invalid_argument(error);
    auto text = str(v.get(), "text");
    return text.empty() ? pack(v) : text;
}
} // namespace native_agent
