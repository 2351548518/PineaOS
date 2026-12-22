#pragma once
#include "../tools/photo.hpp"

namespace turns63 {
inline string request(const Json &j) {
    string key = get(j, "request_id");
    check(key.empty() ||
              (key.size() == 32 && key.find_first_not_of("0123456789abcdef") == string::npos),
          "消息标识无效");
    return key;
}
inline void accept(Store &db, const string &sid, const string &id, const string &key,
                   const string &text, const string &retry = "") {
    db.log(sid, "user", text);
    db.query(
        "INSERT INTO agent_turns(job,sid,request_id,user_event,retry_of) VALUES(?,?,?,?,nullif(?,''))",
        {id, sid, key, db.last(), retry});
}
inline Json accepted(const string &id, const string &state, const string &key) {
    auto out = result("已发送");
    add(out, "id", id);
    add(out, "state", state);
    add(out, "request_id", key);
    return out;
}
inline Rows find(Store &db, const string &sid, const string &key) {
    if (key.empty())
        return {};
    return db.query(
        "SELECT j.id,j.state,j.text,j.model,t.retry_of FROM agent_turns t JOIN jobs j ON j.id=t.job "
        "WHERE t.sid=? AND t.request_id=? AND t.request_id<>'' AND j.sid=t.sid",
        {sid, key});
}
inline string steps(Store &db, const string &sid, const string &id) {
    static const map<string, string> labels = {{"set_brightness", "调节并核对亮度"},
                                               {"open_app", "打开应用"},
                                               {"read_screen", "检查当前页面"},
                                               {"see_screen", "理解画面"},
                                               {"tap_control", "操作控件"},
                                               {"tap", "点按屏幕"},
                                               {"swipe", "滑动屏幕"},
                                               {"return_home", "返回桌面"},
                                               {"release", "交还操作权"},
                                               {"take_photo", "拍摄照片"},
                                               {"shutter", "拍摄照片"},
                                               {"capture_photo", "拍摄照片"},
                                               {"check_photo", "核对照片"},
                                               {"open_photo", "显示本次照片"},
                                               {"view_photo", "查看照片"},
                                               {"write_file", "写入文件"},
                                               {"bash", "运行命令"},
                                               {"go_ask", "询问用户"},
                                               {"go_skill", "读取技能"},
                                               {"go_memory", "读取记忆"},
                                               {"go_vision", "查看图片"},
                                               {"go_duplex", "理解语音"}};
    string lines;
    for (auto &r :
         db.query("SELECT tool,state FROM agent_steps WHERE job=? AND sid=? ORDER BY seq,ord LIMIT 96",
                  {id, sid})) {
        auto it = labels.find(r["tool"]);
        const auto &s = r["state"];
        if (!lines.empty())
            lines += "\n";
        lines += (it == labels.end() ? "调用工具" : it->second);
        lines += s == "done"      ? " · 已执行"
                 : s == "reused"  ? " · 已核对"
                 : s == "review"  ? " · 待回答"
                 : s == "running" ? " · 待核实"
                                  : " · 未完成";
    }
    return lines;
}
inline string actionFor(Row &row) {
    auto s = row["state"], p = row["photo"], o = row["outcome"];
    if (s == "paused" && !row["question"].empty())
        return "reply";
    if (s != "done" && s != "failed" && s != "cancelled")
        return "";
    if (!p.empty())
        return o == "photo" ? "photo" : "check";
    return s == "failed" && (o == "retry" || o == "missed") && row["retried"].empty() ? "retry" : "";
}
inline void decorate(Store &db, Rows &rows, const string &sid, bool detail = false) {
    // One indexed page, no per-message trace reads in the polling loop.
    if (rows.empty())
        return;
    Args ids{sid};
    string where;
    for (auto &row : rows) {
        if (!where.empty())
            where += ",";
        where += "?";
        ids.push_back(row.at("id"));
    }
    auto data = db.query(
        string(
            "SELECT t.job,t.request_id,t.progress,t.outcome,t.photo,"
            "EXISTS(SELECT 1 FROM agent_steps WHERE job=t.job) AS has_steps,"
            "(SELECT substr(question,1,640) FROM agent_resume WHERE job=t.job AND answer='') AS question,"
            "(SELECT c.job FROM agent_turns c WHERE c.retry_of=t.job) AS retried") +
            (detail ? ",t.trace" : "") + " FROM agent_turns t WHERE t.sid=? AND t.job IN (" + where +
            ")",
        ids);
    for (auto &item : data)
        for (auto &row : rows)
            if (item.at("job") == row.at("id")) {
                row.insert(item.begin(), item.end());
                row["action"] = actionFor(row);
                if (detail) {
                    row["steps"] = steps(db, sid, row.at("id"));
                    if (row["state"] == "done" && row["verify"] == "4" &&
                        row.at("text").rfind("agent-goal ", 0) == 0)
                        row["reply_safe"] = "yes";
                }
                break;
            }
}
inline Json verifyPhoto(Store &db, const string &sid, const string &id) {
    auto rows = db.query(
        "SELECT t.photo,t.outcome FROM agent_turns t JOIN jobs j ON j.id=t.job AND j.sid=t.sid "
        "WHERE t.sid=? AND t.job=? AND t.photo<>'' AND j.state IN ('done','failed','cancelled')",
        {sid, id});
    check(rows.size() == 1, "没有这次拍摄的凭证");
    auto token = rows.front().at("photo");
    bool ok = false;
    try {
        ok = native_agent::check_photo63(token);
    } catch (const exception &) {
    }
    // Reconciling an artifact never changes unrelated parts of a multi-goal result.
    if (ok)
        db.query("UPDATE agent_turns SET outcome='photo' WHERE sid=? AND job=? AND photo=?",
                 {sid, id, token});
    string text = ok ? "已在相册核实本次照片" : "还没有核实这张照片，未重新拍摄";
    auto out = result(text);
    add(out, "text", text);
    add(out, "action", ok ? "photo" : "check");
    add(out, "photo", token);
    return out;
}
} // namespace turns63
