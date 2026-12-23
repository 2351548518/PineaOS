#pragma once
#include "agent/models/registry.hpp"
#include "agent/runtime/recover.hpp"
#include <cjson/cJSON.h>
#include <sqlite3.h>
#include <algorithm>
#include <cerrno>
#include <chrono>
#include <cmath>
#include <cstring>
#include <ctime>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <memory>
#include <string>
#include <vector>
#include <map>
#include <stdexcept>
#include <unistd.h>
#include <sys/stat.h>
#include <sys/statvfs.h>
#include <fcntl.h>
using namespace std;
namespace fs = std::filesystem;
using Json = unique_ptr<cJSON, decltype(&cJSON_Delete)>;
using Args = vector<string>;
using Row = map<string, string>;
using Rows = vector<Row>;
static Json own(cJSON *p) {
    return Json(p, cJSON_Delete);
}
static Json obj() {
    return own(cJSON_CreateObject());
}
static string pack(const Json &j) {
    unique_ptr<char, decltype(&cJSON_free)> buf(cJSON_PrintUnformatted(j.get()), cJSON_free);
    if (!buf)
        throw bad_alloc();
    return buf.get();
}
static void add(Json &j, const string &k, const string &v) {
    cJSON_AddStringToObject(j.get(), k.c_str(), v.c_str());
}
static void add(Json &j, const string &k, Json v) {
    cJSON_AddItemToObject(j.get(), k.c_str(), v.release());
}
static string get(const Json &j, const char *k, string def = "") {
    auto p = cJSON_GetObjectItemCaseSensitive(j.get(), k);
    if (!p)
        return def;
    if (cJSON_IsString(p))
        return p->valuestring;
    if (cJSON_IsNumber(p) && isfinite(p->valuedouble) && abs(p->valuedouble) < 1e12 &&
        trunc(p->valuedouble) == p->valuedouble)
        return to_string((long long)p->valuedouble);
    throw invalid_argument(string("字段格式错误 ") + k);
}
static void check(bool ok, const string &msg) {
    if (!ok)
        throw invalid_argument(msg);
}
static string need(const Json &j, const char *k, size_t maxlen = 4096) {
    string s = get(j, k);
    check(s.find_first_not_of(" \n\r\t") != string::npos && s.size() <= maxlen,
          string("缺少或超长字段 ") + k);
    return s;
}
static long number(const Json &j, const char *k, long def, long maxval) {
    string s = get(j, k, to_string(def));
    check(!s.empty() && s.size() < 12 && s.find_first_not_of("0123456789") == string::npos,
          "需要非负整数");
    long n = stol(s);
    check(n <= maxval, "超出范围");
    return n;
}
static Json rowJson(const Row &row) {
    auto j = obj();
    for (const auto &[k, v] : row)
        add(j, k, v);
    return j;
}
static Json arrayJson(const Rows &rows) {
    auto a = own(cJSON_CreateArray());
    for (auto &r : rows)
        cJSON_AddItemToArray(a.get(), rowJson(r).release());
    return a;
}
static Json result(string message) {
    auto j = obj();
    add(j, "message", message);
    return j;
}
static string now() {
    return to_string(time(nullptr));
}
static string clip(const string &s, size_t n) {
    if (s.size() <= n)
        return s;
    while (n && (s[n] & 0xc0) == 0x80)
        --n;
    return s.substr(0, n);
}
static string firstLine(const string &path) {
    ifstream fin(path);
    string s;
    getline(fin, s);
    return s;
}
class Store {
    sqlite3 *db = nullptr;

  public:
    // SQLite expression indexes require the ORDER BY expression to match.
    static constexpr const char *priority =
        "CASE state WHEN 'review' THEN 0 WHEN 'running' THEN 1 WHEN 'queued' THEN 2 WHEN 'paused' THEN 3 ELSE 4 END,id DESC";
    void indexJobs() {
        query(string("CREATE INDEX IF NOT EXISTS jobs_by_session_priority ON jobs(sid,") + priority +
              ")");
    }
    // Optional side table: old workers and rollback builds can still use the
    // same jobs/events schema. Never include local receipts in SELECT * jobs.
    void turns() {
        query("CREATE TABLE IF NOT EXISTS agent_turns(job INTEGER PRIMARY KEY,sid INTEGER NOT NULL,"
              "request_id TEXT NOT NULL DEFAULT '',user_event INTEGER,reply_event INTEGER,"
              "progress TEXT DEFAULT '',trace TEXT DEFAULT '',photo TEXT DEFAULT '',"
              "outcome TEXT DEFAULT '',retry_of INTEGER)");
        query(
            "CREATE UNIQUE INDEX IF NOT EXISTS turn_request ON agent_turns(sid,request_id) WHERE request_id<>''");
        query(
            "CREATE UNIQUE INDEX IF NOT EXISTS turn_retry ON agent_turns(retry_of) WHERE retry_of IS NOT NULL");
        query("CREATE INDEX IF NOT EXISTS turn_user ON agent_turns(user_event)");
        query("CREATE INDEX IF NOT EXISTS turn_reply ON agent_turns(reply_event)");
        query("CREATE TABLE IF NOT EXISTS turn_answers(sid INTEGER,request_id TEXT,job INTEGER,"
              "event_id INTEGER,PRIMARY KEY(sid,request_id)) WITHOUT ROWID");
        query(
            "CREATE TABLE IF NOT EXISTS turn_post_budget(job INTEGER PRIMARY KEY,lim INTEGER NOT NULL,used INTEGER DEFAULT 0)");
    }
    bool hasTurns() {
        return !query("SELECT 1 FROM sqlite_master WHERE type='table' AND name='agent_turns'").empty();
    }
    Rows query(const string &sql, const Args &args = {}) {
        sqlite3_stmt *p = nullptr;
        if (sqlite3_prepare_v2(db, sql.c_str(), -1, &p, nullptr) != SQLITE_OK)
            throw runtime_error(sqlite3_errmsg(db));
        unique_ptr<sqlite3_stmt, decltype(&sqlite3_finalize)> stmt(p, sqlite3_finalize);
        if (sqlite3_bind_parameter_count(p) != (int)args.size())
            throw logic_error("SQL arity");
        for (size_t i = 0; i < args.size(); ++i)
            if (sqlite3_bind_text(p, i + 1, args[i].c_str(), -1, SQLITE_STATIC) != SQLITE_OK)
                throw runtime_error(sqlite3_errmsg(db));
        Rows rows;
        int state;
        while ((state = sqlite3_step(p)) == SQLITE_ROW) {
            Row row;
            for (int i = 0; i < sqlite3_column_count(p); ++i) {
                auto val = sqlite3_column_text(p, i);
                row[sqlite3_column_name(p, i)] = val ? (const char *)val : "";
            }
            rows.push_back(move(row));
        }
        if (state != SQLITE_DONE)
            throw runtime_error(sqlite3_errmsg(db));
        return rows;
    }
    string last() {
        return to_string(sqlite3_last_insert_rowid(db));
    }
    int changed() {
        return sqlite3_changes(db);
    }
    string session() {
        return query("SELECT id FROM sessions WHERE active=1").at(0).at("id");
    }
    void log(const string &sid, const string &kind, const string &text) {
        query("INSERT INTO events(sid,kind,text,ts) VALUES(?,?,?,?)", {sid, kind, text, now()});
    }
    // Only remove private, single-link transient files belonging to the
    // exact interrupted job. Do not enumerate directories or remove .wav
    // results, files belonging to a different model, or workspace content.
    void discardInput(const string &id) {
        if (id.empty() || id.front() == '0' || id.size() > 19 ||
            id.find_first_not_of("0123456789") != string::npos)
            return;
        auto rows = query("SELECT model FROM jobs WHERE id=? AND kind='chat' "
                          "AND state IN ('failed','cancelled')",
                          {id});
        if (rows.empty())
            return;
        const auto &model = rows[0].at("model");
        string path;
        if (model == pinea_models::synthesis)
            path = "audio-" + id + ".part";
        else if (model == "MiniCPM-V-4.7-1B" || model == pinea_models::vision ||
                 model == pinea_models::ocr || model == "MiniCPM-OCR-Jev")
            path = "image-" + id;
        else
            return;
        struct stat dir{}, file{};
        if (lstat(".", &dir) || dir.st_uid != geteuid() || (dir.st_mode & 0077) ||
            lstat(path.c_str(), &file) || !S_ISREG(file.st_mode) || file.st_nlink != 1 ||
            file.st_uid != geteuid() || (file.st_mode & 0077))
            return;
        if (unlink(path.c_str()) && errno != ENOENT)
            cerr << "temporary media cleanup failed\n";
    }
    void failInterrupted(const string &id, const string &reason, bool queued = false) {
        const string prior = queued ? "queued" : "running";
        if (query("SELECT 1 FROM jobs WHERE id=? AND state=?", {id, prior}).empty()) {
            if (!queued)
                discardInput(id);
            return;
        }
        if (native_agent::checkpoint51::recover(*this, id, queued))
            return;
        query("BEGIN IMMEDIATE");
        try {
            query("UPDATE jobs SET state='failed',output=? WHERE id=? AND state=?",
                  {reason, id, prior});
            if (changed()) {
                query("DELETE FROM agent_resume WHERE job=?", {id});
                query("INSERT INTO events(sid,kind,text,ts) SELECT sid,'error',?,? "
                      "FROM jobs WHERE id=?",
                      {"#" + id + " " + reason, now(), id});
                auto event = last();
                if (hasTurns())
                    query("UPDATE agent_turns SET progress='',reply_event=? WHERE job=?", {event, id});
            }
            query("COMMIT");
        } catch (...) {
            query("ROLLBACK");
            throw;
        }
        discardInput(id);
    }
    void recoverRunning(const string &reason) {
        for (const auto &row : query("SELECT id FROM jobs WHERE state='running'"))
            failInterrupted(row.at("id"), reason);
    }
    explicit Store(bool owner = true) {
        if (sqlite3_open_v2("go.db", &db, SQLITE_OPEN_READWRITE | (owner ? SQLITE_OPEN_CREATE : 0),
                            nullptr) != SQLITE_OK)
            throw runtime_error("open DB");
        sqlite3_busy_timeout(db, 4000);
        if (owner)
            query("PRAGMA journal_mode=WAL");
        // This is per connection. A committed pre-dispatch record must survive
        // the worker disappearing even when SQLite was built with NORMAL.
        query("PRAGMA synchronous=FULL");
        if (!owner) {
            query("PRAGMA cache_size=-512");
            query("PRAGMA trusted_schema=OFF");
            return;
        }
        query("PRAGMA cache_size=-768");
        query(
            "CREATE TABLE IF NOT EXISTS sessions(id INTEGER PRIMARY KEY,name TEXT,active INT,ts INT)");
        query(
            "CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY,sid INT,kind TEXT,text TEXT,ts INT)");
        query("CREATE INDEX IF NOT EXISTS events_by_session ON events(sid,id)");
        query(
            "CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY,sid INT,kind TEXT,text TEXT,model TEXT,state TEXT,due INT,period INT,output TEXT DEFAULT '',ts INT)");
        query("CREATE INDEX IF NOT EXISTS job_due ON jobs(state,due)");
        query(
            "CREATE TABLE IF NOT EXISTS app_review(job INTEGER PRIMARY KEY, target TEXT NOT NULL, stamp TEXT NOT NULL, label TEXT NOT NULL)");
        query("CREATE TRIGGER IF NOT EXISTS app_review_closed AFTER UPDATE OF state ON jobs "
              "WHEN OLD.kind='app' AND OLD.state='review' AND NEW.state!='review' "
              "BEGIN DELETE FROM app_review WHERE job=OLD.id; END");
        query(
            "CREATE TRIGGER IF NOT EXISTS app_review_removed AFTER DELETE ON jobs WHEN OLD.kind='app' "
            "BEGIN DELETE FROM app_review WHERE job=OLD.id; END");
        indexJobs();
        turns();
        if (query("SELECT 1 FROM pragma_table_info('jobs') WHERE name='verify'").empty())
            query("ALTER TABLE jobs ADD COLUMN verify INT NOT NULL DEFAULT 0");
        query("INSERT OR IGNORE INTO sessions VALUES(1,'日常',1,?)", {now()});
        query(
            "CREATE TABLE IF NOT EXISTS agent_steps(job INTEGER,sid INTEGER,seq INTEGER,ord INTEGER,tool TEXT,state TEXT,elapsed INTEGER,ts INTEGER,PRIMARY KEY(job,seq,ord)) WITHOUT ROWID");
        query(
            "CREATE TABLE IF NOT EXISTS agent_resume(job INTEGER PRIMARY KEY,sid INTEGER,cursor INTEGER DEFAULT 0,question TEXT DEFAULT '',answer TEXT DEFAULT '',context TEXT DEFAULT '',rounds INTEGER DEFAULT 0)");
        query(
            "UPDATE jobs SET state='paused',output='服务重启，可从上次已确认的步骤恢复' WHERE state='running' AND verify=4 AND substr(text,1,11)<>'agent-goal ' AND NOT EXISTS(SELECT 1 FROM agent_steps WHERE job=jobs.id AND state='running')");
        // Audit existing delayed continuations before recovering newly
        // interrupted jobs. Fresh goals have an empty cursor and no ledger.
        for (
            const auto &row : query(
                "SELECT j.id FROM jobs j LEFT JOIN agent_resume r ON j.id=r.job AND j.sid=r.sid "
                "WHERE j.state='queued' AND j.kind='chat' AND j.verify=4 AND substr(j.text,1,11)='agent-goal ' "
                "AND (r.job IS NULL OR r.cursor<>0 OR r.context<>'' OR r.question<>'' OR r.answer<>'' "
                "OR EXISTS(SELECT 1 FROM agent_steps WHERE job=j.id))"))
            failInterrupted(row.at("id"), "任务断点或回执不完整，未重放操作", true);
        recoverRunning("服务中断，未重放结果不明的操作");
        fs::create_directories("files");
    }
    ~Store() {
        sqlite3_close(db);
    }
};
