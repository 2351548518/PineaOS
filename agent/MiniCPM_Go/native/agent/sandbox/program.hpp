#pragma once
// A private arithmetic grammar. No language runtime, host calls, strings or eval.
#include <chrono>
#include <cmath>
#include <cstdlib>
#include <iomanip>
#include <locale>
#include <map>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

namespace sandbox {
namespace detail {
using std::string;
using std::vector;
inline void require(bool value, const char *msg) {
    if (!value)
        throw std::invalid_argument(msg);
}
inline string trim(const string &s) {
    const auto i = s.find_first_not_of(" \t\r\n");
    return i == string::npos ? string() : s.substr(i, s.find_last_not_of(" \t\r\n") - i + 1);
}

class Program {
    using Clock = std::chrono::steady_clock;
    const Clock::time_point deadline = Clock::now() + std::chrono::milliseconds(250);
    struct Line {
        size_t indent;
        string body;
    };
    vector<Line> lines;
    std::map<string, double> vars;
    int remaining = 100000;
    string output;
    static void syntax(bool ok) {
        require(ok, "只支持数字运算、赋值、for range、if 和 print");
    }
    void tick() {
        require(--remaining > 0 && ((remaining & 127) != 0 || Clock::now() < deadline), "计算超出预算");
    }
    static double finiteValue(double x) {
        require(std::isfinite(x) && std::abs(x) <= 9007199254740991.0, "数值越界");
        return x;
    }
    static bool letter(char c) {
        return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '_';
    }
    static bool digit(char c) {
        return c >= '0' && c <= '9';
    }
    static double combine(double a, double b, const string &op) {
        if (op == "+")
            return finiteValue(a + b);
        if (op == "-")
            return finiteValue(a - b);
        if (op == "*")
            return finiteValue(a * b);
        require(b != 0, "不能除以零");
        if (op == "%")
            return finiteValue(
                std::fmod(a, b) == 0
                    ? 0
                    : (std::signbit(a) == std::signbit(b) ? std::fmod(a, b) : std::fmod(a, b) + b));
        return finiteValue(op == "//" ? std::floor(a / b) : a / b);
    }
    struct Parser {
        Program &p;
        const string &s;
        bool run;
        size_t at = 0;
        char peek() {
            while (at < s.size() && s[at] == ' ')
                ++at;
            return at < s.size() ? s[at] : '\0';
        }
        bool take(const char *what) {
            peek();
            size_t n = std::char_traits<char>::length(what);
            if (s.compare(at, n, what))
                return false;
            at += n;
            return true;
        }
        void end() {
            syntax(!peek());
        }
        string name() {
            syntax(letter(peek()));
            size_t first = at++;
            while (at < s.size() && (letter(s[at]) || digit(s[at])))
                ++at;
            string key = s.substr(first, at - first);
            syntax(key.size() <= 24 && key[0] != '_' && key != "for" && key != "if" && key != "else" &&
                   key != "print" && key != "range" && key != "in");
            return key;
        }
        double atom(int depth) {
            p.tick();
            require(depth <= 24, "算式嵌套过深");
            if (take("-"))
                return -atom(depth + 1);
            if (take("+"))
                return atom(depth + 1);
            const double x = primary(depth);
            if (!take("**"))
                return x;
            const double exponent = atom(depth + 1);
            if (!run)
                return 0;
            require(exponent == std::trunc(exponent) && std::abs(exponent) <= 32,
                    "仅支持绝对值不超过 32 的整数指数");
            require(x != 0 || exponent >= 0, "不能除以零");
            return finiteValue(std::pow(x, exponent));
        }
        double primary(int depth) {
            if (take("(")) {
                double v = expr(depth + 1);
                syntax(take(")"));
                return v;
            }
            if (letter(peek())) {
                auto key = name();
                if (!run)
                    return 0;
                auto it = p.vars.find(key);
                require(it != p.vars.end(), "使用了未赋值的变量");
                return it->second;
            }
            syntax(digit(peek()) || peek() == '.');
            const auto start = at;
            while (at < s.size() && digit(s[at]))
                ++at;
            if (at < s.size() && s[at] == '.') {
                ++at;
                while (at < s.size() && digit(s[at]))
                    ++at;
            }
            auto number = s.substr(start, at - start);
            syntax(number != "." && number.size() <= 32);
            char *endptr = nullptr;
            double value = std::strtod(number.c_str(), &endptr);
            syntax(endptr && !*endptr);
            return finiteValue(value);
        }
        double term(int depth) {
            double value = atom(depth);
            for (;;) {
                const char *op = take("*")    ? "*"
                                 : take("//") ? "//"
                                 : take("/")  ? "/"
                                 : take("%")  ? "%"
                                              : nullptr;
                if (!op)
                    return value;
                const double rhs = atom(depth);
                if (run)
                    value = combine(value, rhs, op);
            }
        }
        double expr(int depth = 0) {
            double value = termSum(depth);
            if (take("=="))
                return value == termSum(depth);
            if (take("!="))
                return value != termSum(depth);
            if (take("<="))
                return value <= termSum(depth);
            if (take(">="))
                return value >= termSum(depth);
            if (take("<"))
                return value < termSum(depth);
            if (take(">"))
                return value > termSum(depth);
            return value;
        }
        double termSum(int depth) {
            double value = term(depth);
            while (peek() == '+' || peek() == '-') {
                string op(1, s[at++]);
                double rhs = term(depth);
                if (run)
                    value = combine(value, rhs, op);
            }
            return value;
        }
        int rangeValue() {
            double value = expr();
            require(value == std::trunc(value) && std::abs(value) <= 1000000, "range 需要有限整数");
            return int(value);
        }
    };
    void assign(const string &name, double value) {
        vars[name] = finiteValue(value);
        require(vars.size() <= 32, "变量过多");
    }
    void emit(double value) {
        std::ostringstream out;
        out.imbue(std::locale::classic());
        out << std::setprecision(16) << value << "\n";
        output += out.str();
        require(output.size() <= 4096, "代码输出过长");
    }
    void simple(Parser &q) {
        if (q.take("print(")) {
            auto value = q.expr();
            syntax(q.take(")"));
            q.end();
            if (q.run)
                emit(value);
            return;
        }
        if (letter(q.peek())) {
            auto key = q.name();
            const char *op = q.take("+=")                                                     ? "+"
                             : q.take("-=")                                                   ? "-"
                             : q.take("*=")                                                   ? "*"
                             : q.take("/=")                                                   ? "/"
                             : (q.peek() == '=' && q.s.compare(q.at, 2, "==") && q.take("=")) ? "="
                                                                                              : nullptr;
            if (op) {
                auto value = q.expr();
                q.end();
                if (q.run) {
                    if (*op != '=') {
                        require(vars.count(key), "累加前请先赋值");
                        value = combine(vars.at(key), value, op);
                    }
                    assign(key, value);
                }
                return;
            }
            q.at = 0;
        }
        auto value = q.expr();
        q.end();
        if (q.run)
            emit(value);
    }
    void block(size_t begin, size_t end, int depth, bool active) {
        require(depth <= 8 && begin < end, "代码块无效或嵌套过深");
        const size_t indent = lines[begin].indent;
        for (size_t i = begin; i < end;) {
            tick();
            syntax(lines[i].indent == indent);
            size_t next = i + 1;
            while (next < end && lines[next].indent > indent)
                ++next;
            Parser q{*this, lines[i].body, active};
            if (q.take("for ")) {
                auto key = q.name();
                syntax(q.take("in ") && q.take("range") && q.take("("));
                int start = 0, stop = q.rangeValue(), by = 1;
                if (q.take(",")) {
                    start = stop;
                    stop = q.rangeValue();
                    if (q.take(","))
                        by = q.rangeValue();
                }
                syntax(q.take(")") && q.take(":"));
                q.end();
                if (!active)
                    block(i + 1, next, depth + 1, false);
                else {
                    require(by != 0, "range 步长不能为零");
                    for (int n = start; by > 0 ? n < stop : n > stop; n += by) {
                        tick();
                        assign(key, n);
                        block(i + 1, next, depth + 1, true);
                    }
                }
            } else if (q.take("if ")) {
                bool condition = q.expr() != 0;
                syntax(q.take(":"));
                q.end();
                if (!active || condition)
                    block(i + 1, next, depth + 1, active);
                if (next < end && lines[next].indent == indent && lines[next].body == "else:") {
                    size_t after = next + 1;
                    while (after < end && lines[after].indent > indent)
                        ++after;
                    if (!active || !condition)
                        block(next + 1, after, depth + 1, active);
                    next = after;
                }
            } else {
                syntax(next == i + 1);
                simple(q);
            }
            i = next;
        }
    }

  public:
    string evaluate(const string &code) {
        require(!code.empty() && code.size() <= 4096 && code.find('\t') == string::npos,
                "仅支持 4 KiB 内的空格缩进脚本");
        std::istringstream input(code);
        for (string line; std::getline(input, line);) {
            line = line.substr(0, line.find('#'));
            const string body = trim(line);
            if (body.empty())
                continue;
            const auto spaces = line.find_first_not_of(' ');
            auto colon = body.find(':');
            if (colon != string::npos && colon + 1 < body.size()) {
                lines.push_back({spaces, body.substr(0, colon + 1)});
                lines.push_back({spaces + 1, trim(body.substr(colon + 1))});
            } else
                lines.push_back({spaces, body});
            require(lines.size() <= 128, "代码超过 128 行");
        }
        syntax(!lines.empty() && lines[0].indent == 0);
        block(0, lines.size(), 0, false); // Parse even skipped branches.
        block(0, lines.size(), 0, true);
        if (!output.empty())
            output.pop_back();
        return output;
    }
};
} // namespace detail
} // namespace sandbox
