#pragma once
#include "agent/models/registry.hpp"
#include "store.hpp"
#include <dirent.h>
#include <sys/wait.h>
#include <signal.h>

static const map<string, string> apps = {{"benchmark", "跑分测试"},
                                         {"imu_ahrs", "姿态解算"},
                                         {"classifier", "图像分类"},
                                         {"find_blobs", "色块检测"},
                                         {"line_tracking", "巡线"},
                                         {"ocr", "本地文字识别"},
                                         {"human_pose", "人体姿态"},
                                         {"face_landmarks", "人脸关键点"},
                                         {"mono_depth_estimation", "单目深度"},
                                         {"yolo11_seg", "图像分割"},
                                         {"camera", "相机"},
                                         {"photos", "相册"},
                                         {"settings", "设置"},
                                         {"detector", "目标检测"},
                                         {"scan_qrcode", "扫码"},
                                         {"face_tracking", "人脸追踪"},
                                         {"hand_landmarks", "手势识别"},
                                         {"face_emotion", "表情识别"},
                                         {"gesture_classifier", "手势分类"},
                                         {"human_pose_classifier", "姿态分类"},
                                         {"tracker_counter", "跟踪计数"},
                                         {"yolo_obb", "旋转框检测"}};
static const Args models = {pinea_models::reason,   pinea_models::text, "MiniCPM-V-4.7-1B",
                            pinea_models::vision,   pinea_models::ocr,  "MiniCPM-OCR-Jev",
                            pinea_models::synthesis};
static Json metrics() {
    auto out = obj();
    ifstream f("/proc/meminfo");
    string name, unit;
    long kb;
    while (f >> name >> kb >> unit) {
        if (name == "MemAvailable:")
            add(out, "available_mib", to_string(kb / 1024));
        if (name == "MemTotal:")
            add(out, "total_mib", to_string(kb / 1024));
    }
    struct statvfs v{};
    if (!statvfs(".", &v))
        add(out, "disk_free_mib", to_string(v.f_bavail * v.f_frsize / 1048576ULL));
    add(out, "uptime_s", to_string(stol(firstLine("/proc/uptime"))));
    add(out, "time", now());
    return out;
}
static string workspace(const string &sid) {
    auto dir = "files/" + sid;
    fs::create_directories(dir);
    check(!fs::is_symlink(dir), "工作区路径异常");
    return dir;
}
static string filePath(const string &sid, const string &name) {
    check(!name.empty() && name.size() <= 124 && name.front() != '.' &&
              name.find_first_of("/\\:") == string::npos &&
              none_of(name.begin(), name.end(), [](unsigned char c) { return c < 32; }),
          "仅支持工作区单个文件名");
    auto ext = fs::path(name).extension();
    check(ext == ".md" || ext == ".txt" || ext == ".json" || ext == ".csv" || ext == ".py" ||
              ext == ".cpp" || ext == ".h" || ext == ".log",
          "不支持此文件类型");
    auto p = workspace(sid) + "/" + name;
    auto st = fs::symlink_status(p);
    check(!fs::exists(st) || (fs::is_regular_file(st) && fs::hard_link_count(p) == 1),
          "不接受链接或特殊文件");
    return p;
}
static string readFile(const string &p, size_t n = 24000) {
    ifstream f(p, ios::binary);
    check(bool(f), "无法读取文件");
    string s(n + 4, ' ');
    f.read(s.data(), s.size());
    s.resize(f.gcount());
    check(s.find('\0') == string::npos, "只支持 UTF-8 文本");
    return clip(s, n);
}
static void writeNew(const string &path, const string &text) {
    int fd = open(path.c_str(), O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0600);
    check(fd >= 0, "文件已存在或无法创建");
    auto n = write(fd, text.data(), text.size());
    int rc = close(fd);
    if (n != (ssize_t)text.size() || rc != 0) {
        unlink(path.c_str());
        throw runtime_error("write failed");
    }
}
static Rows files(const string &sid, const string &key = "") {
    Rows list;
    for (auto &entry : fs::directory_iterator(workspace(sid))) {
        string n = entry.path().filename();
        try {
            filePath(sid, n);
        } catch (const invalid_argument &) {
            continue;
        }
        if (n.find(key) == string::npos)
            continue;
        list.push_back({{"name", n}, {"size", to_string(entry.file_size())}});
        if (list.size() >= 120)
            break;
    }
    sort(list.begin(), list.end(), [](auto &a, auto &b) { return a.at("name") < b.at("name"); });
    return list;
}
static Json fileAction(Store &db, const Json &j, const string &sid, bool admin) {
    string op = get(j, "op", "list"), name = get(j, "name");
    if (op == "list") {
        auto r = obj();
        add(r, "files", arrayJson(files(sid, name)));
        return r;
    }
    if (op == "search") {
        auto needle = need(j, "text", 128);
        Rows hits;
        for (auto &row : files(sid, name)) {
            auto text = readFile(filePath(sid, row["name"]), 48000);
            auto pos = text.find(needle);
            if (pos == string::npos)
                continue;
            auto start = text.rfind('\n', pos);
            start = (start == string::npos) ? 0 : start + 1;
            hits.push_back({{"name", row["name"]},
                            {"match", clip(text.substr(pos - start > 100 ? pos : start), 240)}});
            if (hits.size() >= 8)
                break;
        }
        auto r = obj();
        add(r, "matches", arrayJson(hits));
        return r;
    }
    string p = filePath(sid, name);
    if (op == "read") {
        auto r = obj();
        add(r, "text", readFile(p, admin ? 48000 : 2400));
        add(r, "size", to_string(fs::file_size(p)));
        return r;
    }
    if (op == "rename") {
        string next = filePath(sid, need(j, "to"));
        check(admin && !fs::exists(next), "仅面板可重命名，目标不能存在");
        fs::rename(p, next);
    } else if (op == "archive") {
        check(admin, "请在面板归档");
        fs::create_directories("archive");
        fs::rename(p, "archive/" + sid + "-" + now() + "-" +
                          db.query("SELECT ifnull(max(id),0) AS n FROM events")[0]["n"] + "-" + name);
    } else {
        string text = need(j, "text", admin ? 48000 : 6000);
        if (op == "create")
            writeNew(p, text);
        else if (op == "append" || op == "save") {
            check(op == "append" || admin, "覆盖写入需要面板确认");
            check(fs::file_size(p) <= 48000, "文件过大，请通过 SSH 编辑");
            string old = readFile(p, 48000);
            if (op == "append")
                text = old + "\n" + text;
            check(text.size() <= 48000, "文件超过 48KB");
            if (op == "save")
                check(get(j, "original") == old, "原内容已改变，请刷新后重试");
            string tmp = p + ".tmp-" + to_string(getpid());
            writeNew(tmp, text);
            fs::rename(tmp, p);
        } else
            throw invalid_argument("未知文件操作");
    }
    db.log(sid, "file", op + " " + name);
    return result("文件操作已完成");
}
static Json history(Store &db, string sid, string key, int limit) {
    auto out = obj();
    add(out, "events",
        arrayJson(
            db.query("SELECT * FROM events WHERE sid=? AND instr(text,?)>0 ORDER BY id DESC LIMIT ?",
                     {sid, key, to_string(limit)})));
    return out;
}
static string enqueue(Store &db, const string &sid, const string &kind, const string &text,
                      const string &model, long delay, long period, const string &state,
                      bool privateJob = false) {
    db.query(
        "INSERT INTO jobs(sid,kind,text,model,state,due,period,ts) VALUES(?,?,?,?,?,?,?,?)",
        {sid, kind, text, model, state, to_string(time(nullptr) + delay), to_string(period), now()});
    auto id = db.last();
    db.log(sid, "queue", "#" + id + " " + kind + " " + (privateJob ? "智能体任务" : clip(text, 120)));
    return id;
}
#include "agent/runtime/queue.hpp"
// A list never needs the full terminal transcript. Only opt-in local UI
// requests use projections. Details and old clients keep their existing API.
static string jobSelect(const Json &j, bool admin) {
    return admin && get(j, "summary") == "yes"
               ? "SELECT id,kind,state,verify,substr(text,1,160) AS text,"
                 "CASE WHEN state='paused' AND verify IN (4,5) AND instr(output,'继续任务')>0 "
                 "AND length(output)>120 THEN substr(output,1,100)||'…继续任务' "
                 "ELSE substr(output,1,120) END AS output FROM jobs "
               : "SELECT * FROM jobs ";
}
static Json action(Store &db, const string &path, const Json &j, bool admin, bool hasKey) {
    auto sid = db.session();
    check(get(j, "_sid", sid) == sid, "会话已切换，请在当前会话重试");
    if (!get(j, "_parent").empty())
        check(!db.query("SELECT id FROM jobs WHERE id=? AND sid=? AND state='running'",
                        {get(j, "_parent"), sid})
                   .empty(),
              "父任务已停止");
    auto id = to_string(number(j, "id", 0, 999999999));
    auto op = get(j, "op", "list");
    auto out = obj();
    if (path == "info")
        return metrics();
    if (path == "agent" && admin)
        return agent_queue::route(db, sid, j, hasKey);
    if (path == "search" && admin) {
        add(out, "matches",
            arrayJson(db.query(
                "SELECT e.id,e.sid,e.kind,e.text,e.ts,s.name FROM events e JOIN sessions s ON s.id=e.sid WHERE e.kind IN ('user','assistant','note','tool','plan','result') AND e.id<? ORDER BY e.id DESC LIMIT 64",
                {to_string(number(j, "before", 999999999, 999999999))})));
        return out;
    }
    if (path == "background" && admin) {
        add(out, "jobs",
            arrayJson(db.query(
                "SELECT j.id,j.kind,j.sid,s.name,j.state,j.due,j.period,CASE WHEN j.verify=3 THEN '智能体任务' ELSE substr(j.text,1,160) END AS text FROM jobs j JOIN sessions s ON j.sid=s.id WHERE j.state IN ('running','queued','paused','review','pc_wait') ORDER BY j.state='review' DESC,j.state='running' DESC,j.due LIMIT 80")));
        add(out, "recent",
            arrayJson(db.query(
                "SELECT j.id,j.kind,j.sid,s.name,j.state,j.due,j.period,CASE WHEN j.verify=3 THEN '智能体任务' ELSE substr(j.text,1,160) END AS text FROM jobs j JOIN sessions s ON j.sid=s.id WHERE j.state IN ('done','failed','cancelled') ORDER BY j.id DESC LIMIT 30")));
        long size = 0, resident = 0;
        ifstream statm("/proc/self/statm");
        statm >> size >> resident;
        add(out, "memory_kb", to_string(resident * sysconf(_SC_PAGESIZE) / 1024));
        add(out, "pid", to_string(getpid()));
        return out;
    }
    if (path == "record" && admin) {
        const string role = need(j, "role", 16);
        check(role == "user" || role == "assistant" || role == "tool" || role == "error" ||
                  role == "voice" || role == "plan",
              "未知事件");
        db.log(sid, role, need(j, "text", 16000));
        return result("已保存");
    }
    if (path == "timeline" && admin) {
        if (op == "probe") {
            add(out, "session", rowJson({{"id", sid}}));
            add(out, "key", hasKey ? "yes" : "no");
            return out;
        }
        add(out, "session", rowJson(db.query("SELECT * FROM sessions WHERE active=1")[0]));
        if (get(j, "turns") == "yes") {
            db.query("BEGIN");
            try {
                auto events = db.query(
                    "SELECT e.id,e.kind,substr(e.text,1,1600) AS text,e.ts,"
                    "coalesce(u.job,r.job,'') AS job_id FROM events e "
                    "LEFT JOIN agent_turns u ON u.user_event=e.id AND u.sid=e.sid "
                    "LEFT JOIN agent_turns r ON r.reply_event=e.id AND r.sid=e.sid "
                    "WHERE e.sid=? AND e.kind NOT IN ('usage','queue') ORDER BY e.id DESC LIMIT 24",
                    {sid});
                auto jobs = db.query(
                    "SELECT id,kind,state,verify,substr(text,1,160) AS text,substr(output,1,700) AS output "
                    "FROM jobs WHERE sid=? ORDER BY " +
                        string(Store::priority) + " LIMIT 12",
                    {sid});
                turns63::decorate(db, jobs, sid);
                db.query("COMMIT");
                add(out, "events", arrayJson(events));
                add(out, "jobs", arrayJson(jobs));
            } catch (...) {
                try {
                    db.query("ROLLBACK");
                } catch (...) {
                }
                throw;
            }
            add(out, "key", hasKey ? "yes" : "no");
            return out;
        }
        add(out, "events",
            arrayJson(db.query(
                "SELECT id,kind,substr(text,1,1600) AS text,ts FROM events WHERE sid=? AND kind NOT IN ('usage','queue') ORDER BY id DESC LIMIT 18",
                {sid})));
        add(out, "jobs",
            arrayJson(db.query(
                jobSelect(j, admin) +
                    "WHERE sid=? AND state IN ('review','queued','running','pc_wait') ORDER BY state='review' DESC,id DESC LIMIT 10",
                {sid})));
        add(out, "key", hasKey ? "yes" : "no");
        return out;
    }
    if (path == "home" && admin) {
        auto m = metrics();
        add(m, "session", rowJson(db.query("SELECT * FROM sessions WHERE active=1")[0]));
        add(m, "key", hasKey ? "yes" : "no");
        add(m, "counts",
            rowJson(db.query(
                "SELECT count(*) AS total,sum(state IN ('queued','running')) AS pending,sum(state='review') AS review FROM jobs WHERE sid=?",
                {sid})[0]));
        add(m, "notes",
            arrayJson(db.query(
                "SELECT id,text,ts FROM events WHERE kind='note' AND sid=? ORDER BY id DESC LIMIT 8",
                {sid})));
        add(m, "next",
            arrayJson(db.query(
                "SELECT * FROM jobs WHERE sid=? AND state='review' ORDER BY id DESC LIMIT 1", {sid})));
        return m;
    }
    if (path == "sessions") {
        if (op == "new" || op == "switch" || (admin && op == "fork")) {
            if (op != "switch") {
                db.query("INSERT INTO sessions(name,active,ts) VALUES(?,0,?)",
                         {need(j, "name", 90), now()});
                id = db.last();
                if (op == "fork")
                    db.query(
                        "INSERT INTO events(sid,kind,text,ts) SELECT ?,kind,text,ts FROM (SELECT * FROM events WHERE sid=? AND kind IN ('user','assistant','note') ORDER BY id DESC LIMIT 80) ORDER BY id",
                        {id, sid});
            }
            check(!db.query("SELECT id FROM sessions WHERE id=?", {id}).empty(), "会话不存在");
            db.query("UPDATE sessions SET active=(id=?)", {id});
        } else if (op == "rename") {
            db.query("UPDATE sessions SET name=? WHERE id=?", {need(j, "name", 90), sid});
        } else
            check(op == "list", "未知会话操作");
        add(out, "sessions",
            arrayJson(db.query("SELECT * FROM sessions ORDER BY active DESC,id DESC LIMIT 100")));
    } else if (path == "history") {
        return history(db, sid, get(j, "query"), admin ? 80 : 8);
    } else if (path == "note") {
        db.log(sid, "note", need(j, "text"));
        return result("已记到当前工作区");
    } else if (path == "files") {
        if (!admin && (op == "create" || op == "append" || op == "rename" || op == "archive")) {
            string name = need(j, "name");
            auto dest = filePath(sid, name);
            check(op == "create" ? !fs::exists(dest) : fs::exists(dest),
                  "请核对文件名，新建不得覆盖已有文件");
            auto request = obj();
            add(request, "op", op);
            add(request, "name", name);
            if (op == "rename") {
                auto to = need(j, "to");
                check(!fs::exists(filePath(sid, to)), "文件名已被占用");
                add(request, "to", to);
            } else if (op != "archive")
                add(request, "text", need(j, "text", 6000));
            add(out, "id", enqueue(db, sid, "file", pack(request), "", 0, 0, "review"));
            add(out, "message", "等待对话内确认文件操作");
        } else
            return fileAction(db, j, sid, admin);
    } else if (path == "apps") {
        Rows a;
        for (auto &[k, v] : apps)
            if (fs::exists("/maixapp/apps/" + k + "/app.yaml"))
                a.push_back({{"id", k}, {"name", v}});
        add(out, "apps", arrayJson(a));
        if (op == "gesture") {
            string preset = need(j, "preset", 16);
            check(preset == "mode" || preset == "axis" || preset == "swipe", "未知手势");
            add(out, "id", enqueue(db, sid, "gesture", preset, "", 0, 0, "review"));
            add(out, "message", "等待板端审核目标和每一步坐标，未执行");
        } else if (op == "open") {
            string target = need(j, "app");
            check(apps.count(target) && fs::exists("/maixapp/apps/" + target + "/app.yaml"),
                  "应用不可用");
            add(out, "id", enqueue(db, sid, "app", target, "", 0, 0, "review"));
            add(out, "message", "等待用户在当前对话确认打开");
        } else
            check(op == "list", "未知应用操作");
    } else if (path == "tasks") {
        if (op == "list") {
            auto rows = db.query(jobSelect(j, admin) + "WHERE sid=? ORDER BY " + Store::priority +
                                     " LIMIT " + (admin ? "80" : "8"),
                                 {sid});
            if (!admin) {
                if (rows.size() > 8)
                    rows.resize(8);
                for (auto &r : rows) {
                    if (r["verify"] == "3" || r["verify"] == "4" || r["verify"] == "5") {
                        r["text"] = "智能体任务";
                        r["output"] = "仅限本机查看";
                    } else
                        r["output"] =
                            r["kind"] == "terminal" ? "终端输出仅限本机查看" : clip(r["output"], 320);
                }
            }
            add(out, "jobs", arrayJson(rows));
        } else if (op == "get") {
            auto r = db.query("SELECT * FROM jobs WHERE id=? AND sid=?", {id, sid});
            check(!r.empty(), "没有这个任务");
            if (admin)
                turns63::decorate(db, r, sid, true);
            if (!admin && (r[0]["verify"] == "3" || r[0]["verify"] == "4" || r[0]["verify"] == "5")) {
                r[0]["text"] = "智能体任务";
                r[0]["output"] = "仅限本机查看";
            }
            if (!admin && r[0]["kind"] == "terminal")
                r[0]["output"] = "请在板端查看终端结果";
            return rowJson(r[0]);
        } else if ((op == "pause" || op == "resume") && admin) {
            bool pause = op == "pause";
            if (!pause)
                check(
                    db.query(
                          "SELECT 1 FROM agent_resume WHERE job=? AND sid=? AND question<>'' AND answer=''",
                          {id, sid})
                        .empty(),
                    "请先在对话页输入 继续任务 " + id + " 和你的回答");
            db.query("UPDATE jobs SET state=? WHERE id=? AND sid=? AND state=?",
                     {pause ? "paused" : "queued", id, sid, pause ? "queued" : "paused"});
            check(db.changed(), "任务状态已改变，请刷新");
            db.log(sid, "tool", "#" + id + (pause ? " 已暂停" : " 已恢复"));
            return result("状态已更新");
        } else if (op == "cancel") {
            db.query(
                "UPDATE jobs SET state='cancelled',period=0 WHERE id=? AND sid=? AND state IN ('queued','review','running','pc_wait','paused')",
                {id, sid});
            check(db.changed(), "该任务已结束");
            db.discardInput(id);
            db.query("DELETE FROM agent_resume WHERE job=? AND sid=?", {id, sid});
            db.log(sid, "tool", "#" + id + " 已取消");
            return result("已取消");
        } else if (op == "approve" && admin) {
            auto rows = db.query("SELECT * FROM jobs WHERE state='review' AND id=?", {id});
            check(!rows.empty(), "没有待确认任务");
            auto &r = rows[0];
            check(r["sid"] == sid, "请先切换到任务对应的会话");
            if (r["kind"] == "file") {
                auto req = own(cJSON_Parse(r["text"].c_str()));
                auto fileOp = get(req, "op");
                check(fileOp == "create" || fileOp == "append" || fileOp == "archive" ||
                          fileOp == "rename",
                      "不支持的文件操作");
                auto res = fileAction(db, req, sid, true);
                db.query("UPDATE jobs SET state='done',output='已确认文件操作' WHERE id=?", {id});
                return res;
            } else if (r["kind"] == "gesture") {
                check(get(j, "app") == r["text"], "请在板上确认手势");
                db.query(
                    "UPDATE jobs SET state='done',output='已批准，执行结果在屏幕操作页' WHERE id=?",
                    {id});
                add(out, "preset", r["text"]);
            } else if (r["kind"] == "app") {
                check(get(j, "app") == r["text"] && apps.count(r["text"]), "请在板上确认目标");
                db.query("UPDATE jobs SET state='done',output='已确认切换请求' WHERE id=?", {id});
                db.log(sid, "tool", "已确认打开 " + apps.at(r["text"]));
                add(out, "launch", r["text"]);
            } else {
                db.query("UPDATE jobs SET state='queued',due=max(due,?) WHERE id=?", {now(), id});
                db.log(sid, "tool", "#" + id + " 已批准");
                add(out, "message", "已加入执行队列");
            }
        } else if (op == "add") {
            string kind = need(j, "kind"), text = get(j, "text"),
                   model = get(j, "model", pinea_models::reason);
            if (model == "auto") {
                bool simple = (text.rfind("翻译", 0) == 0 || text.rfind("润色", 0) == 0 ||
                               text.rfind("摘要", 0) == 0 || text.rfind("改写", 0) == 0);
                model = simple && text.size() < 2400 && get(j, "image").empty() ? pinea_models::text
                                                                                : pinea_models::reason;
            }
            long delay = number(j, "delay", 0, 31536000), period = number(j, "period", 0, 31536000);
            check(!period || period >= 60, "周期最短 60 秒");
            check(
                db.query(
                      "SELECT id FROM jobs WHERE state IN ('queued','review','running','pc_wait') LIMIT 64")
                        .size() < 64,
                "待办已满");
            if (kind == "terminal") {
                check(!period, "终端任务不可重复");
                text = need(j, "text", 768);
                string state = admin ? "queued" : "review";
                add(out, "id", enqueue(db, sid, kind, text, "", delay, 0, state));
                add(out, "state", state);
                add(out, "message", admin ? "终端任务已入队" : "请在板上确认命令，次序和结果见终端");
                return out;
            }
            if (kind == "chat") {
                check(hasKey, "请先配置个人 MAP Key");
                check(find(models.begin(), models.end(), model) != models.end(),
                      "只允许指定 MiniCPM 型号");
                text = need(j, "text", 12000);
                string image = get(j, "image");
                bool visual = model.rfind("MiniCPM-OCR-", 0) == 0 || model.rfind("MiniCPM-V-", 0) == 0;
                bool guide = text.rfind("/", 0) == 0 && text.find("\n#skill:") != string::npos;
                if (admin && !delay && !period && image.empty() &&
                    (guide || get(j, "native") == "yes") && get(j, "agent") != "yes" &&
                    get(j, "verify") != "yes" && get(j, "extension") != "yes") {
                    auto req = obj();
                    add(req, "op", "ask");
                    add(req, "text", text);
                    add(req, "model", model);
                    add(req, "request_id", get(j, "request_id"));
                    auto reply = agent_queue::route(db, sid, req, hasKey);
                    add(reply, "native", "yes");
                    return reply;
                }
                if (model == pinea_models::synthesis)
                    check(text.size() <= 1600 && !period, "语音文本过长或不允许周期合成");
                check(visual == !image.empty(), "图片必须使用视觉或 OCR 模型");
                if (visual) {
                    check(admin && image.size() < 2800000 && image.rfind("/9j/", 0) == 0 && !delay &&
                              !period,
                          "请用面板提交 JPEG");
                    check(image.find_first_not_of(
                              "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=") ==
                              string::npos,
                          "图片编码错误");
                }
                string state = admin ? "queued" : "review";
                string key = admin ? turns63::request(j) : "";
                bool media =
                    admin && !period && !delay && (visual || text.rfind("【文本附件】", 0) == 0);
                db.query("BEGIN IMMEDIATE");
                try {
                    if (media && !key.empty()) {
                        auto prior = turns63::find(db, sid, key);
                        if (!prior.empty()) {
                            check(prior[0]["text"] == text && prior[0]["model"] == model,
                                  "附件与已发送消息不同");
                            db.query("COMMIT");
                            return turns63::accepted(prior[0]["id"], prior[0]["state"], key);
                        }
                        check(db.query("SELECT 1 FROM turn_answers WHERE sid=? AND request_id=?",
                                       {sid, key})
                                  .empty(),
                              "消息标识已使用");
                    }
                    bool personal = get(j, "agent") == "yes";
                    if (personal)
                        check(admin && !period && !visual && model != pinea_models::synthesis &&
                                  get(j, "verify") != "yes" && get(j, "extension") != "yes",
                              "智能体只接受板端单次任务");
                    id = enqueue(db, sid, kind, text, model, delay, period, state, personal || media);
                    if (personal)
                        db.query("UPDATE jobs SET verify=3 WHERE id=?", {id});
                    if (get(j, "extension") == "yes") {
                        check((admin || state == "review") && !period && !delay && !visual &&
                                  model != pinea_models::synthesis && get(j, "verify") != "yes",
                              "扩展任务需本机单次确认");
                        db.query("UPDATE jobs SET verify=2 WHERE id=?", {id});
                    }
                    if (get(j, "verify") == "yes") {
                        check(model == pinea_models::ocr && admin, "只能核验 OCR 任务");
                        db.query("UPDATE jobs SET verify=1 WHERE id=?", {id});
                    }
                    if (media)
                        turns63::accept(db, sid, id, key, text.substr(0, text.find('\n')));
                    if (visual)
                        writeNew("image-" + id, image);
                    db.query("COMMIT");
                } catch (...) {
                    db.query("ROLLBACK");
                    throw;
                }
                add(out, "id", id);
                add(out, "state", state);
                add(out, "message", admin ? "已排队" : "等待用户在对话内确认");
                return out;
            }
            if (kind == "pc") {
                check(text == "status" || text == "files" || text == "git" || text == "build",
                      "不支持此电脑操作");
                check(!period && !delay, "电脑操作需实时确认");
            } else if (kind == "reminder")
                text = need(j, "text", 800);
            else
                check(kind == "status" || kind == "inventory" || kind == "export", "未知任务类型");
            string state = kind == "pc" ? "pc_wait" : period && !admin ? "review" : "queued";
            add(out, "id", enqueue(db, sid, kind, clip(text, 800), "", delay, period, state));
            add(out, "state", state);
            add(out, "message",
                state == "pc_wait"  ? "需在电脑桥接程序中人工确认"
                : state == "review" ? "等待触屏确认"
                                    : "已排队，完成后可在任务页查看");
        } else
            throw invalid_argument("未知任务操作");
    } else if (path == "pc" && admin) {
        if (op == "list")
            add(out, "jobs",
                arrayJson(db.query("SELECT id,text,ts FROM jobs WHERE state='pc_wait' ORDER BY id")));
        else {
            check(op == "finish" || op == "reject", "未知操作");
            db.query("UPDATE jobs SET state=?,output=? WHERE state='pc_wait' AND id=?",
                     {op == "finish" ? "done" : "cancelled", clip(get(j, "output"), 3000), id});
            check(db.changed(), "电脑请求已失效");
            auto item = db.query("SELECT sid,output FROM jobs WHERE id=?", {id})[0];
            db.log(item["sid"], "result",
                   "#" + id + " 电脑" + (op == "finish" ? "完成 " : "拒绝 ") +
                       clip(item["output"], 1600));
            return result("已处理");
        }
    } else
        throw invalid_argument("接口不存在");
    return out;
}
