#pragma once
#include <algorithm>
#include "../../tools/foreground.hpp"

namespace native_agent {
namespace media {
// An independent, local reference for a small set of unambiguous requests.
// Match the entire query. Do not guess the meaning of compound operations.
struct ArithmeticCheck {
    string expected, hint;
    void verify(const string &result) const {
        if (!expected.empty())
            check(foreground::numeric(result) == foreground::numeric(expected),
                  "程序结果与独立复算不符。" + hint);
    }
};
inline ArithmeticCheck reference(string q, const string &agreement) {
    q.erase(std::remove_if(q.begin(), q.end(), [](char c) { return c == ' ' || c == '\t'; }), q.end());
    auto consume = [&](const string &w) {
        if (q.rfind(w, 0) != 0)
            return false;
        q.erase(0, w.size());
        return true;
    };
    for (const string p : {"写一段有for循环的代码", "用for循环", "用循环"})
        if (consume(p))
            break;
    for (const string p : {"计算", "打印", "求"})
        if (consume(p))
            break;
    for (const string suffix : {"，循环里使用变量累加", "，代码保留乘法", "，保留连乘", "并打印"}) {
        if (q.size() >= suffix.size() &&
            q.compare(q.size() - suffix.size(), suffix.size(), suffix) == 0)
            q.resize(q.size() - suffix.size());
    }
    if (consume("核验数字") || consume("核验后的数字")) {
        consume("的");
        if (q != "平方" && q != "立方")
            return {};
        check(agreement.size() == 1 && agreement[0] >= '0' && agreement[0] <= '9', "缺少核验数字");
        int base = agreement[0] - '0', value = base * base;
        string expr = agreement + "*" + agreement;
        if (q == "立方") {
            value *= base;
            expr += "*" + agreement;
        }
        return {to_string(value),
                "核验数是 " + agreement + "。只写一行 print(" + expr + ")，保留乘法，不用循环。"};
    }
    auto number = [&]() -> int {
        auto p = q.find_first_not_of("0123456789");
        if (!p || p > 4)
            return -1;
        int n = stoi(q.substr(0, p));
        q.erase(0, p);
        return n;
    };
    consume("从");
    int lo = number();
    if (lo < 0 || !(consume("到") || consume("至")))
        return {};
    int hi = number();
    if (hi < lo)
        return {};
    consume("每个数");
    consume("的");
    if (q != "平方和" && q != "偶数和" && q != "偶数之和" && q != "奇数和" && q != "奇数之和" &&
        q != "和" && q != "总和")
        return {};
    long long sum = 0;
    for (long long i = lo; i <= hi; ++i) {
        if (q.rfind("偶数", 0) == 0 && i % 2)
            continue;
        if (q.rfind("奇数", 0) == 0 && !(i % 2))
            continue;
        sum += q == "平方和" ? i * i : i;
    }
    return {to_string(sum), "用 s=0 开始，for i in range(" + to_string(lo) + "," + to_string(hi + 1) +
                                ") 遍历闭区间，按题意累加" + (q == "平方和" ? " i*i" : " i") +
                                "。循环结束后顶格 print(s)。"};
}
} // namespace media
} // namespace native_agent
