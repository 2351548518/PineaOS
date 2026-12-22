#include "actions.hpp"
#include "admission_budget.hpp"
#include <algorithm>
#include <cstdint>
#include <sys/file.h>

static volatile sig_atomic_t stopFlag = 0;
// The Rust event loop and its callbacks run on one thread. Keep an internal
// failure distinct from SIGTERM/SIGINT for systemd Restart=on-failure.
static bool schedulerFailed = false;
static void stop(int) {
    stopFlag = 1;
}
static void finish(Store &db, const Row &r, const string &status, const string &text) {
    db.query("UPDATE jobs SET state=?,output=? WHERE id=? AND state='running'",
             {status, text, r.at("id")});
    if (!db.changed())
        return;
    db.log(r.at("sid"), status == "done" ? "result" : "error",
           "#" + r.at("id") + " " + clip(text, 1600));
    if (status == "done" && stol(r.at("period")) > 0)
        enqueue(db, r.at("sid"), r.at("kind"), r.at("text"), r.at("model"), stol(r.at("period")),
                stol(r.at("period")), "queued");
}
static string runLocal(Store &db, Row &r) {
    string kind = r["kind"], sid = r["sid"];
    if (kind == "reminder")
        return "提醒 · " + r["text"];
    if (kind == "status")
        return pack(metrics());
    if (kind == "inventory")
        return pack(arrayJson(files(sid)));
    if (kind == "export") {
        auto rows = db.query("SELECT * FROM events WHERE sid=? ORDER BY id DESC LIMIT 80", {sid});
        string text = "# MiniCPM Go\n\n";
        for (auto it = rows.rbegin(); it != rows.rend(); ++it)
            text += "**" + (*it)["kind"] + "**  " + (*it)["text"] + "\n\n";
        auto name = "session-" + sid + "-" + r["id"] + ".md";
        writeNew(filePath(sid, name), text);
        return "已导出 " + name;
    }
    throw invalid_argument("unknown local task");
}
static unique_ptr<Store> store;
static bool hasKey = false;
// The reactor and the queue run on one thread. Wake on an accepted change
// without making every timeline read poll SQLite again.
static bool queueDirty = false;
extern "C" bool go_take_wake() noexcept {
    bool pending = queueDirty;
    queueDirty = false;
    return pending;
}
extern "C" int go_run(uint16_t port);
extern "C" bool go_stopping() {
    return stopFlag != 0 || schedulerFailed;
}
extern "C" const char *go_api(const char *path, const char *body, bool admin) noexcept {
    static string response;
    try {
        auto j = own(cJSON_ParseWithOpts(body, nullptr, 1));
        check(cJSON_IsObject(j.get()), "需要 JSON 对象");
        if (admin && string(path) == "audio") {
            string id = to_string(number(j, "id", 0, 999999999));
            check(!store
                       ->query("SELECT id FROM jobs WHERE id=? AND model='VoxCPM2' AND state='done'",
                               {id})
                       .empty(),
                  "没有录音");
            response = "audio:" + id;
        } else {
            response = pack(action(*store, path, j, admin, hasKey));
            auto op = get(j, "op");
            if ((string(path) == "agent" && op != "log") ||
                (string(path) == "tasks" && op != "get" && op != "list" && !op.empty()))
                queueDirty = true;
        }
    } catch (const invalid_argument &e) {
        auto j = obj();
        add(j, "error", e.what());
        response = pack(j);
    } catch (...) {
        return R"({"error":"操作未完成，请检查文件及服务状态"})";
    }
    return response.c_str();
}
extern "C" bool go_running(int64_t id) noexcept {
    try {
        return !store->query("SELECT id FROM jobs WHERE id=? AND state='running'", {to_string(id)})
                    .empty();
    } catch (...) {
        schedulerFailed = true;
        return false;
    }
}
extern "C" int go_worker_lane(int64_t id) noexcept {
    try {
        auto jobs = store->query("SELECT kind,verify FROM jobs WHERE state='running' AND id=?",
                                 {to_string(id)});
        if (jobs.size() != 1)
            return -1;
        if (jobs[0]["kind"] == "terminal")
            return 1;
        return jobs[0]["verify"] == "4" || jobs[0]["verify"] == "5" ? 2 : 0;
    } catch (...) {
        return -1;
    }
}
extern "C" void go_reap(int64_t id) noexcept {
    try {
        store->failInterrupted(to_string(id), "推理超时或进程异常");
    } catch (...) {
        schedulerFailed = true;
    }
}
extern "C" int64_t go_tick(bool busy) noexcept {
    if (go_stopping())
        return 0;
    try {
        Store &db = *store;
        static mcg27::WorkerBudget budget;
        auto due = [&](bool localOnly) {
            return db.query(
                "SELECT * FROM jobs WHERE state='queued' AND due<=? AND (kind NOT IN ('chat','terminal') OR ?='yes') ORDER BY due,id LIMIT 6",
                {now(), localOnly ? "no" : "yes"});
        };
        auto rows = due(busy);
        if (!busy &&
            std::any_of(rows.begin(), rows.end(),
                        [](const Row &job) {
                            const auto &k = job.at("kind");
                            return k == "chat" || k == "terminal";
                        }) &&
            budget.defer()) {
            // A backlog of workers must not hide ready reminders and status jobs.
            rows = due(true);
        }
        for (auto &r : rows) {
            db.query("UPDATE jobs SET state='running' WHERE id=? AND state='queued'", {r["id"]});
            if (!db.changed())
                continue;
            if (r["kind"] == "chat" || r["kind"] == "terminal")
                return stoll(r["id"]);
            try {
                finish(db, r, "done", runLocal(db, r));
            } catch (const exception &) {
                finish(db, r, "failed", "任务未完成，请检查工作区");
            }
        }
    } catch (...) {
        schedulerFailed = true;
        cerr << "scheduler failed\n";
    }
    return 0;
}
int main(int argc, char **argv) {
    umask(0077);
    signal(SIGTERM, stop);
    signal(SIGINT, stop);
    try {
        // Acquire ownership before opening SQLite. A second process must
        // not run startup recovery against the first one's active jobs.
        const int owner = open(".", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
        if (owner < 0 || flock(owner, LOCK_EX | LOCK_NB)) {
            cerr << "workspace unavailable or already active\n";
            return 1;
        }
        store = make_unique<Store>();
        hasKey = !firstLine("map.key").empty();
        const int result = go_run(argc == 2 ? stoi(argv[1]) : 18766);
        if (schedulerFailed)
            return 1;
        // A normal service stop has already killed and joined its worker.
        if (stopFlag && result == 0)
            store->recoverRunning("服务停止，任务中断");
        return result;
    } catch (const exception &e) {
        cerr << e.what() << '\n';
        return 1;
    }
}
