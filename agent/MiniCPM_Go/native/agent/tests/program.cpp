// Offline evidence checks. Commands below are test data, never executed.
#include "../tools/program_tools.hpp"
#include <iostream>
#include <memory>

int main() {
    using namespace native_agent::program53;
    std::unique_ptr<cJSON, decltype(&cJSON_Delete)> files(cJSON_CreateObject(), cJSON_Delete);
    if (!files || !cJSON_AddStringToObject(files.get(), "sum.sh", "#!/bin/sh\necho $((2+3))\n") ||
        !cJSON_AddStringToObject(files.get(), "sum.py", "print(2+3)") ||
        !cJSON_AddStringToObject(files.get(), "other.sh", "echo other") ||
        !cJSON_AddStringToObject(files.get(), "empty.sh", "#!/bin/bash\n  # test\n") ||
        !cJSON_AddStringToObject(files.get(), "out.txt", "5"))
        return 2;
    int count = 0, failures = 0;
    auto check = [&](bool ok, const string &message) {
        ++count;
        if (!ok) {
            ++failures;
            std::cerr << "case " << count << " failed " << message << '\n';
        }
    };
    const string goal = "在临时目录写入 sum.sh，再用终端执行这个脚本，不要写死结果。";
    check(scriptName(goal) == "sum.sh" && needsCode(goal, ""), goal);
    check(scriptName("运行 /work/sum.sh 和 ./sum.sh") == "sum.sh", "normalized name");
    check(scriptName("运行 `sum.sh`") == "sum.sh", "formatted name");
    check(scriptName("创建 sum.py 并运行。\nprint('other.sh is not a task')") == "sum.py",
          "source literal");
    check(runHint("sum.sh") == "bash sum.sh" && runHint("sum.py") == "python3 sum.py",
          "interpreter hint");
    check(runHint("../sum.sh").empty() && runHint("x.sh; true").empty(), "unsafe name");
    for (const string bin : {"sh", "/bin/sh", "bash", "/bin/bash"}) {
        const auto request = "请用 " + bin + " 直接运行 sum.sh，原样回复输出。";
        const string family = bin.find("bash") == string::npos ? "sh" : "bash";
        const string other = family == "sh" ? "bash" : "sh";
        check(runHint("sum.sh", request) == bin + " sum.sh", request);
        check(executed(request, bin + " sum.sh", "", files.get(), true, true), request);
        check(executed(request, family + " ./sum.sh", "", files.get(), true, true), request);
        check(
            executed(request, "/bin/" + family + " -e -- '/work/sum.sh'", "", files.get(), true, true),
            request);
        check(!executed(request, other + " sum.sh", "", files.get()), request);
        check(!executed(request, "/bin/" + other + " sum.sh", "sum.sh", files.get(), true, true),
              request);
        check(!executed(request, other + " sum.sh > out.txt && cat out.txt", "", files.get(), true),
              request);
        check(!executed(request, bin + " sum.sh && cat out.txt", "", files.get(), true, true), request);
        check(!executed(request, bin + " sum.sh > out.txt", "", files.get(), true, true), request);
    }
    for (const string request :
         {"用 bash 工具执行 sh sum.sh", "使用 SH 跑一下 ./sum.sh",
          "用 sh 执行 sum.sh，备注“bash sum.sh”", "sh sum.sh",
          "通过 sh 运行 sum.sh，输出包含 bashful 和 user_bash",
          "原样写入 sum.sh 并用 sh 执行。\n#!/bin/bash\nbash other.sh",
          "用 sh 运行 sum.sh\n```bash\nbash other.sh\n```", "按 sh 运行 sum.sh，观察 ‘bash’ 字样",
          "请用 `sh` 运行 `sum.sh`", "使用 sh 执行 sum.sh，不要更改 sum.sh",
          "先用 sh 再用 /bin/sh 运行 sum.sh", "别忘了跑 sh sum.sh"}) {
        check(runHint("sum.sh", request) ==
                      (request.find("/bin/sh") == string::npos ? "sh sum.sh" : "/bin/sh sum.sh") &&
                  needsCode(request, "sum.sh") && !executed(request, "bash sum.sh", "", files.get()) &&
                  executed(request, "sh sum.sh", "", files.get(), true, true),
              request);
    }
    for (const string request :
         {"用 bash 或 sh 执行 sum.sh", "用 /bin/sh 或者 bash 运行 sum.sh", "sh or bash 执行 sum.sh"}) {
        check(needsCode(request, "sum.sh") && !ambiguousScript(request), request);
        check(executed(request, "sh sum.sh", "", files.get(), true, true) &&
                  executed(request, "bash sum.sh", "", files.get(), true, true),
              request);
        check(!executed(request, "python3 -c 'print(1)'", "", files.get(), true, true), request);
    }
    for (const string request :
         {"用 bash 和 sh 执行 sum.sh", "先执行 /bin/sh sum.sh，再用 bash 执行 sum.sh",
          "请用 sh 跑 sum.py", "用 sh 执行 sum.sh，但别实际执行", "请不实际运行 sh sum.sh",
          "使用 /tmp/sh 运行 sum.sh", "用 sh/bash 执行 sum.sh", "别忘了别执行 sh sum.sh",
          "别忘了跑 sh sum.sh，但禁止运行", "不真正执行 sh sum.sh"}) {
        check(runHint("sum.sh", request).empty() && !needsCode(request, "sum.sh") &&
                  !executed(request, "sh sum.sh", "", files.get(), true, true),
              request);
    }
    check(runHint("sum.sh", "运行 sum.sh") == "bash sum.sh", "default shell");
    check(runHint("sum.py", "通过 bash 工具执行 python3 sum.py") == "python3 sum.py", "python tool");
    check(runHint("sum.sh", "运行 other.sh").empty(), "wrong filename hint");
    check(!executed("请用 sh 执行脚本", "python3 -c 'print(3)'", "", files.get(), true, true),
          "unnamed script");
    check(!executed("用 sh 运行", "bash sum.sh", "sum.sh", files.get()), "caller-supplied name");
    for (auto text : {"运行 ../sum.sh", "运行 /tmp/sum.sh", "执行 a/sum.sh", "运行 -sum.sh",
                      "运行 '../sum.sh'", "运行 sum.sh 和 sum.py", "运行 sum.sh 或 other.sh"}) {
        check(scriptName(text).empty() && ambiguousScript(text) &&
                  !executed(text, "bash sum.sh", "", files.get(), true),
              text);
    }
    check(needsCode("运行 sum.sh，不要伪造执行结果", ""), "quality constraint");
    for (auto text :
         {"不要运行 sum.sh", "请勿执行 sum.sh", "无需执行脚本 sum.sh", "请不要用 bash 运行 sum.sh",
          "别实际执行 sum.sh", "don't run sum.sh", "复述“执行脚本 sum.sh”", "示例：运行 sum.sh",
          "“运行 sum.sh”", "只解释 bash sum.sh"}) {
        check(!needsCode(text, "sum.sh") && scriptName(text).empty() &&
                  !executed(text, "bash sum.sh", "sum.sh", files.get(), true),
              text);
    }
    for (auto cmd :
         {"bash sum.sh", "sh ./sum.sh", "/bin/bash -eu -- '/work/sum.sh'", "/bin/sh -- \"sum.sh\" 7",
          "bash sum.sh < data.txt", "sh sum.sh 2>&1", "bash sum.sh > out.txt && cat out.txt"})
        check(executed(goal, cmd, "", files.get()), cmd);
    for (auto cmd : {"cat sum.sh",
                     "echo bash sum.sh",
                     "true",
                     "sh",
                     "bash -n sum.sh",
                     "sh -s sum.sh",
                     "bash -enc sum.sh",
                     "bash -c 'echo 5' sum.sh",
                     "bash --version sum.sh",
                     "bash -i sum.sh",
                     "bash -o noexec sum.sh",
                     "bash -O extglob sum.sh",
                     "bash -eu -n sum.sh",
                     "sh - sum.sh",
                     "bash other.sh sum.sh",
                     "sh sum.py",
                     "python3 sum.py",
                     "python3 sum.sh",
                     "bash /tmp/sum.sh",
                     "sh ../sum.sh",
                     "/usr/bin/bash sum.sh",
                     "./sum.sh",
                     "bash $file",
                     "bash $(echo sum.sh)",
                     "bash sum.sh || true",
                     "bash sum.sh; echo 5",
                     "bash sum.sh | cat",
                     "false && sh sum.sh",
                     "bash sum.sh && echo 5",
                     "bash sum.sh && cat ./sum.sh",
                     "bash sum.sh > sum.sh",
                     "bash sum.sh\ntrue",
                     "bash sum.sh && cat out.txt",
                     "bash sum.sh > result.txt && cat out.txt",
                     "bash sum.sh > result.txt && cat ./sum.sh",
                     "bash sum.sh > /work//sum.sh"})
        check(!executed(goal, cmd, "", files.get()), cmd);
    for (auto cmd : {"bash sum.sh > out.txt", "bash sum.sh 2>&1", "bash sum.sh && cat out.txt",
                     "bash sum.sh > out.txt && cat out.txt"})
        check(!executed(goal, cmd, "sum.sh", files.get(), true, true), cmd);
    check(executed(goal, "sh ./sum.sh", "sum.sh", files.get(), true, true), "direct stdout");
    check(!executed(goal, "bash other.sh", "other.sh", files.get(), true), "conflicting caller");
    check(!executed(goal, "bash sum.sh", "", nullptr, true), "missing tree");
    check(!executed("执行 empty.sh", "sh empty.sh", "", files.get(), true), "comments only");
    check(!executed("执行 missing.sh", "sh missing.sh", "", files.get(), true), "missing file");
    check(executed("运行 sum.py", "python3 -u sum.py", "", files.get()), "python");
    check(!executed("运行 sum.py", "bash sum.sh", "", files.get()), "wrong interpreter");
    check(executed("用终端读取 sum.sh 内容", "cat sum.sh", "sum.sh", files.get()), "read only");
    std::cout << "program66 cases " << count << " failed " << failures << "\n";
    return failures ? 1 : 0;
}
