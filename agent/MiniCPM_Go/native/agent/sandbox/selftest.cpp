// Linux: c++ -std=c++17 -Os -Wall -Wextra selftest.cpp -lcjson -o sandbox-test
// Execute as the ordinary Agent account. Windows tests only the arithmetic grammar.
#include "program.hpp"
#include <iostream>
#ifndef _WIN32
#include "tools.hpp"
#endif

namespace {
using std::string;
void expect(bool ok, const char *label) {
    if (!ok)
        throw std::runtime_error(label);
}
void arithmetic() {
    auto evaluate = [](const string &code) { return sandbox::detail::Program().evaluate(code); };
    expect(evaluate("s=0\nfor i in range(1,11):\n    if i%2==0: s+=i\nprint(s)") == "30", "even sum");
    expect(evaluate("s=0\nfor i in range(5,0,-1): s+=i\nprint(s)") == "15", "countdown");
    expect(evaluate("print(2**3**2)") == "512", "exponents associate right");
    expect(evaluate("print(-3**2+(-2)**3)") == "-17", "unary minus and exponent");
    expect(evaluate("print(2**-2)") == "0.25", "negative exponent");
    expect(evaluate("if 9%2==0:\n    print(0)\nelse:\n    print(1)") == "1", "else");
    expect(evaluate("print(1+2*3)\nprint((8-3)/2)\nprint(-5//2)\nprint(-5%2)") == "7\n2.5\n-3\n1",
           "operators");
    for (auto input : {"import os", "if 0: open(file)", "unknown", "s+=1", "1/0", "2**100",
                       "for i in range(0,9,0): print(i)", "while 1: print(1)",
                       "x=0\nfor i in range(999999): x+=1", "for i in range(5000): print(i)"}) {
        bool rejected = false;
        try {
            evaluate(input);
        } catch (const std::invalid_argument &) {
            rejected = true;
        }
        expect(rejected, "unsafe or unbounded expression accepted");
    }
}
#ifndef _WIN32
struct Fixture {
    char path[48] = "/tmp/minicpm-sandbox-XXXXXX";
    int fd = -1;
    Fixture() {
        expect(geteuid() != 0, "run as a non-root account");
        expect(::mkdtemp(path) != nullptr, "mkdtemp");
        fd = ::open(path, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW);
        expect(fd >= 0, "open temp directory");
    }
    ~Fixture() {
        for (auto name : {"sample.log", "report.txt", "script.py", "alias.txt", "link.txt", "pipe.txt"})
            ::unlinkat(fd, name, 0);
        ::close(fd);
        ::rmdir(path);
    }
    string call(const string &name, const char *args, bool success = true) const {
        sandbox::detail::JsonPtr input(cJSON_Parse(args), cJSON_Delete);
        expect(bool(input), "test fixture JSON");
        sandbox::detail::JsonPtr result(sandbox::run(fd, name, input.get()), cJSON_Delete);
        expect(bool(result), "no result");
        auto ok = cJSON_GetObjectItemCaseSensitive(result.get(), "ok");
        expect(success ? cJSON_IsTrue(ok) : cJSON_IsFalse(ok), "unexpected status");
        auto text = cJSON_GetObjectItemCaseSensitive(result.get(), success ? "text" : "error");
        expect(cJSON_IsString(text), "missing text or error");
        return text->valuestring;
    }
};
void integration() {
    Fixture t;
    t.call("files", R"({"op":"create","name":"sample.log","text":"ok\nERROR first\nok\nERROR last"})");
    t.call("files", R"({"op":"create","name":"sample.log","text":"bad"})", false);
    expect(t.call("exec", R"({"command":"tail -n 3 sample.log | grep ERROR | wc -l"})") == "2",
           "log pipeline");
    expect(t.call("exec", R"({"command":"grep -n ERROR sample.log | head -n 1"})") == "2:ERROR first",
           "grep");
    t.call("files", R"({"op":"create","name":"report.txt","text":"hello"})");
    t.call("files", R"({"op":"append","name":"report.txt","text":"world"})");
    expect(t.call("exec", R"({"command":"wc -c report.txt"})") == "11", "append");
    t.call("files", R"({"op":"replace","name":"report.txt","original":"bad","text":"bad"})", false);
    t.call("files", R"({"op":"replace","name":"report.txt","original":"hello\nworld","text":"done"})");
    expect(t.call("files", R"({"op":"read","name":"report.txt"})") == "done", "replace");
    expect(::symlinkat("report.txt", t.fd, "link.txt") == 0, "symlink fixture");
    t.call("files", R"({"op":"read","name":"link.txt"})", false);
    t.call("files", R"({"op":"append","name":"link.txt","text":"no"})", false);
    expect(::linkat(t.fd, "report.txt", t.fd, "alias.txt", 0) == 0, "hard link fixture");
    t.call("exec", R"({"command":"cat report.txt"})", false);
    t.call("files", R"({"op":"append","name":"alias.txt","text":"no"})", false);
    expect(::mkfifoat(t.fd, "pipe.txt", 0600) == 0, "fifo fixture");
    t.call("exec", R"({"command":"cat pipe.txt"})", false);
    expect(t.call("files", R"({"op":"list"})") == "sample.log\n", "regular files only");
    for (auto request : {R"({"command":"cat ../sample.log"})", R"({"command":"ls /"})",
                         R"({"command":"uname; date"})", R"({"command":"date | sh"})",
                         R"({"command":"uname","command":"date"})", R"({"command":"ls","bad":"x"})"})
        t.call("exec", request, false);
    t.call("files", R"json({"op":"create","name":"script.py","text":"a=6*7\nprint(a+2)"})json");
    expect(t.call("code", R"({"name":"script.py"})") == "44", "file program");
    expect(t.call("code", R"({"code":"7*8"})") == "56", "inline program");
    for (auto request :
         {R"({"command":"uname -a"})", R"({"command":"date -u"})", R"({"command":"free -m"})",
          R"({"command":"df -h"})", R"({"command":"uptime"})"})
        expect(!t.call("exec", request).empty(), "empty status");
}
#endif
} // namespace
int main() {
    try {
        arithmetic();
        std::cout << "arithmetic ok\n";
#ifndef _WIN32
        integration();
        std::cout << "workspace, status and pipelines ok\n";
#endif
    } catch (const std::exception &e) {
        std::cerr << e.what() << "\n";
        return 1;
    }
    return 0;
}
