#pragma once
#include "../runtime/run.hpp"
#include "../runtime/loop.hpp"
#include "../verification/command.hpp"
#include <sys/socket.h>
#include <sys/un.h>

// One supervised Bash process per invocation. Only this turn's text files
// survive between invocations. No session directory or host fd enters Bash.
namespace native_agent {
namespace terminal {
struct Workspace {
    Json files = obj();
    bool pending = false;
    static void validate(const cJSON *tree) {
        check(cJSON_IsObject(tree), "工作区损坏");
        int count = 0;
        size_t size = 0;
        for (auto *p = tree->child; p; p = p->next) {
            check(p->string && sandbox::detail::validName(p->string, true) && cJSON_IsString(p) &&
                      p->valuestring && cJSON_GetObjectItemCaseSensitive(tree, p->string) == p,
                  "文件名无效");
            size_t n = strlen(p->valuestring);
            check(n <= 48000 && (size += n) <= 96 * 1024 && ++count <= 48 &&
                      sandbox::detail::utf8(p->valuestring),
                  "本轮工作文件过大");
        }
    }
    static Json rpc(const string &req) {
        check(req.size() < 128 * 1024, "本次终端输入过大");
        const int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
        check(fd >= 0, "无法连接本地终端");
        struct Guard {
            int fd;
            ~Guard() {
                close(fd);
            }
        } guard{fd};
        sockaddr_un addr{};
        addr.sun_family = AF_UNIX;
        strcpy(addr.sun_path, "/run/minicpm-shell.sock");
        timeval t{14, 0};
        setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &t, sizeof t);
        setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &t, sizeof t);
        struct stat st{};
        check(!lstat(addr.sun_path, &st) && S_ISSOCK(st.st_mode) && st.st_uid == 0 &&
                  !(st.st_mode & 0007) &&
                  connect(fd, reinterpret_cast<sockaddr *>(&addr), sizeof addr) == 0,
              "隔离终端未就绪");
        for (size_t n = 0; n < req.size();) {
            auto sent = send(fd, req.data() + n, req.size() - n, MSG_NOSIGNAL);
            if (sent < 0 && errno == EINTR)
                continue;
            if (sent <= 0)
                throw runtime_error("terminal send");
            n += size_t(sent);
        }
        shutdown(fd, SHUT_WR);
        string out;
        char buf[4096];
        while (out.size() < 1024 * 1024) {
            auto got = read(fd, buf, sizeof buf);
            if (got < 0 && errno == EINTR)
                continue;
            if (got <= 0)
                break;
            out.append(buf, got);
            if (out.back() == '\n')
                break;
        }
        if (out.empty() || out.size() >= 1024 * 1024)
            throw runtime_error("terminal unavailable");
        return parse(out);
    }
    string accept(Json response) {
        auto error = get(response, "error");
        check(error.empty(), "终端拒绝执行 " + clip(error, 120));
        auto actual = own(cJSON_DetachItemFromObjectCaseSensitive(response.get(), "files"));
        validate(actual.get());
        auto field = [&](const char *name) {
            return cJSON_GetObjectItemCaseSensitive(response.get(), name);
        };
        check(cJSON_IsNumber(field("exit_code")) && cJSON_IsString(field("stdout")) &&
                  cJSON_IsString(field("stderr")) && cJSON_IsBool(field("timed_out")) &&
                  cJSON_IsBool(field("truncated")),
              "终端回执不完整");
        check(field("exit_code")->valuedouble == field("exit_code")->valueint, "终端退出码不完整");
        for (const char *stream : {"stdout", "stderr"}) {
            auto text = get(response, stream);
            if (text.size() > 3200) {
                cJSON_ReplaceItemInObjectCaseSensitive(response.get(), "truncated", cJSON_CreateTrue());
                string part = clip(text, 3200) + "\n[输出过长，可用 head 或 tail 分段读取]";
                cJSON_ReplaceItemInObjectCaseSensitive(response.get(), stream,
                                                       cJSON_CreateString(part.c_str()));
            }
        }
        // The model and the verifier must agree even when JSON escaping
        // alone would exhaust the outer tool-message budget.
        auto out = pack(response);
        if (out.size() > goagent::loop_detail::max_feedback) {
            cJSON_ReplaceItemInObjectCaseSensitive(response.get(), "truncated", cJSON_CreateTrue());
            out = pack(response);
        }
        pending = !runtime64::confirmedCommand(response.get());
        files = move(actual);
        return out;
    }
    template <auto Transport = rpc> string run(const string &command) {
        check(!trim(command).empty() && command.size() <= 8192, "命令不能为空或超过 8 KiB");
        auto request = obj();
        add(request, "command", command);
        validate(files.get());
        add(request, "files", own(cJSON_Duplicate(files.get(), 1)));
        return accept(Transport(pack(request) + "\n"));
    }
    template <auto Transport = rpc> string write(const string &name, const string &body) {
        check(sandbox::detail::validName(name, true) &&
                  name.find_first_not_of(
                      "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-") ==
                      string::npos,
              "文件名受保护或格式无效，请使用带扩展名的普通文件名，不要替换用户指定的文件名");
        check(!body.empty() && body.size() <= 48000 && sandbox::detail::utf8(body),
              "文件内容应为 1 到 48000 字节的 UTF-8 正文");
        auto prior = own(cJSON_Duplicate(files.get(), 1));
        if (!prior)
            throw bad_alloc();
        try {
            cJSON_DeleteItemFromObjectCaseSensitive(files.get(), name.c_str());
            add(files, name.c_str(), body);
            auto result = run<Transport>("wc -c < " + name);
            check(!pending && trim(get(parse(result), "stdout")) == to_string(body.size()) &&
                      str(files.get(), name.c_str()) == body,
                  "文件回读不一致");
        } catch (...) {
            files = move(prior);
            pending = true;
            throw;
        }
        return name + " 写入并核对 " + to_string(body.size()) + " 字节";
    }
};
} // namespace terminal
} // namespace native_agent
