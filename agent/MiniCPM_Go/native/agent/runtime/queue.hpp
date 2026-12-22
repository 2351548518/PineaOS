#pragma once
#include "../models/registry.hpp"
#include "turns.hpp"
// Called from the authenticated UI route only. No model-defined role, path,
// job ID, follow-up command, or tool argument can reach this endpoint.
namespace agent_queue {
inline Json report(Store &db, const string &sid, const string &job) {
    auto rows = db.query(
        "SELECT job,seq,ord,tool,state,elapsed,ts FROM agent_steps WHERE sid=? AND (?='0' OR job=?) ORDER BY job DESC,seq DESC,ord DESC LIMIT 40",
        {sid, job, job});
    auto out = obj();
    add(out, "steps", arrayJson(rows));
    string text;
    for (const auto &r : rows)
        text += "#" + r.at("job") + " · " + r.at("seq") + "." + r.at("ord") + " " + r.at("tool") + " " +
                r.at("state") + " " + r.at("elapsed") + " ms\n";
    add(out, "text", text.empty() ? "暂无本会话执行记录" : text);
    return out;
}
inline Json route(Store &db, const string &sid, const Json &j, bool hasKey) {
    auto op = need(j, "op", 24);
    string id = to_string(number(j, "id", 0, 999999999));
    if (op == "log")
        return report(db, sid, id);
    if (op == "photo-check")
        return turns63::verifyPhoto(db, sid, id);
    auto key = turns63::request(j);
    if (op == "lookup") {
        auto prior = turns63::find(db, sid, key);
        if (prior.empty())
            prior = db.query(
                "SELECT j.id,j.state FROM turn_answers a JOIN jobs j ON j.id=a.job AND j.sid=a.sid "
                "WHERE a.sid=? AND a.request_id=?",
                {sid, key});
        check(!prior.empty(), "没有这条消息");
        return turns63::accepted(prior[0]["id"], prior[0]["state"], key);
    }
    if (op == "reply") {
        auto answer = need(j, "text", 1000);
        db.query("BEGIN IMMEDIATE");
        try {
            check(turns63::find(db, sid, key).empty(), "该消息标识已使用");
            auto prior = db.query(
                "SELECT a.job,e.text,j.state FROM turn_answers a JOIN events e ON e.id=a.event_id "
                "JOIN jobs j ON j.id=a.job WHERE a.sid=? AND a.request_id=?",
                {sid, key});
            if (!prior.empty()) {
                check(prior[0]["job"] == id && prior[0]["text"] == answer, "回答与原消息不匹配");
                db.query("COMMIT");
                return turns63::accepted(id, prior[0]["state"], key);
            }
            db.query(
                "UPDATE agent_resume SET answer=? WHERE job=? AND sid=? AND question<>'' AND answer='' AND EXISTS (SELECT 1 FROM jobs WHERE id=? AND sid=? AND state='paused' AND verify IN (4,5))",
                {answer, id, sid, id, sid});
            check(db.changed() == 1, "该会话没有等待回答的任务");
            db.query(
                "UPDATE jobs SET state='queued',due=?,output='已收到回答，继续执行' WHERE id=? AND sid=? AND state='paused'",
                {now(), id, sid});
            check(db.changed() == 1, "任务已取消");
            auto q = db.query("SELECT question FROM agent_resume WHERE job=? AND sid=?", {id, sid});
            db.log(sid, "assistant", clip(q.at(0).at("question"), 640));
            db.log(sid, "user", answer);
            if (!key.empty())
                db.query("INSERT INTO turn_answers VALUES(?,?,?,?)", {sid, key, id, db.last()});
            db.query("UPDATE agent_turns SET progress='已收到回答' WHERE job=? AND sid=?", {id, sid});
            db.query("COMMIT");
        } catch (...) {
            db.query("ROLLBACK");
            throw;
        }
        return turns63::accepted(id, "queued", key);
    }
    const string retry = op == "retry" ? id : "";
    const bool local = op == "local" || !retry.empty();
    check(local || op == "ask", "未知的任务类型");
    auto text = retry.empty() ? need(j, "text", 12000) : string();
    auto model = local ? string("Local") : get(j, "model", pinea_models::reason);
    if (!local) {
        check(hasKey, "请先配置 MAP Key");
        check(model == pinea_models::reason || model == pinea_models::text, "请选择 MiniCPM5 系列");
    }
    db.query("BEGIN IMMEDIATE");
    try {
        check(db.session() == sid, "会话已切换，请在当前会话重试");
        check(
            key.empty() ||
                db.query("SELECT 1 FROM turn_answers WHERE sid=? AND request_id=?", {sid, key}).empty(),
            "消息标识已使用");
        auto prior = turns63::find(db, sid, key);
        if (!prior.empty()) {
            auto &old = prior.front();
            check(old["retry_of"] == retry &&
                      (!retry.empty() || (old["text"] == text && old["model"] == model)),
                  "消息标识与内容不匹配");
            db.query("COMMIT");
            return turns63::accepted(old["id"], old["state"], key);
        }
        if (!retry.empty()) {
            check(!key.empty(), "请使用新的消息标识");
            auto rows = db.query(
                "SELECT j.text,j.model FROM agent_turns t JOIN jobs j ON j.id=t.job AND j.sid=t.sid "
                "WHERE t.job=? AND t.sid=? AND j.state='failed' AND j.verify=4 AND substr(j.text,1,11)='agent-goal ' "
                "AND t.photo='' AND t.outcome IN ('retry','missed') "
                "AND NOT EXISTS(SELECT 1 FROM agent_turns WHERE retry_of=t.job)",
                {retry, sid});
            check(rows.size() == 1, "不能重新执行，请核对原消息");
            text = rows[0].at("text");
        }
        check(
            db.query(
                  "SELECT id FROM jobs WHERE state IN ('queued','running','paused','review') LIMIT 128")
                    .size() < 128,
            "请先整理任务列表");
        id = enqueue(db, sid, "chat", text, model, 0, 0, "queued", true);
        db.query("UPDATE jobs SET verify=? WHERE id=?", {local ? "4" : "5", id});
        db.query("INSERT INTO agent_resume(job,sid) VALUES(?,?)", {id, sid});
        auto cap = number(j, "max_chat_posts", 0, 1000);
        if (cap) {
            check(local && text.rfind("agent-goal ", 0) == 0, "模型调用上限只适用于本机目标");
            db.query("INSERT INTO turn_post_budget(job,lim) VALUES(?,?)", {id, to_string(cap)});
        }
        if (!local || text.rfind("agent-goal ", 0) == 0)
            turns63::accept(db, sid, id, key,
                            local ? text.substr(11) : text.substr(0, text.find("\n#skill:")), retry);
        else {
            check(key.empty(), "本地脚本请从工作区执行");
            db.log(sid, "tool", "#" + id + " 本机任务已提交");
        }
        db.query("COMMIT");
    } catch (...) {
        db.query("ROLLBACK");
        throw;
    }
    return turns63::accepted(id, "queued", key);
}
} // namespace agent_queue
