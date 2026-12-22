#pragma once
#include "../runtime/run.hpp"
#include "photo.hpp"
#include <sys/random.h>
#include <iomanip>
namespace native_agent {
namespace foreground {
struct Branch {
    string condition, yes, no;
};
inline vector<string> actions(const string &request) {
    static const map<string, string> lang{
        {"设置", "settings"},      {"打开设置", "settings"}, {"读取亮度", "read"},
        {"读屏", "read"},          {"回桌面", "home"},       {"桌面", "home"},
        {"打开跑分", "benchmark"}, {"跑分", "benchmark"},    {"切换模式", "mode"},
        {"摸宠物", "pet"},         {"宠物", "pet"}};
    vector<string> out;
    string last;
    for (size_t i = 0; i <= request.size();) {
        auto next = request.find_first_of("/,", i);
        auto name = trim(request.substr(i, next - i));
        if (lang.count(name))
            name = lang.at(name);
        check(name != last &&
                  (name == "settings" || name == "home" || name == "benchmark" ||
                   (name == "pet" && last == "home") || (name == "mode" && last == "benchmark") ||
                   (name == "read" && (last == "settings" || last == "home"))),
              "无效屏幕操作或顺序");
        check(last != "benchmark" || name == "mode", "跑分只支持查看并切换模式");
        out.push_back(name);
        last = name;
        if (next == string::npos)
            break;
        i = next + 1;
    }
    check(out.size() >= 2 && out.size() <= 8 &&
              (last == "home" || last == "pet" || (last == "read" && out[out.size() - 2] == "home")),
          "每次屏幕操作需要 2 至 8 步，最后回桌面");
    return out;
}
inline double numeric(const string &value) {
    string s = trim(value);
    check(!s.empty() && s.size() <= 48 && s.find_first_not_of("+-0123456789.") == string::npos,
          "条件需要纯数字，请先核对执行结果");
    char *end = nullptr;
    errno = 0;
    double n = strtod(s.c_str(), &end);
    check(!errno && end == s.c_str() + s.size() && isfinite(n) && abs(n) < 1e15, "条件数值越界");
    return n;
}
inline bool compare(const string &expr, const string &prev) {
    string op, right, extra;
    istringstream in(expr);
    check((in >> op >> right) && !(in >> extra), "条件用法为 若 >= 10 则 操作 否则 操作");
    auto a = numeric(prev), b = numeric(right);
    if (op == ">=")
        return a >= b;
    if (op == "<=")
        return a <= b;
    if (op == ">")
        return a > b;
    if (op == "<")
        return a < b;
    if (op == "==")
        return a == b;
    if (op == "!=")
        return a != b;
    throw invalid_argument("不支持该比较符");
}
inline Branch branch(const string &expr) {
    string split = " 则 ", alt = " 否则 ";
    auto a = expr.find(split), b = expr.find(alt);
    check(a != string::npos && b != string::npos && a + split.size() < b, "请给出完整的两条分支");
    Branch out{expr.substr(0, a), expr.substr(a + split.size(), b - a - split.size()),
               expr.substr(b + alt.size())};
    compare(out.condition, "0");
    actions(out.yes);
    actions(out.no);
    return out;
}
using window63::receipt;
using window63::uptime;
inline string run(Job &j, int seq, const string &plan, const string &runId = "") {
    auto steps = actions(plan);
    const auto tag = window63::nonce();
    auto obj1 = obj();
    add(obj1, "tag", tag);
    window63::origin(obj1, runId);
    double started = uptime();
    cJSON_AddNumberToObject(obj1.get(), "start", started);
    auto arr = cJSON_AddArrayToObject(obj1.get(), "steps");
    for (auto &step : steps)
        cJSON_AddItemToArray(arr, cJSON_CreateString(step.c_str()));
    string text = pack(obj1);
    // Runtime owns a single worker. Never dispatch a second time after publication.
    j.verify();
    window63::Request packet("desktop.request", text);
    string previous;
    int count = 0, last = 0;
    bool seen = false;
    while (uptime() - started < (seen ? 36 : 8)) {
        j.verify();
        string raw = receipt();
        if (!raw.empty() && raw != previous) {
            previous = raw;
            auto r = parse(raw);
            if (get(r, "tag") != tag)
                continue;
            seen = true;
            auto done = cJSON_GetObjectItemCaseSensitive(r.get(), "done");
            int n = cJSON_GetArraySize(done);
            check(cJSON_IsArray(done) && n >= count && n <= int(steps.size()) &&
                      number(r, "total", 0, 8) == long(steps.size()),
                  "屏幕回执不匹配");
            for (int i = 0; i < n; i++) {
                auto row = cJSON_GetArrayItem(done, i);
                auto action = cJSON_GetArrayItem(row, 0), ms = cJSON_GetArrayItem(row, 1);
                check(cJSON_IsString(action) && steps[i] == action->valuestring && cJSON_IsNumber(ms) &&
                          ms->valueint >= 0 && ms->valueint <= 36000,
                      "页面回执顺序有误");
                if (i < count)
                    continue;
                check(ms->valueint >= last, "页面回执时间倒退");
                Tx tx(j.db);
                j.journal(seq, 2 + i, "ui." + steps[i], "running", 0);
                j.journal(seq, 2 + i, "ui." + steps[i], "done", ms->valueint - last);
                tx.commit();
                last = ms->valueint;
                count++;
            }
            string status = get(r, "status");
            if (status == "done") {
                check(count == int(steps.size()), "页面步骤未全部确认");
                string summary = plan;
                auto facts = cJSON_GetObjectItemCaseSensitive(r.get(), "facts");
                if (cJSON_IsArray(facts))
                    for (auto p = facts->child; p; p = p->next)
                        if (cJSON_IsString(p))
                            summary += " · " + clip(p->valuestring, 120);
                return summary;
            }
            check(status == "active", "屏幕操作中止 " + clip(status, 45) + "，未重试");
        }
        this_thread::sleep_for(chrono::milliseconds(90));
    }
    throw invalid_argument("未及时收到桌面回执。请让桌面保持空闲，不会自动重放");
}
} // namespace foreground
} // namespace native_agent
