#pragma once
#include <cjson/cJSON.h>
#include <memory>
#include <string>

// Shared by the queue owner and worker. No SQLite JSON1 dependency. The
// caller has joined the old worker or acquired the workspace lock on boot.
namespace native_agent {
namespace checkpoint51 {
namespace recovery {
using std::string;
using Doc = std::unique_ptr<cJSON, decltype(&cJSON_Delete)>;
inline const cJSON *field(const cJSON *node, const char *key) {
    return node ? cJSON_GetObjectItemCaseSensitive(node, key) : nullptr;
}
inline string text(const cJSON *node, const char *key) {
    const auto *value = field(node, key);
    return cJSON_IsString(value) && value->valuestring ? value->valuestring : "";
}
inline Doc json(const string &raw) {
    if (raw.empty() || raw.size() > 524288 || raw.find('\0') != string::npos)
        return Doc(nullptr, cJSON_Delete);
    return Doc(cJSON_ParseWithOpts(raw.c_str(), nullptr, 1), cJSON_Delete);
}
enum class Status { invalid, finished, waiting, answered };

// Validate both halves of every completed primary dispatch. Auxiliary UI
// receipts have ord > 1. A cursor must describe the *whole* committed prefix;
// holes and later unacknowledged dispatches cannot be repaired by replay.
template <class Database>
inline Status inspect(Database &db, const cJSON *frame, const string &id, const string &sid,
                      const string &input, const string &cursor, const string &question,
                      const string &answer) {
    constexpr auto bad = Status::invalid;
    const auto cp = text(frame, "cp");
    const bool asking = cp == "ask";
    if ((!asking && cp != "v51") || text(frame, "job") != id || text(frame, "sid") != sid ||
        text(frame, "step") != cursor || !cJSON_IsObject(field(frame, "workspace")) ||
        (field(frame, "request") && text(frame, "request") != input) ||
        (asking ? question.empty() : (!question.empty() || !answer.empty())))
        return bad;
    const auto *messages = field(frame, "messages");
    if (!cJSON_IsArray(messages))
        return bad;
    auto *p = messages->child;
    for (auto *row = p; row; row = row->next)
        if (text(row, "role") == "user")
            p = row;
    if (!p || text(p, "role") != "user" || text(p, "content").empty())
        return bad;
    const auto steps = db.query(
        "SELECT seq,tool,state FROM agent_steps WHERE job=? AND sid=? AND ord=1 ORDER BY seq LIMIT 129",
        {id, sid});
    if (steps.empty() || steps.size() > 128 || std::to_string(steps.size()) != cursor ||
        !db.query("SELECT 1 FROM agent_steps WHERE job=? AND "
                  "(sid<>? OR seq>? OR seq<1 OR ord<1 OR state IN ('running','unknown','skipped') "
                  " OR (ord>1 AND state<>'done')) LIMIT 1",
                  {id, sid, cursor})
             .empty())
        return bad;
    for (size_t i = 0; i < steps.size(); ++i) {
        const auto &row = steps[i];
        const auto *assistant = p->next;
        const auto *calls = field(assistant, "tool_calls");
        if (text(assistant, "role") != "assistant" || !cJSON_IsArray(calls) ||
            cJSON_GetArraySize(calls) != 1)
            return bad;
        const auto *call = calls->child;
        const auto *fn = field(call, "function");
        const auto callId = text(call, "id");
        const auto &tool = row.at("tool");
        const auto &state = row.at("state");
        p = assistant->next;
        if (callId.empty() || tool.empty() || tool != text(fn, "name") || text(p, "role") != "tool" ||
            text(p, "tool_call_id") != callId || row.at("seq") != std::to_string(i + 1))
            return bad;
        auto result = json(text(p, "content"));
        if (!cJSON_IsObject(result.get()))
            return bad;
        const auto outcome = text(result.get(), "state");
        const bool tail = i + 1 == steps.size();
        if (tail && (p->next || text(frame, "call") != callId))
            return bad;
        if (state == "review") {
            if (tool != "go_ask")
                return bad;
            if (tail) {
                if (!asking || outcome != "review" || text(result.get(), "question") != question)
                    return bad;
                return answer.empty() ? Status::waiting : Status::answered;
            }
            if (outcome != "done" || text(result.get(), "answer").empty())
                return bad;
        } else if (state == "done" || state == "reused") {
            if (field(result.get(), "error") || cJSON_IsFalse(field(result.get(), "ok")) ||
                (!outcome.empty() && outcome != "done"))
                return bad;
            if (tool == "bash") {
                auto *rc = field(result.get(), "exit_code");
                if (!cJSON_IsNumber(rc) || rc->valuedouble != 0 ||
                    cJSON_IsTrue(field(result.get(), "timed_out")) ||
                    cJSON_IsTrue(field(result.get(), "truncated")))
                    return bad;
            }
        } else if (tail || (state != "failed" && state != "nonzero"))
            return bad;
    }
    return asking ? bad : Status::finished;
}
} // namespace recovery

// A newly queued goal with no receipt is valid only before its first dispatch.
// Running goals with no receipt stay stopped: an in-flight request can already
// have incurred a charge. Never automatically reopen a live window.
template <class Database>
inline bool recover(Database &db, const std::string &id, bool auditQueued = false) {
    using recovery::Status;
    db.query("BEGIN IMMEDIATE");
    try {
        const std::string prior = auditQueued ? "queued" : "running";
        auto rows = db.query(
            "SELECT j.sid,j.text,r.cursor,r.rounds,r.question,r.answer,r.context FROM jobs AS j "
            "LEFT JOIN agent_resume AS r ON r.job=j.id AND r.sid=j.sid "
            "WHERE j.id=? AND j.state=? AND j.kind='chat' AND j.verify=4 "
            "AND substr(j.text,1,11)='agent-goal '",
            {id, prior});
        if (rows.empty()) {
            db.query("ROLLBACK");
            return false;
        }
        const auto &row = rows.front();
        const auto &sid = row.at("sid");
        auto frame = recovery::json(row.at("context"));
        auto status = recovery::inspect(db, frame.get(), id, sid, row.at("text"), row.at("cursor"),
                                        row.at("question"), row.at("answer"));
        if (status == Status::waiting) {
            db.query("UPDATE jobs SET state='paused',output=? WHERE id=? AND sid=? AND state=?",
                     {row.at("question") + "\n请在任务详情回答，或输入「继续任务 " + id + " 你的回答」",
                      id, sid, prior});
        } else if (status == Status::finished || status == Status::answered) {
            if (auditQueued) {
                db.query("ROLLBACK");
                return true;
            }
            db.query("UPDATE agent_resume SET rounds=rounds+1 WHERE job=? AND sid=? "
                     "AND rounds BETWEEN 0 AND 31",
                     {id, sid});
            if (db.changed() != 1) {
                db.query("ROLLBACK");
                return false;
            }
            db.query("UPDATE jobs SET state='queued',due=CAST(strftime('%s','now') AS INTEGER)+1,"
                     "output=? WHERE id=? AND sid=? AND state='running'",
                     {status == Status::answered ? "已保留你的回答，继续原任务"
                                                 : "任务中断，已从上次工具回执继续排队",
                      id, sid});
        } else {
            db.query("ROLLBACK");
            return false;
        }
        if (db.changed() != 1) {
            db.query("ROLLBACK");
            return false;
        }
        db.query("COMMIT");
        return true;
    } catch (...) {
        db.query("ROLLBACK");
        throw;
    }
}
} // namespace checkpoint51
} // namespace native_agent
