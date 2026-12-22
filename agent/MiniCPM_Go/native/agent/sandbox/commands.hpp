#pragma once
#include "workspace.hpp"
#include <ctime>
#include <fstream>
#include <sys/statvfs.h>
#include <sys/sysinfo.h>
#include <sys/utsname.h>

namespace sandbox {
namespace detail {
inline string listing(const vector<Entry> &items, bool sizes) {
    string out;
    for (const auto &item : items)
        out += (sizes ? std::to_string(item.size) + "\t" : "") + item.name + "\n";
    return out;
}
inline string status(const Workspace &ws, const string &op, const string &option) {
    auto only = [&](std::initializer_list<string> allowed) {
        require(option.empty() || std::find(allowed.begin(), allowed.end(), option) != allowed.end(),
                "不支持此参数");
    };
    if (op == "ls") {
        only({"-la", "-al", "-a", "-l"});
        return listing(ws.list(), option.find('l') != string::npos);
    }
    if (op == "pwd") {
        only({});
        return "/workspace\n";
    } // virtual root
    if (op == "uname") {
        only({"-s", "-r", "-m", "-a", "-n"});
        struct utsname host{};
        require(!::uname(&host), "无法读取系统版本");
        if (option == "-a")
            return string(host.sysname) + " " + host.nodename + " " + host.release + " " +
                   host.version + " " + host.machine + "\n";
        return string(option == "-r"   ? host.release
                      : option == "-m" ? host.machine
                      : option == "-n" ? host.nodename
                                       : host.sysname) +
               "\n";
    }
    if (op == "date") {
        only({"-u"});
        auto now = std::time(nullptr);
        struct tm calendar{};
        char out[80];
        require((option.empty() ? ::localtime_r(&now, &calendar) : ::gmtime_r(&now, &calendar)) &&
                    std::strftime(out, sizeof(out), "%Y-%m-%d %H:%M:%S %z\n", &calendar),
                "无法读取时间");
        return out;
    }
    if (op == "uptime") {
        only({"-p"});
        struct sysinfo info{};
        require(!::sysinfo(&info), "无法读取开机时间");
        return "up " + std::to_string(info.uptime / 86400) + "d " +
               std::to_string(info.uptime / 3600 % 24) + "h " + std::to_string(info.uptime / 60 % 60) +
               "m " + std::to_string(info.uptime % 60) + "s\n";
    }
    require(op == "df" || op == "free",
            "不支持命令，请使用 uname、date、uptime、free、df 或工作区文本命令");
    only({"-h", "-m", "-k"});
    auto size = [&](unsigned long long kb) {
        if (option == "-h")
            return std::to_string(kb / 1024) + "MiB";
        return std::to_string(option == "-m" ? kb / 1024 : kb);
    };
    string unit = option == "-h" ? "" : option == "-m" ? " (MiB)" : " (KiB)";
    if (op == "df") {
        struct statvfs info{};
        require(!::fstatvfs(ws.dir(), &info), "无法读取存储状态");
        auto scale = static_cast<unsigned long long>(info.f_frsize);
        return "Filesystem Total Available" + unit + "\n/workspace " +
               size(info.f_blocks * scale / 1024) + " " + size(info.f_bavail * scale / 1024) + "\n";
    }
    std::ifstream mem("/proc/meminfo");
    string line, name;
    std::map<string, unsigned long long> values;
    while (std::getline(mem, line)) {
        std::istringstream fields(line);
        unsigned long long value;
        if (fields >> name >> value)
            values[name] = value;
    }
    require(values.count("MemTotal:") && values.count("MemAvailable:") && values.count("MemFree:"),
            "无法读取内存状态");
    return "Memory Total Free Available" + unit + "\nMem: " + size(values["MemTotal:"]) + " " +
           size(values["MemFree:"]) + " " + size(values["MemAvailable:"]) + "\n";
}
inline string filter(const string &op, const vector<string> &args, const string &data) {
    string first = args.empty() ? "" : args.front();
    if (op == "wc") {
        require(args.size() <= 1, "wc 只接受一个计数项");
        size_t lines = 0, words = 0, chars = 0;
        bool space = true;
        for (unsigned char c : data) {
            lines += c == '\n';
            chars += (c & 192) != 128;
            const bool blank = c == ' ' || c == '\t' || c == '\n' || c == '\r';
            if (space && !blank)
                ++words;
            space = blank;
        }
        if (args.empty())
            return std::to_string(lines) + " " + std::to_string(words) + " " +
                   std::to_string(data.size()) + "\n";
        require(first == "-l" || first == "-w" || first == "-c" || first == "-m", "不支持此计数项");
        return std::to_string(first == "-l"   ? lines
                              : first == "-w" ? words
                              : first == "-c" ? data.size()
                                              : chars) +
               "\n";
    }
    if (op == "grep") {
        require((args.size() == 1 || (args.size() == 2 && (first == "-n" || first == "-i"))) &&
                    !args.back().empty() && args.back().front() != '-' && args.back().size() <= 96,
                "grep 需要一个普通关键词，可选 -n 或 -i");
        string needle = first == "-i" ? lower(args.back()) : args.back();
        string out;
        std::istringstream input(data);
        size_t number = 0;
        for (string line; std::getline(input, line);) {
            ++number;
            if ((first == "-i" ? lower(line) : line).find(needle) == string::npos)
                continue;
            if (first == "-n")
                out += std::to_string(number) + ":";
            out += line + "\n";
            require(out.size() <= fileLimit, "筛选结果过长");
        }
        return out;
    }
    require(op == "head" || op == "tail", "不支持此管线");
    size_t count = 10;
    if (!args.empty()) {
        require(args.size() == 2 && first == "-n" && args[1].size() <= 3 &&
                    args[1].find_first_not_of("0123456789") == string::npos,
                "示例为 head -n 5");
        count = std::stoul(args[1]);
        require(count >= 1 && count <= 200, "行数须在 1 到 200 之间");
    }
    if (data.empty())
        return {};
    if (op == "head") {
        for (size_t i = 0; i < data.size(); ++i)
            if (data[i] == '\n' && !--count)
                return data.substr(0, i + 1);
    } else {
        for (size_t i = data.size() - (data.back() == '\n'); i > 0; --i)
            if (data[i - 1] == '\n' && !--count)
                return data.substr(i);
    }
    return data;
}
inline string pipeline(const Workspace &ws, const string &command) {
    require(!command.empty() && command.size() <= 512 && utf8(command), "命令无效");
    for (unsigned char c : command)
        require(c >= 128 || (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') ||
                    (c >= '0' && c <= '9') || c == ' ' || c == '|' || c == '_' || c == '-' ||
                    c == '.' || c == ':',
                "不支持脚本、路径或重定向");
    size_t start = 0;
    string data;
    for (int stage = 0;; ++stage) {
        auto sep = command.find('|', start);
        std::istringstream in(command.substr(start, sep - start));
        string op;
        require(stage < 5 && bool(in >> op), "管线只允许 1 到 5 段");
        vector<string> args;
        for (string word; in >> word;)
            args.push_back(word);
        if (op == "wc" || op == "grep" || op == "head" || op == "tail" || op == "cat") {
            if (!stage) {
                require(!args.empty(), "请指定文件名");
                data = ws.read(args.back());
                args.pop_back();
            }
            if (op == "cat")
                require(!stage && args.empty(), "cat 只支持一个文件");
            else
                data = filter(op, args, data);
        } else {
            require(!stage && args.size() <= 1, "状态命令只可放在管线首段");
            data = status(ws, op, args.empty() ? "" : args.front());
        }
        require(data.size() <= fileLimit && utf8(data), "输出无效或过长");
        if (sep == string::npos)
            break;
        start = sep + 1;
    }
    if (!data.empty() && data.back() == '\n')
        data.pop_back();
    return data;
}
} // namespace detail
} // namespace sandbox
