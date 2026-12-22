// Read-only preflight, uses the actual worker parser. Never print job data.
#include "../native/agent/runtime/recover.hpp"
#include <sqlite3.h>
#include <unistd.h>
#include <vector>
#include <map>
using namespace std;
namespace rec = native_agent::checkpoint51::recovery;
struct ReadOnly {
    sqlite3 *db = nullptr;
    ~ReadOnly() {
        sqlite3_close(db);
    }
    vector<map<string, string>> query(const string &sql, const vector<string> &args = {}) {
        sqlite3_stmt *s = nullptr;
        if (sqlite3_prepare_v2(db, sql.c_str(), -1, &s, nullptr) != SQLITE_OK)
            throw 1;
        unique_ptr<sqlite3_stmt, decltype(&sqlite3_finalize)> keep(s, sqlite3_finalize);
        int i = 0;
        for (auto &a : args)
            if (sqlite3_bind_text(s, ++i, a.c_str(), -1, SQLITE_TRANSIENT) != SQLITE_OK)
                throw 2;
        vector<map<string, string>> out;
        int rc;
        while ((rc = sqlite3_step(s)) == SQLITE_ROW) {
            out.emplace_back();
            for (int k = 0; k < sqlite3_column_count(s); ++k) {
                const char *v = reinterpret_cast<const char *>(sqlite3_column_text(s, k));
                out.back()[sqlite3_column_name(s, k)] = v ? string(v, sqlite3_column_bytes(s, k)) : "";
            }
        }
        if (rc != SQLITE_DONE)
            throw 3;
        return out;
    }
};
int main() {
    if (geteuid() == 0)
        return 2;
    try {
        ReadOnly db;
        if (sqlite3_open_v2("go.db", &db.db, SQLITE_OPEN_READONLY, nullptr) != SQLITE_OK)
            return 3;
        db.query("BEGIN");
        auto rows = db.query(
            "SELECT j.id,j.sid,j.kind,j.verify,j.state,j.text,r.cursor,r.rounds,r.question,r.answer,r.context FROM jobs j LEFT JOIN agent_resume r ON r.job=j.id AND r.sid=j.sid WHERE j.verify IN (4,5) AND j.state IN ('paused','queued','running')");
        for (auto &r : rows) {
            if (r.at("kind") != "chat" || r.at("verify") != "4" || r.at("state") != "paused" ||
                r.at("text").find("agent-goal ") != 0 || stoi(r.at("rounds")) >= 32)
                return 4;
            auto f = rec::json(r.at("context"));
            if (rec::inspect(db, f.get(), r.at("id"), r.at("sid"), r.at("text"), r.at("cursor"),
                             r.at("question"), r.at("answer")) != rec::Status::waiting)
                return 5;
        }
        printf("validated %zu waiting checkpoints\n", rows.size());
        return 0;
    } catch (...) {
        return 6;
    }
}
