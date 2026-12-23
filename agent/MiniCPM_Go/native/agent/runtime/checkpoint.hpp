#pragma once
#include "run.hpp"
#include "loop.hpp"
#include "recover.hpp"

namespace native_agent {
namespace checkpoint51 {

// Recovered calls may reuse a provider's short call ID. Only the same
// successful action, call ID AND canonical arguments constitute a replay.
// In particular, a different bash command with the same ID is still valid.
inline bool effectful(const goagent::Call &c) {
    if (c.name == "go_ask" || c.name == "read_screen" || c.name == "see_screen" ||
        c.name == "go_desktop" || c.name == "go_info" || c.name == "go_log")
        return false;
    if (c.name == "go_files" || c.name == "go_skill" || c.name == "go_memory")
        return goagent::loop_detail::effect(c.name, c.args);
    return true;
}
inline void begin(Job &job, const goagent::Call &c) {
    job.verify();
    check(c.step >= 1 && c.step <= 128 && c.ordinal == 1 && c.step > job.cursor,
          "本轮工具序号已执行或无效");
    if (!job.context.empty() && effectful(c)) {
        auto frame = parse(job.context);
        auto *messages = recovery::field(frame.get(), "messages");
        check(cJSON_IsArray(messages), "断点消息缺失");
        auto *user = messages->child;
        for (auto *p = user; p; p = p->next)
            if (str(p, "role") == "user")
                user = p;
        check(user && str(user, "role") == "user", "断点中缺少原话");
        int seq = 0;
        for (auto *p = user->next; p; p = p->next) {
            if (str(p, "role") != "assistant")
                continue;
            ++seq;
            auto *calls = recovery::field(p, "tool_calls");
            auto *call = cJSON_IsArray(calls) ? calls->child : nullptr;
            if (!call || str(call, "id") != c.id)
                continue;
            auto prior = goagent::loop_detail::decode(call, seq, 1);
            if (prior.call.canonical != c.canonical)
                continue;
            check(job.db
                      .query("SELECT 1 FROM agent_steps WHERE job=? AND sid=? AND seq=? AND ord=1 "
                             "AND tool=? AND state IN ('done','reused')",
                             {job.id, job.sid, to_string(seq), c.name})
                      .empty(),
                  "该调用已有成功回执，未重放");
        }
    }
    Tx tx(job.db);
    check(job.db.query("SELECT 1 FROM agent_resume WHERE job=? AND sid=? AND cursor=? "
                       "AND NOT EXISTS (SELECT 1 FROM agent_steps WHERE job=? AND "
                       "(seq>=? OR state IN ('running','unknown','skipped')))",
                       {job.id, job.sid, to_string(c.step - 1), job.id, to_string(c.step)})
                  .size() == 1,
          "上一步回执不明，未继续执行");
    job.journal(c.step, c.ordinal, c.name, "running", 0);
    tx.commit();
}

// Called only on the ordinary single-call turn. The model gets a separate
// disposable copy with the current context; persist the clean loop history.
template <class Turn>
inline string save(Turn &t, const goagent::Call &c, const cJSON *messages, const string &marker,
                   const string &objective = {}) {
    auto *tail = cJSON_IsArray(messages) && messages->child ? messages->child->prev : nullptr;
    check(c.ordinal == 1 && c.step >= 1 && c.step <= 128 && tail && str(tail, "role") == "tool" &&
              str(tail, "tool_call_id") == c.id,
          "本轮工具回执尚未配对，未创建断点");
    auto frame = obj();
    // First field is a version/disposition marker read by recover.hpp.
    add(frame, "cp", marker);
    add(frame, "job", t.job.id);
    add(frame, "sid", t.job.sid);
    add(frame, "request", t.job.input);
    add(frame, "step", to_string(c.step));
    add(frame, "call", c.id);
    add(frame, "trace", t.trace);
    if (!objective.empty())
        add(frame, "objective64", objective);
    t.recall.save(frame.get());
    t.evidence.save(frame);
    t.repair.save(frame);
    t.display.save(frame.get());
    add(frame, "pending", t.terminal.pending ? "1" : "0");
    add(frame, "ran", t.runOK ? "1" : "0");
    for (const auto k : {"created", "used"}) {
        auto *a = cJSON_AddArrayToObject(frame.get(), k);
        if (!a)
            throw bad_alloc();
        for (const auto &name : (string(k) == "created" ? t.created : t.used)) {
            auto entry = own(cJSON_CreateString(name.c_str()));
            if (!entry || !cJSON_AddItemToArray(a, entry.get()))
                throw bad_alloc();
            entry.release();
        }
    }
    // Synchronous serialization only. cJSON references do not copy or take
    // ownership of the live terminal workspace and message array.
    if (!cJSON_AddItemReferenceToObject(frame.get(), "messages", const_cast<cJSON *>(messages)) ||
        !cJSON_AddItemReferenceToObject(frame.get(), "workspace", t.terminal.files.get()))
        throw bad_alloc();
    auto raw = pack(frame);
    check(raw.size() <= 524288, "任务上下文超过断点容量，已停止，请核对本次结果");
    return raw;
}

// A 'running' journal entry already exists, committed before the tool call.
// Either BOTH the final outcome and the next cursor are durable or NEITHER.
// On any exception the original 'running' entry forbids automatic retry.
template <class Turn>
inline void settle(Turn &t, const goagent::Call &c, const string &state, const cJSON *messages, int ms,
                   bool yield, const string &objective = {}) {
    Job &job = t.job;
    const string recorded =
        (c.name == "bash" && t.terminal.pending && state == "done") ? "nonzero" : state;
    const bool asking = recorded == "review" && c.name == "go_ask" && !t.wait.empty();
    const bool success = (recorded == "done" || recorded == "reused") && !t.terminal.pending &&
                         !t.display.awaitingReceipt;
    const bool opened = t.display.opened();
    check(!asking || !opened, "请先释放当前应用再提问");
    string data;
    if (success || asking)
        data = save(t, c, messages, opened ? "view" : asking ? "ask" : "v51", objective);

    Tx tx(job.db);
    t.recall.check();
    job.journal(c.step, c.ordinal, c.name, recorded, ms);
    if (asking) {
        job.suspend(t.wait, data, c.step);
    } else if (success && !opened && yield && job.round < 32) {
        // Release this worker for other jobs. Restored messages still count
        // toward the same global step and call budgets in loop.hpp.
        job.suspend("", data, c.step, 0);
    } else {
        // Clear the previous resumable point on failure, nonzero exit or
        // uncertain outcome. A later successful repair can create a new one.
        job.db.query("UPDATE agent_resume SET cursor=?,question='',answer='',context=? "
                     "WHERE job=? AND sid=? AND cursor<?",
                     {to_string(c.step), data, job.id, job.sid, to_string(c.step)});
        check(job.db.changed() == 1, "断点游标已变更，未重放");
    }
    tx.commit();
}

// True iff the last observation is the one pending question whose answer
// must replace the review receipt.  Call before detaching messages/files.
inline bool validate(Job &job, const Json &frame) {
    const auto kind = get(frame, "cp");
    const bool legacy = kind.empty();
    const bool answering = kind == "ask" || legacy;
    check(job.mode == "4" && job.input.rfind("agent-goal ", 0) == 0 && job.cursor > 0 &&
              job.cursor <= 128 && job.round >= 0 && job.round <= 32 && (answering || kind == "v51") &&
              (answering ? !job.question.empty() && !job.answer.empty()
                         : job.question.empty() && job.answer.empty()),
          "断点已失效或未收到回答");
    if (!legacy) {
        const auto state = recovery::inspect(job.db, frame.get(), job.id, job.sid, job.input,
                                             to_string(job.cursor), job.question, job.answer);
        check(state == recovery::Status::finished || state == recovery::Status::answered,
              "断点与任务、回答或工具回执不一致，未重放操作");
        return state == recovery::Status::answered;
    }
    const auto rows = job.db.query(
        "SELECT seq,tool,state FROM agent_steps WHERE job=? AND sid=? AND ord=1 ORDER BY seq LIMIT 129",
        {job.id, job.sid});
    check(rows.size() == size_t(job.cursor) &&
              job.db
                  .query("SELECT 1 FROM agent_steps WHERE job=? AND (sid<>? OR seq>? OR "
                         "state IN ('running','unknown','skipped')) LIMIT 1",
                         {job.id, job.sid, to_string(job.cursor)})
                  .empty(),
          "工具执行结果不明，请先核对任务");

    auto *messages = cJSON_GetObjectItemCaseSensitive(frame.get(), "messages");
    check(cJSON_IsArray(messages), "断点消息缺失");
    auto *last = messages->child;
    for (auto *p = last; p; p = p->next)
        if (str(p, "role") == "user")
            last = p;
    check(last && str(last, "role") == "user", "断点中缺少原话");
    for (size_t i = 0; i < rows.size(); ++i) {
        const auto &row = rows[i];
        auto *assistant = last->next;
        auto *calls = cJSON_GetObjectItemCaseSensitive(assistant, "tool_calls");
        check(str(assistant, "role") == "assistant" && cJSON_IsArray(calls) &&
                  cJSON_GetArraySize(calls) == 1,
              "断点中缺少已配对调用");
        auto *call = calls->child;
        auto *fn = cJSON_GetObjectItemCaseSensitive(call, "function");
        last = assistant->next;
        const auto id = str(call, "id");
        check(!id.empty() && last && str(last, "role") == "tool" && str(last, "tool_call_id") == id &&
                  row.at("seq") == to_string(i + 1) && row.at("tool") == str(fn, "name"),
              "断点与执行记录不一致");
        if (i + 1 == rows.size()) {
            const auto state = row.at("state");
            check(!last->next && (legacy || get(frame, "call") == id) &&
                      (answering ? state == "review" && row.at("tool") == "go_ask" &&
                                       get(parse(str(last, "content")), "state") == "review"
                                 : state == "done" || state == "reused"),
                  "最后的工具回执无效");
        }
    }
    return answering;
}

// Final export and completion are not model calls. Retire the previous
// checkpoint before touching the user's workspace so an interrupted export
// cannot trigger the last operation again.
inline void close(Job &job) {
    Tx tx(job.db);
    job.verify();
    job.db.query("DELETE FROM agent_resume WHERE job=? AND sid=?", {job.id, job.sid});
    check(job.db.changed() == 1, "任务断点已关闭");
    tx.commit();
}

// Only defer an unanswered model request after an acknowledged, closed
// step. There is no retry of an actuator, a failed command or an export.
inline bool defer(Job &job, long retryAfter) {
    if (job.round >= 32 || retryAfter > 240)
        return false;
    Tx tx(job.db);
    job.verify();
    auto rows = job.db.query(
        "SELECT context,cursor,question,answer FROM agent_resume WHERE job=? AND sid=? "
        "AND cursor>0 AND ((question='' AND answer='') OR (question<>'' AND answer<>'')) AND NOT EXISTS "
        "(SELECT 1 FROM agent_steps WHERE job=? AND state IN ('unknown','running','skipped'))",
        {job.id, job.sid, job.id});
    if (rows.size() != 1)
        return false;
    auto frame = parse(rows[0].at("context"));
    const bool answered = !rows[0].at("answer").empty();
    if (get(frame, "cp") != (answered ? "ask" : "v51") || get(frame, "job") != job.id ||
        get(frame, "sid") != job.sid || get(frame, "step") != rows[0].at("cursor"))
        return false;
    if (answered &&
        recovery::inspect(job.db, frame.get(), job.id, job.sid, job.input, rows[0].at("cursor"),
                          rows[0].at("question"), rows[0].at("answer")) != recovery::Status::answered)
        return false;
    auto count = cJSON_GetObjectItemCaseSensitive(frame.get(), "rateRetries");
    int n = count && cJSON_IsNumber(count) ? count->valueint : 0;
    if (n < 0 || n >= 2)
        return false;
    cJSON_DeleteItemFromObjectCaseSensitive(frame.get(), "rateRetries");
    cJSON_AddNumberToObject(frame.get(), "rateRetries", n + 1);
    const long delay = max(retryAfter, n ? 60L : 20L);
    auto saved = pack(frame);
    if (saved.size() > 524288)
        return false;
    // Job::suspend starts a new question and deliberately clears the last
    // answer. A retry must preserve both halves of the previous exchange.
    job.db.query(
        "UPDATE agent_resume SET context=?,rounds=rounds+1 WHERE job=? AND sid=? AND rounds<32",
        {saved, job.id, job.sid});
    if (job.db.changed() != 1)
        return false;
    job.db.query(
        "UPDATE jobs SET state='queued',due=?,output=? WHERE id=? AND sid=? AND state='running'",
        {to_string(time(nullptr) + delay),
         "模型限流，已保存第 " + rows[0].at("cursor") + " 步，" + to_string(delay) + " 秒后继续",
         job.id, job.sid});
    if (job.db.changed() != 1)
        return false;
    tx.commit();
    return true;
}
} // namespace checkpoint51
} // namespace native_agent
