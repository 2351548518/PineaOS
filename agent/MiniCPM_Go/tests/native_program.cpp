// Offline. No shell execution, device, files or MAP access.
// g++ -std=c++17 -Wall -Wextra -pedantic tests/native_program.cpp -lcjson -o /tmp/test-program53
#include "../native/agent/tools/program_tools.hpp"
#include <iostream>
#include <memory>

int main() {
    using native_agent::program53::executed;
    std::unique_ptr<cJSON, decltype(&cJSON_Delete)> files(cJSON_CreateObject(), cJSON_Delete);
    if (!files || !cJSON_AddStringToObject(files.get(), "calc.py", "# test\nprint(3*7)") ||
        !cJSON_AddStringToObject(files.get(), "other.py", "print(5)") ||
        !cJSON_AddStringToObject(files.get(), "nothing.py", " \n# only a comment\n   ") ||
        !cJSON_AddStringToObject(files.get(), "data.txt", "21"))
        return 2;
    int count = 0, failures = 0;
    auto test = [&](bool expected, const char *goal, const char *command, const char *script = "") {
        ++count;
        if (executed(goal, command, script, files.get()) != expected) {
            std::cerr << "failed case " << count << " " << command << "\n";
            ++failures;
        }
    };
    const char *goal = "写一个程序，保存到 calc.py，用终端运行这个文件，按结果打开设置";
    for (auto cmd :
         {"python3 calc.py", "python ./calc.py 7", "/usr/bin/python3.10 -IBu '/work/calc.py'",
          "  python3 -- \"calc.py\"\n", "python3 -u calc.py > out.txt && cat out.txt",
          "python3 calc.py 2>&1", "python3 calc.py < data.txt", "python3 calc.py&&wc -l data.txt"})
        test(true, goal, cmd, "calc.py");
    for (auto cmd : {"echo python3 calc.py",
                     "echo 'python calc.py'",
                     "printf '%s' 'python3 calc.py'",
                     "true # python3 calc.py",
                     "cat calc.py",
                     "ls",
                     "false || python3 calc.py",
                     "exit 0 && python3 calc.py",
                     "true || python3 calc.py",
                     "if false; then python3 calc.py; fi",
                     "python3 calc.py | cat",
                     "python3 calc.py || true",
                     "python3 calc.py; true",
                     "python3 calc.py && cat data.txt || true",
                     "python3 calc.py &",
                     "python3 -V calc.py",
                     "python3 --help calc.py",
                     "python3 -i calc.py",
                     "python3 -m calc.py",
                     "python3 -c \"print('python calc.py')\"",
                     "python3 other.py calc.py",
                     "python3 calc.py.bak",
                     "echo calc.py && python3 other.py",
                     "python3 ../calc.py",
                     "python3 /tmp/calc.py",
                     "python3 \"$file\"",
                     "python3 $(echo calc.py)",
                     "python3 calc.py\ntrue",
                     "python3 calc.py &&",
                     "python3 calc.py >",
                     "python3 'calc.py",
                     "python3 -c 'print(42)' calc.py",
                     "bash -c 'echo python calc.py'",
                     ""})
        test(false, goal, cmd, "calc.py");
    test(false, goal, "python3 missing.py", "missing.py");
    test(false, goal, "python3 nothing.py", "nothing.py");
    test(false, "运行 calc.py", "python3 other.py", "calc.py");
    test(false, "请写一段代码并运行", "echo done");
    test(false, "用代码算平方", "cat data.txt");
    test(false, "运行程序", "python3 -c '# print(2)'");
    test(false, "运行脚本", "python3 -c ''");
    test(true, "用代码算平方", "python3 -c 'print(7**2)'");
    test(true, "先问我一个数字，收到回答后用代码把它乘以9", "python3 -c \"num=7; print(num*9)\"");
    test(true, "写一段代码求和后去设置", "python3 ./calc.py");
    test(true, "用终端读取 calc.py", "cat calc.py", "calc.py");
    test(true, "请在命令行统计文件行数", "cat data.txt | sort | uniq -c");
    test(true, "用终端创建文本文件", "echo 21 > data.txt");
    test(true, "执行命令 ls -la", "ls -la");
    test(true, "用终端生成一份文件清单", "ls > list.txt");
    test(true, "执行命令 python3 -V", "python3 -V");
    if (executed(goal, "python3 calc.py", "calc.py", nullptr))
        return 3;
    std::cout << "program53 cases " << count + 1 << " failed " << failures << "\n";
    return failures ? 1 : 0;
}
