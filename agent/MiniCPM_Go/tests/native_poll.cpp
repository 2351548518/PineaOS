// Exercise the same actions as the service, in a private disposable database.
#include "../native/actions.hpp"
#include <cassert>
#include <cstdlib>
using namespace std::chrono;

static void exercise() {
    Store db;
    const string large = string(8192, 'x') + "继续任务 80 回答";
    db.query("BEGIN");
    for (int i = 1; i <= 80; ++i)
        db.query("INSERT INTO jobs (id,sid,kind,text,state,output,verify) VALUES(?,1,'chat',?,?,?,4)",
                 {to_string(i), "agent-goal " + string(180, 'b'),
                  i == 80  ? "paused"
                  : i < 11 ? "queued"
                           : "done",
                  large});
    for (int i = 0; i < 18; ++i)
        db.log("1", "user", string(1500, 'm'));
    db.query("INSERT INTO sessions VALUES(2,'other',0,0)");
    db.query(
        "INSERT INTO jobs (sid,kind,text,state,output,verify) VALUES(2,'chat','other','running','secret',4)");
    db.query("COMMIT");

    auto full = obj(), preview = obj(), probe = obj(), detail = obj();
    add(preview, "summary", "yes");
    add(probe, "op", "probe");
    add(detail, "op", "get");
    add(detail, "id", "80");
    auto bench = [&](string route, const Json &params) {
        vector<long> samples;
        size_t size = 0;
        for (int i = 0; i < 21; i++) {
            auto start = steady_clock::now();
            auto data = pack(action(db, route, params, true, true));
            samples.push_back(duration_cast<microseconds>(steady_clock::now() - start).count());
            size = data.size();
            assert(data.find("secret") == string::npos);
        }
        sort(samples.begin(), samples.end());
        cout << route << " " << pack(params) << " " << size << " bytes p50 " << samples[10] << " us\n";
        return size;
    };
    auto a = bench("timeline", full), b = bench("timeline", preview), c = bench("timeline", probe);
    assert(b < a && c < 100 && c * 100 < a);
    a = bench("tasks", full);
    b = bench("tasks", preview);
    assert(b * 10 < a);
    auto list = action(db, "tasks", preview, true, true);
    auto items = cJSON_GetObjectItem(list.get(), "jobs");
    assert(cJSON_GetArraySize(items) == 80);
    assert(pack(list).find("继续任务") != string::npos);
    assert(get(action(db, "tasks", detail, true, true), "output") == large);
    auto remote = action(db, "tasks", preview, false, true);
    assert(cJSON_GetArraySize(cJSON_GetObjectItem(remote.get(), "jobs")) == 8);
    assert(pack(remote).find("xxxxx") == string::npos);
    db.query(
        "WITH RECURSIVE n(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM n WHERE i<1920) "
        "INSERT INTO jobs(sid,state,text,output) SELECT 1,'done','test',hex(zeroblob(256)) FROM n");
    auto indexed = pack(action(db, "tasks", preview, true, true));
    db.query("DROP INDEX jobs_by_session_priority");
    assert(pack(action(db, "tasks", preview, true, true)) == indexed);
    cout << "2000 jobs without index ";
    bench("tasks", preview);
    db.indexJobs();
    cout << "2000 jobs indexed ";
    bench("tasks", preview);
    assert(pack(action(db, "tasks", preview, true, true)) == indexed);
    auto current = pack(action(db, "timeline", probe, true, false));
    assert(current.find("\"id\":\"1\"") != string::npos &&
           current.find("\"key\":\"no\"") != string::npos);
    db.query("UPDATE sessions SET active=(id=2)");
    assert(pack(action(db, "timeline", probe, true, true)).find("\"id\":\"2\"") != string::npos);
    bool gone = false;
    try {
        action(db, "tasks", detail, true, true);
    } catch (const invalid_argument &) {
        gone = true;
    }
    assert(gone);
}
int main() {
    char dir[] = "/tmp/poll62-XXXXXX";
    if (!mkdtemp(dir) || chdir(dir))
        return 1;
    exercise();
    if (chdir("/"))
        return 1;
    fs::remove_all(dir);
}
