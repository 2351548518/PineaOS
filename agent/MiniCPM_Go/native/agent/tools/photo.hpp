#pragma once
#include "../../store.hpp"
#include "../verification/evidence.hpp"
#include <functional>
#include <thread>
#include <iomanip>
#include <sstream>
#include <sys/random.h>

// One transport for model-initiated operations, local receipt checks and
// user-initiated viewing.  No user paths or model-supplied IDs are accepted.
namespace native_agent {
namespace window63 {
inline string nonce() {
    uint64_t id{};
    check(getrandom(&id, sizeof id, 0) == sizeof id, "没有获得窗口请求编号");
    ostringstream os;
    os << hex << setw(16) << setfill('0') << id;
    return os.str();
}
inline double uptime() {
    return chrono::duration<double>(chrono::steady_clock::now().time_since_epoch()).count();
}
inline string receipt() {
    int fd = open("/run/minicpm-go-screen49/result", O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    if (fd < 0)
        return "";
    struct stat s{};
    char data[4096];
    bool ok = fstat(fd, &s) == 0 && s.st_uid == 0 && S_ISREG(s.st_mode) && !(s.st_mode & 0022) &&
              s.st_size > 0 && s.st_size < 4096;
    auto size = ok ? read(fd, data, sizeof data) : -1;
    close(fd);
    return ok && size == s.st_size ? string(data, size) : "";
}
struct Request {
    string path;
    dev_t device;
    ino_t inode;
    Request(const string &name, const string &raw) : path(name) {
        const string tmp = path + "-" + nonce();
        int fd = open(tmp.c_str(), O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0600);
        check(fd >= 0, "创建窗口请求失败");
        struct stat s{};
        bool ok = write(fd, raw.data(), raw.size()) == ssize_t(raw.size()) && !fstat(fd, &s);
        close(fd);
        if (!ok || renameat2(AT_FDCWD, tmp.c_str(), AT_FDCWD, path.c_str(), RENAME_NOREPLACE)) {
            unlink(tmp.c_str());
            throw invalid_argument("已有前台请求，未覆盖");
        }
        device = s.st_dev;
        inode = s.st_ino;
    }
    Request(const Request &) = delete;
    ~Request() {
        struct stat s{};
        if (!lstat(path.c_str(), &s) && s.st_dev == device && s.st_ino == inode)
            unlink(path.c_str());
    }
};
inline void origin(Json &body, const string &run) {
#ifndef PINEA_QA53
    if (!run.empty()) {
        check(evidence63::key(run), "无效前台请求");
        add(body, "origin", "go");
        add(body, "run", run);
    }
#else
    (void)body;
    (void)run;
#endif
}
struct Reply {
    string status, value;
};
inline Reply exchange63(const string &op, const string &tag, const string &owner, const string &run,
                        const string &app, const string &node, long rev,
                        const function<void()> &verify) {
    auto body = obj();
    add(body, "op", op);
    add(body, "tag", tag);
    add(body, "owner", owner);
    add(body, "app", app);
    add(body, "node", node);
    origin(body, run);
    cJSON_AddNumberToObject(body.get(), "rev", rev);
    verify();
    const double start = uptime();
    cJSON_AddNumberToObject(body.get(), "start", start);
#ifdef PINEA_QA53
    check(op != "screenshot" && op != "shutter" && op != "open_photo", "验收禁止上传图像或拍摄");
    Request packet("/var/lib/minicpm-go/desktop.request", pack(body));
#else
    Request packet("desktop.request", pack(body));
#endif
    const double timeout = op == "check_photo" ? 1.2 : op == "shutter" || op == "open_photo" ? 12. : 9.;
    while (uptime() - start < timeout) {
        verify();
        auto raw = receipt();
        if (!raw.empty()) {
            auto response = own(cJSON_ParseWithOpts(raw.c_str(), nullptr, 1));
            if (response && get(response, "tag") == tag) {
                auto status = get(response, "status");
                if (status != "done" && status != "active")
                    return {status, ""};
                if (status == "done") {
                    auto facts = cJSON_GetObjectItemCaseSensitive(response.get(), "facts");
                    auto value = cJSON_GetArrayItem(facts, 0);
                    check(cJSON_IsArray(facts) && cJSON_GetArraySize(facts) == 1 &&
                              cJSON_IsString(value),
                          "缺少当前窗口回执");
                    return {status, value->valuestring};
                }
            }
        }
        this_thread::sleep_for(chrono::milliseconds(54));
    }
    return {"timeout", ""};
}
inline bool fetch(evidence63::Photo &item, bool display, const string &run,
                  const function<void()> &verify) {
    check(evidence63::key(item.token), "无效的照片凭证");
    auto tag = nonce();
    const auto reply = exchange63(display ? "open_photo" : "check_photo", tag, tag, display ? run : "",
                                  "photos", item.token, 0, verify);
    if (reply.status != "done")
        return false;
    auto data = own(cJSON_ParseWithOpts(reply.value.c_str(), nullptr, 1));
    return data && number(data, "rev", 0, 999) > 0 && item.accept(data.get(), "photos", display);
}
} // namespace window63

inline bool check_photo63(const string &token) {
    evidence63::Photo item;
    item.begin(token);
    return window63::fetch(item, false, "", [] {}) && item.indexed;
}
inline bool open_photo63(const string &token) {
    evidence63::Photo item;
    item.begin(token);
    return window63::fetch(item, true, window63::nonce(), [] {});
}
} // namespace native_agent
