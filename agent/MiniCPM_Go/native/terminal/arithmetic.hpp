#pragma once
#include "text.hpp"
#include <functional>

namespace term {
// This parser never compiles or evaluates user input as Python. It accepts a
// bounded, numeric Python-like subset. Build the whole program before running.
class Arithmetic {
    struct Number {
        double value = 0;
        char type = 'i';
        Number() = default;
        Number(double v, char t = 'i') : value(v), type(t) {
            require(isfinite(v) && abs(v) <= 1e60, "数值无效或超出范围");
            require(t != 'i' || abs(v) <= 9007199254740991.0, "整数超过精确计算范围");
        }
        string str() const {
            if (type == 'b')
                return value ? "True" : "False";
            if (type == 'i')
                return to_string(int64_t(value));
            ostringstream s;
            s << setprecision(15) << value;
            string r = s.str();
            if (r.find_first_of("eE.") == string::npos)
                r += ".0";
            return r;
        }
    };
    using Expr = function<Number()>;
    using Action = function<void()>;
    using Program = vector<Action>;
    struct Line {
        size_t indent;
        Args tokens;
    };
    map<string, Number> variables{{"pi", Number(acos(-1.), 'f')}};
    vector<Line> source;
    string output;
    size_t line = 0, at = 0, total = 0;
    int fuel = 20000;
    void charge() {
        require(--fuel >= 0, "超过 20000 步，缩短循环后重试");
    }
    static bool letter(char c) {
        return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '_';
    }
    static bool name(const string &word) {
        return !word.empty() && letter(word[0]) && word.rfind("__", 0) != 0;
    }
    void scan(const string &raw) {
        size_t i = 0, indent = 0;
        while (i < raw.size() && (raw[i] == ' ' || raw[i] == '\t')) {
            indent = raw[i] == '\t' ? ((indent / 8 + 1) * 8) : indent + 1;
            ++i;
        }
        Args words;
        while (i < raw.size()) {
            auto start = i;
            char c = raw[i++];
            if (c == ' ' || c == '\t')
                continue;
            if (c == '#')
                break;
            require(++total <= 1500, "脚本过于复杂");
            if (letter(c)) {
                while (i < raw.size() && (letter(raw[i]) || digit(raw[i])))
                    ++i;
            } else if (digit(c) || c == '.') {
                char *end = nullptr;
                strtod(raw.c_str() + start, &end);
                require(end > raw.c_str() + start);
                i = size_t(end - raw.c_str());
            } else if (c == '\'' || c == '"') {
                string literal = "\"";
                while (i < raw.size() && raw[i] != c) {
                    char escaped = raw[i++];
                    if (escaped == '\\') {
                        require(i < raw.size());
                        escaped = raw[i++];
                        if (escaped == 'n')
                            escaped = '\n';
                        else if (escaped == 'r')
                            escaped = '\r';
                        else if (escaped == 't')
                            escaped = '\t';
                        else
                            require(escaped == '\\' || escaped == '\'' || escaped == '"',
                                    "不支持此转义");
                    }
                    literal += escaped;
                }
                require(i < raw.size(), "字符串未闭合");
                ++i;
                words.push_back(move(literal));
                continue;
            } else if (c == ':') {
                require(!words.empty());
                words.push_back(":");
                source.push_back({indent, move(words)});
                words.clear();
                ++indent;
                continue;
            } else {
                require(string("+-*/%=(),!<>").find(c) != string::npos, "不支持此脚本语法");
                if ((c == '/' || c == '*') && raw[i] == c)
                    ++i;
                if (string("+-*/%=!<>").find(c) != string::npos && raw[i] == '=')
                    ++i;
            }
            words.emplace_back(raw.substr(start, i - start));
        }
        if (!words.empty())
            source.push_back({indent, move(words)});
    }
    string peek() const {
        return line < source.size() && at < source[line].tokens.size() ? source[line].tokens[at]
                                                                       : string();
    }
    string next() {
        auto v = peek();
        require(!v.empty(), "表达式不完整");
        ++at;
        return v;
    }
    bool accept(const string &s) {
        if (peek() != s)
            return false;
        ++at;
        return true;
    }
    void expect(const string &s) {
        require(accept(s), "脚本语法有误");
    }
    void endline() {
        require(peek().empty(), "存在不支持的语法");
        ++line;
        at = 0;
    }
    static int precedence(const string &op) {
        if (op == "**")
            return 8;
        if (op == "*" || op == "/" || op == "//" || op == "%")
            return 6;
        if (op == "+" || op == "-")
            return 4;
        if (op == "==" || op == "!=" || op == "<" || op == ">" || op == "<=" || op == ">=")
            return 2;
        return 0;
    }
    static Number binary(Number a, const string &op, Number b) {
        double x = a.value, y = b.value;
        char t = a.type == 'f' || b.type == 'f' ? 'f' : 'i';
        if (op == "+")
            return {x + y, t};
        if (op == "-")
            return {x - y, t};
        if (op == "*")
            return {x * y, t};
        if (op == "**") {
            require(b.type == 'i' && y >= 0 && y <= 32, "幂指数只能为 0 至 32 的整数");
            return {pow(x, y), t};
        }
        if (op == "/" || op == "//" || op == "%") {
            require(y != 0, "除数不能为零");
            if (op == "/")
                return {x / y, 'f'};
            double r = fmod(x, y);
            if (r && (r < 0) != (y < 0))
                r += y;
            if (op == "%")
                return {r, t};
            return {nearbyint((x - r) / y), t};
        }
        require(precedence(op) == 2);
        bool test = op == "=="   ? x == y
                    : op == "!=" ? x != y
                    : op == "<"  ? x < y
                    : op == ">"  ? x > y
                    : op == "<=" ? x <= y
                                 : x >= y;
        return {double(test), 'b'};
    }
    static Number builtin(const string &fn, vector<Number> values) {
        require(!values.empty() && values.size() <= 12);
        auto x = values[0];
        if (fn == "min" || fn == "max") {
            require(values.size() >= 2);
            for (auto v : values)
                if (fn == "min" ? v.value < x.value : v.value > x.value)
                    x = v;
            return x;
        }
        if (fn == "round") {
            if (values.size() == 1)
                return Number(nearbyint(x.value));
            require(values.size() == 2 && values[1].type == 'i' && abs(values[1].value) <= 12,
                    "保留位数范围为 -12 到 12");
            long double scale = pow(10.L, int(values[1].value));
            return {double(nearbyintl(x.value * scale) / scale), x.type == 'f' ? 'f' : 'i'};
        }
        require(values.size() == 1);
        if (fn == "sqrt")
            return {sqrt(x.value), 'f'};
        require(fn == "abs");
        return {abs(x.value), x.type == 'f' ? 'f' : 'i'};
    }
    vector<Expr> parameters(unsigned depth) {
        vector<Expr> params;
        while (!accept(")")) {
            require(params.size() < 12);
            params.push_back(expression(1, depth + 1));
            if (accept(")"))
                break;
            expect(",");
        }
        return params;
    }
    Number lookup(const string &id) {
        auto found = variables.find(id);
        require(found != variables.end(), "变量未定义");
        return found->second;
    }
    Expr expression(int min_prec = 1, unsigned depth = 0) {
        require(depth < 40, "表达式嵌套过深");
        string word = next();
        Expr left;
        if (word == "(") {
            left = expression(1, depth + 1);
            expect(")");
        } else if (word == "+" || word == "-") {
            auto part = expression(7, depth + 1);
            left = [this, word, part = move(part)]() {
                charge();
                auto v = part();
                return Number(word == "-" ? -v.value : v.value, v.type == 'f' ? 'f' : 'i');
            };
        } else if (digit(word[0]) || word[0] == '.') {
            bool real = word.find_first_of(".eE") != string::npos;
            require(word.find_first_not_of("0123456789.eE+-") == string::npos);
            Number value(strtod(word.c_str(), nullptr), real ? 'f' : 'i');
            left = [this, value]() {
                charge();
                return value;
            };
        } else {
            require(name(word), "表达式不受支持");
            if (accept("(")) {
                require(word == "abs" || word == "min" || word == "max" || word == "round" ||
                            word == "sqrt",
                        "仅支持 abs、min、max、round、sqrt 数值函数");
                auto params = parameters(depth);
                left = [this, word, params = move(params)]() {
                    charge();
                    vector<Number> args;
                    for (auto &p : params)
                        args.push_back(p());
                    return builtin(word, move(args));
                };
            } else
                left = [this, word]() {
                    charge();
                    if (word == "True" || word == "False")
                        return Number(word == "True", 'b');
                    return lookup(word);
                };
        }
        int chained = 0;
        bool comparison = false;
        while (precedence(peek()) >= min_prec) {
            string op = next();
            int prec = precedence(op);
            require(++chained <= 100, "表达式过长");
            if (prec == 2) {
                require(!comparison, "一次只能比较两个数");
                comparison = true;
            }
            auto right = expression(prec + (op != "**"), depth + 1);
            left = [this, l = move(left), op, r = move(right)]() {
                charge();
                auto v = l();
                return binary(v, op, r());
            };
        }
        return left;
    }
    void execute(const Program &program) {
        for (auto &action : program) {
            charge();
            action();
        }
    }
    Program suite(size_t parent, unsigned depth) {
        expect(":");
        endline();
        require(line < source.size() && source[line].indent > parent, "需要缩进的语句");
        return block(source[line].indent, depth + 1);
    }
    Program block(size_t indent, unsigned depth) {
        require(depth <= 24, "脚本嵌套过深");
        Program actions;
        while (line < source.size() && source[line].indent >= indent) {
            require(source[line].indent == indent, "缩进格式错误");
            string id = next();
            if (id == "if") {
                auto condition = expression();
                auto yes = suite(indent, depth);
                Program no;
                if (line < source.size() && source[line].indent == indent && accept("else"))
                    no = suite(indent, depth);
                actions.emplace_back([this, test = move(condition), yes = move(yes), no = move(no)]() {
                    execute(test().value ? yes : no);
                });
            } else if (id == "for") {
                string var = next();
                require(name(var));
                expect("in");
                expect("range");
                expect("(");
                auto params = parameters(0);
                require(!params.empty() && params.size() <= 3, "只支持 range 循环");
                auto body = suite(indent, depth);
                actions.emplace_back([this, var, params = move(params), body = move(body)]() {
                    vector<int64_t> a;
                    for (auto &expr : params) {
                        auto v = expr();
                        require(v.type == 'i', "range 需要整数");
                        a.push_back(int64_t(v.value));
                    }
                    int64_t from = a.size() == 1 ? 0 : a[0], to = a.size() == 1 ? a[0] : a[1],
                            step = a.size() == 3 ? a[2] : 1;
                    require(step != 0);
                    for (int64_t n = from; step > 0 ? n < to : n > to; n += step) {
                        charge();
                        variables[var] = Number(double(n));
                        execute(body);
                    }
                });
            } else if (id == "print") {
                expect("(");
                vector<function<string()>> values;
                while (!accept(")")) {
                    if (!peek().empty() && peek()[0] == '"') {
                        string literal = next().substr(1);
                        values.emplace_back([literal = move(literal)]() { return literal; });
                    } else {
                        auto expr = expression();
                        values.emplace_back([e = move(expr)]() { return e().str(); });
                    }
                    if (accept(")"))
                        break;
                    expect(",");
                }
                endline();
                actions.emplace_back([this, values = move(values)]() {
                    for (size_t i = 0; i < values.size(); ++i) {
                        if (i)
                            output += ' ';
                        output += values[i]();
                    }
                    output += '\n';
                    require(output.size() <= output_limit * 4 && characters(output) <= output_limit,
                            "脚本输出超过 6000 字符");
                });
            } else if (id == "pass") {
                endline();
                actions.emplace_back([]() {});
            } else {
                require(name(id), "仅支持赋值、算术、if、for 和 print");
                string op = next();
                require(op.back() == '=');
                op.pop_back();
                require(op.empty() || precedence(op) >= 4);
                auto val = expression();
                endline();
                actions.emplace_back([this, id, op, val = move(val)]() {
                    Number value = val();
                    if (!op.empty()) {
                        charge();
                        value = binary(lookup(id), op, value);
                    }
                    variables[id] = value;
                });
            }
        }
        return actions;
    }

  public:
    string run(const string &input, bool calc) {
        require(characters(input) <= 8192, "脚本上限为 8192 字符");
        for (auto &raw : lines(input))
            scan(raw);
        if (calc) {
            require(source.size() == 1);
            auto result = expression();
            endline();
            return result().str();
        }
        auto program = block(0, 0);
        execute(program);
        while (!output.empty() && output.back() == '\n')
            output.pop_back();
        return output.empty() ? "运行完成，无输出" : output;
    }
};
} // namespace term
