#pragma once
#include "../tools/navigation.hpp"
#include "../verification/evidence.hpp"
#include "../tools/program_tools.hpp"
#include "../verification/delivery.hpp"
#include <charconv>
namespace native_agent {
namespace runtime66 {

// The model receives the original message. This second view is solely for
// bounding authority. Never concatenate across omitted text or quote marks.
struct Scope {
    string text, positive;
    set<string> excluded;
    bool quoted = false, restricted = false, ambiguous = false, readOnly = false, explain = false;
    static bool launch(const string &s) {
        return contains(s, {"打开", "进入", "启动", "点开", "访问", "切换到", "切到", "前往"});
    }
    template <class Labels> Scope(const string &raw, const Labels &labels) {
        using SV = std::string_view;
        static constexpr pair<SV, SV> pairs[] = {
            {"“", "”"},      {"「", "」"}, {"『", "』"}, {"‘", "’"},
            {"《", "》"},    {"\"", "\""}, {"'", "'"},   {"\x60\x60\x60", "\x60\x60\x60"},
            {"\x60", "\x60"}};
        const SV input = raw;
        for (size_t i = 0; i < input.size();) {
            size_t before = i;
            for (auto q : pairs) {
                if (input.substr(i, q.first.size()) != q.first)
                    continue;
                quoted = true;
                i += q.first.size();
                auto end = input.find(q.second, i);
                if (end == SV::npos) {
                    ambiguous = true;
                    break;
                }
                string body(input.substr(i, end - i));
                auto prefix = trim(text);
                bool operand = false;
                for (const string verb :
                     {"打开", "进入", "启动", "点开", "访问", "切换到", "切到", "前往"})
                    if (prefix.size() >= verb.size() &&
                        !prefix.compare(prefix.size() - verb.size(), verb.size(), verb))
                        operand = true;
                bool literal = false;
                if (operand && body.size() < 96)
                    for (auto &p : labels(body))
                        if (body == p.first || body == p.second)
                            literal = true;
                // A list is data. Only a separate, explicit instruction to visit
                // the list can bind it, and each element must be a whole label.
                const auto suffix = raw.substr(end + q.second.size());
                if (!operand && body.size() < 384 && launch(suffix) && labels(suffix).empty() &&
                    contains(suffix, {"清单", "列表", "这些应用", "这几个", "这两个"}) &&
                    contains(suffix, {"逐个", "逐一", "依次", "按顺序", "倒序", "逆序"}) &&
                    !contains(suffix, {"例如", "假如", "不要", "除了", "跳过", "改为", "如果", "否则",
                                       "样例", "否定"}) &&
                    !contains(prefix, {"举例", "例句", "引用", "复述", "翻译", "不要", "禁止", "比如",
                                       "示例"})) {
                    size_t count = 0;
                    for (size_t pos = 0; pos < body.size();) {
                        auto tail = body.find("、", pos);
                        auto name = trim(body.substr(pos, tail - pos));
                        auto ids = labels(name);
                        if (ids.size() != 1 ||
                            (ids.begin()->first != name && ids.begin()->second != name)) {
                            count = 0;
                            break;
                        }
                        ++count;
                        if (tail == string::npos)
                            break;
                        pos = tail + string("、").size();
                    }
                    if (count > 1)
                        literal = true;
                }
                // Standalone filename operands keep their extension. Hidden
                // clauses use a non-whitespace sentinel: downstream intent
                // normalization strips spaces and must not join two verbs.
                if (!operand && body.size() < 125 &&
                    body.find_first_not_of(
                        "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._-") ==
                        string::npos &&
                    body.find('.') != string::npos && body.find("..") == string::npos &&
                    contains(prefix, {"读取", "创建", "写入", "执行", "运行", "保存", "图片", "照片",
                                      "语音", "音频", "看图", "听"}))
                    literal = true;
                text += literal ? body : "〔引文〕";
                i = end + q.second.size();
                break;
            }
            if (ambiguous)
                break;
            if (i == before)
                text += raw[i++];
        }
        // A quoted sample cannot authorize an action, even if the model
        // returns a tool call. A direct command elsewhere is independent.
        if (ambiguous) {
            explain = true;
            return;
        }
        const bool explicitAction =
            launch(text) ||
            contains(text, {"写入", "创建", "运行", "执行", "写代码", "写程序", "用终端", "保存",
                            "拍照", "调节", "点击", "存为", "上传", "读取", "查看", "记住"});
        explain =
            (quoted && !explicitAction &&
             !contains(text, {"附件", "图片", "音频", "写文件", "问我", "提问", "请问"})) ||
            contains(text, {"只解释", "仅解释", "只需解释", "仅作说明", "请复述", "只复述", "只翻译",
                            "仅翻译", "只分析", "仅分析", "不要实际操作", "不要执行", "禁止执行"});
        if (explain || !launch(text))
            return;
        string clauses = text;
        for (const string sep : {"。", "，", "；", "！", ";", "! ", ",", "但", "然后", "接着"})
            for (size_t i = 0; (i = clauses.find(sep, i)) != string::npos; ++i)
                clauses.replace(i, sep.size(), "\n");
        string omitted;
        bool navigationOnly = true;
        for (size_t i = 0; i < clauses.size();) {
            const auto end = clauses.find('\n', i);
            auto part = trim(clauses.substr(i, end - i));
            evidence63::Interaction bounds(part);
            bool skip = contains(part, {"跳过", "排除", "略过", "不用去", "别去", "不去"}) &&
                        !contains(part, {"不跳过", "不要跳过", "不能跳过", "别跳过", "不排除"});
            if (skip) {
                restricted = true;
                navigationOnly = false;
                auto items = labels(part);
                omitted = items.size() == 1 ? items.begin()->first : string{};
                for (auto &item : items)
                    excluded.insert(item.first);
                if (items.empty() || launch(part))
                    ambiguous = true;
            } else if (bounds.noLaunch || bounds.restricted || bounds.noTap ||
                       nav53::informationOnly(part)) {
                restricted = true;
                // A prohibition on tapping or visiting *both* alternatives
                // constrains an explicit branch, never authorizes a launch.
                if (launch(part) || !labels(part).empty() ||
                    !(bounds.noTap || contains(part, {"另一路", "另一边", "另一个分支", "两边都不要",
                                                      "不要走两条", "不要同时"})))
                    navigationOnly = false;
                if (launch(part)) {
                    auto banned = labels(part);
                    if (banned.empty() && !omitted.empty() &&
                        contains(part, {"打开它", "启动它", "进入它"}))
                        banned.emplace(omitted, "");
                    if (banned.empty() || contains(part, {"如果", "若", "否则", "假如", "除非", "等我",
                                                          "确认后", "如何", "怎么", "？", "?"}))
                        ambiguous = true;
                    for (auto &item : banned)
                        excluded.insert(item.first);
                }
            } else
                positive += part + "，";
            if (!skip)
                omitted.clear();
            if (end == string::npos)
                break;
            i = end + 1;
        }
        if (restricted) {
            const bool simple =
                launch(positive) && !ambiguous &&
                !contains(text,
                          {"如果", "否则", "除非", "假如", "先问", "确认后", "不要操作", "禁止操作",
                           "只回答是否", "能不能", "可不可以", "能否", "吗", "?", "？"}) &&
                !contains(positive, {"运行", "执行", "代码", "终端", "发送", "上传", "拍照", "截图",
                                     "拍摄", "播放", "切换模式", "点击", "写入", "设置为", "保存",
                                     "安装", "删除", "修改", "退出登录"});
            auto targets = labels(positive);
            for (auto &id : excluded)
                targets.erase(id);
            const bool choice =
                navigationOnly && !ambiguous && excluded.empty() && targets.size() >= 2 &&
                contains(positive, {"如果", "若"}) && contains(positive, {"否则"}) &&
                contains(positive, {"只看", "只核对", "只读", "仅查看", "仅浏览"}) &&
                !contains(text, {"假如", "例如", "先问", "假设", "如何",     "怎么",     "只回答是否",
                                 "解释", "？",   "?",    "取消", "实际操作", "禁止操作", "不要操作",
                                 "运行", "执行", "拍摄", "拍照", "上传",     "触摸",     "写入"});
            readOnly = (simple || choice) && !targets.empty();
            if ((ambiguous || !excluded.empty()) && !readOnly)
                explain = true;
            if (!readOnly && nav53::informationOnly(raw))
                explain = true;
        }
    }
};

// A reply-only alternative can suspend an obligation, never add a tool.
// A fallback can be stated before or after the imperative. Do not use
// this for conditions which depend on actually observing a command or file.
inline string fallbackClause(const string &text) {
    auto gate = min({text.find("只有"), text.find("仅当"), text.find("如果"), text.find("若"),
                     text.find("当且仅当"), text.find("才需要"), text.find("才能"), text.find("才可"),
                     text.find("才在"), text.find("才用"), text.find("要是")});
    auto command = min(
        {text.find("写"), text.find("运行"), text.find("执行"), text.find("终端"), text.find("创建")});
    if (gate == string::npos || command == string::npos || gate >= command ||
        contains(text.substr(0, command),
                 {"读取", "查看", "查一下", "文件", "屏幕", "计算", "检查", "查询", "测量", "打印",
                  "观察", "统计", "返回值", "退出码", "输出", "日志", "当前时间"}))
        return {};
    for (size_t p = 0; p < text.size();) {
        auto end = min({text.find("。", p), text.find("；", p), text.find('\n', p), text.find(';', p)});
        auto s = text.substr(p, end - p);
        if (p <= command && command < end) {
            auto alt = min({text.find("否则", command), text.find("其余", command),
                            text.find("不满足", command), text.find("不成立", command),
                            text.find("其他", command), text.find("要是", command),
                            text.find("如果不", command), text.find("若不", command)});
            s = alt < end ? text.substr(alt, end - alt) : string{};
        }
        if (contains(s, {"否则", "其他", "其余", "要是", "没", "未", "若", "如果", "不成立", "不满足",
                         "的话", "跳过"}) &&
            contains(s, {"答", "回", "说", "告知", "告诉", "输出"}) &&
            !contains(s, {"运行", "执行", "写入", "创建", "打开", "保存", "脚本", "实测", "终端"}))
            return s;
        if (end == string::npos)
            break;
        p = end + (text[end] == '\n' || text[end] == ';' ? 1 : 3);
    }
    return {};
}
inline bool optionalExecution(const string &text) {
    return !fallbackClause(text).empty();
}
// A literal answer is an operand, never a cancellation or a new action.
// Do not remove any surrounding negative or mix it with runtime permissions.
inline string instructionShape(const string &text) {
    auto clause = fallbackClause(text);
    if (clause.empty())
        return text;
    auto at = text.find(clause);
    for (const string verb : {"直接答", "只答", "直接回复", "仅回复", "只回复", "直接回答", "只回答"}) {
        auto idx = clause.rfind(verb);
        if (idx == string::npos)
            continue;
        auto value = trim(clause.substr(idx + verb.size()));
        if (value.empty() || value.size() > 18 ||
            contains(value, {"，", ",", "。", "、", "不", "别", "禁止", "停止执行", "终止", "勿"}))
            continue;
        auto shape = text;
        shape.replace(at + idx + verb.size(), clause.size() - idx - verb.size(), "〔答词〕");
        return shape;
    }
    return text;
}
// Separate a standalone constraint on the *answer* from a prohibition on
// effects. This may only narrow a positive program request to the temporary
// sandbox. Keep the original text for permission checks and model context.
inline bool formatLimitedRun(const string &text, const string &script) {
    if (script.empty() || !program53::needsCode(text, script) ||
        contains(text, {"假设",     "如果",     "否则",     "若",     "条件",   "除非", "先问", "确认",
                        "请问",     "等我",     "吗",       "能否",   "是否",   "可以", "？",   "?",
                        "假如",     "案例",     "示范",     "翻译",   "转述",   "引用", "复述", "教程",
                        "讨论",     "说明如何", "解释一下", "文件夹", "工作区", "保存", "导出", "持久",
                        "系统状态", "日志",     "附件",     "上传",   "触发",   "插件", "技能", "记忆",
                        ".pcm",     ".jpg",     "\n",       "`",      "“",      "「",   "\""}))
        return false;
    const auto clauses = runtime64::delivery::splitClauses(text);
    bool style = false, run = false;
    for (size_t start = 0; start < clauses.size();) {
        auto end = clauses.find('\n', start);
        auto part = trim(clauses.substr(start, end - start));
        if (part.compare(0, 3, "请") == 0)
            part = trim(part.substr(3));
        bool format = false;
        for (const string prefix : {"不要", "无需", "不用", "勿", "不必", "别"})
            if (!part.compare(0, prefix.size(), prefix))
                for (const string noun : {"解释", "说明", "附加说明", "解释过程", "输出解释",
                                          "展开说明", "输出步骤", "列出步骤"})
                    if (part.substr(prefix.size()) == noun)
                        format = true;
        if (format)
            style = true;
        else {
            if (nav53::informationOnly(part) ||
                contains(part, {"不", "勿", "别", "无须", "无需", "未", "禁止", "仅供", "暂缓", "取消",
                                "拒绝", "解释", "指出", "示例", "举例", "例如", "如何", "能不能"}))
                return false;
            run |= contains(part, {"运行", "执行"}) && part.find(script) != string::npos;
        }
        if (end == string::npos)
            break;
        start = end + 1;
    }
    return style && run;
}
inline bool claimsRun(const string &text) {
    return contains(text, {"已执行",     "成功执行", "执行成功", "已运行",     "成功运行",
                           "运行成功",   "已经执行", "已经运行", "已成功执行", "已成功运行",
                           "已创建",     "创建成功", "已写入",   "已保存",     "已完成运行",
                           "已完成执行", "已修复",   "修复成功", "已重跑",     "实测结果为"});
}
inline bool fallbackMatches(const string &text, const string &reply) {
    if (reply.empty() || reply.size() > 72 ||
        contains(reply, {"成功", "完成", "已执行", "已运行", "已写入", "已打开", "已保存", "已创建"}))
        return false;
    auto clause = fallbackClause(text);
    if (clause.empty())
        return false;
    if (contains(text, {"阿拉伯数字", "只回数字", "只答数字", "只回复数字", "只回整数", "只回复整数",
                        "只答整数"}) &&
        reply.size() <= 19 && reply.find_first_not_of("0123456789") == string::npos)
        return true;
    if (clause.size() < reply.size() ||
        clause.compare(clause.size() - reply.size(), reply.size(), reply))
        return false;
    auto head = trim(clause.substr(0, clause.size() - reply.size()));
    for (const string verb :
         {"答", "回复", "说", "告知", "告诉我", "返回", "回答", "答复", "回", "输出"})
        if (head.size() >= verb.size() && !head.compare(head.size() - verb.size(), verb.size(), verb))
            return true;
    return false;
}
// Corroborate one literal numeric comparison with an actual complete
// stdout. Unsupported expressions remain unknown. No evaluation of code.
inline bool integer(const string &s, long long &v) {
    if (s.empty() || s.size() > 20)
        return false;
    const auto p = std::from_chars(s.data(), s.data() + s.size(), v);
    return p.ec == std::errc() && p.ptr == s.data() + s.size();
}
inline int compareOutput(const string &predicate, const string &output) {
    long long actual;
    if (!integer(output, actual) ||
        contains(predicate, {"且",   "并",   "或",   "倍",   "余数", "长度", "绝对", "上次",
                             "输入", "第一", "若非", "不是", "没有", "不能", "不要", "非负",
                             "除以", "乘以", "相反", "个数", "数量", "字符", "位数"}))
        return -1;
    string p = trim(predicate);
    if (!p.empty() && p.back() == ',')
        p.pop_back();
    if (p.size() >= 3 && p.substr(p.size() - 3) == "，")
        p.resize(p.size() - 3);
    p = trim(p);
    for (const auto &op : {"不小于", "不低于", "大于等于", "不大于", "不超过", "小于等于", "不等于",
                           "大于", "高于", "小于", "低于", "等于", ">=", "<=", "!=", "==", ">", "<"}) {
        auto at = p.find(op);
        if (at == string::npos)
            continue;
        auto lhs = trim(p.substr(0, at));
        if (contains(lhs,
                     {"不", "没", "加", "减", "乘", "除", "大于", "小于", "高于", "低于", "等于"}) ||
            lhs.find_first_of("0123456789+-*/<>=") != string::npos ||
            !contains(lhs,
                      {"结果", "输出", "打印", "该数", "这个数", "返回值", "数值", "整数", "stdout"}))
            return -1;
        long long n;
        if (!integer(trim(p.substr(at + strlen(op))), n))
            return -1;
        string key = op;
        const bool yes =
            key == "不小于" || key == "不低于" || key == "大于等于" || key == ">="   ? actual >= n
            : key == "不大于" || key == "不超过" || key == "小于等于" || key == "<=" ? actual <= n
            : key == "不等于" || key == "!="                                         ? actual != n
            : key == "大于" || key == "高于" || key == ">"                           ? actual > n
            : key == "小于" || key == "低于" || key == "<"                           ? actual < n
                                                                                     : actual == n;
        return yes ? 0 : 1;
    }
    return -1;
}

// Extractive answers are limited to simple requests for observed facts.
// Never summarize a tool's free text as an instruction, fabricate values,
// turn missing evidence into success, or overwrite a requested explanation.
struct Report {
    bool scalar = false, visits = false, only = false;
    explicit Report(const string &raw) {
        auto s = raw.substr(0, raw.find('\n'));
        size_t at = string::npos;
        for (const string verb :
             {"回复", "回答", "报告", "告诉我", "返回结果", "汇报", "答复", "最后输出", "给出"})
            if (auto p = s.rfind(verb); p != string::npos && (at == string::npos || p > at))
                at = p;
        if (at == string::npos)
            return;
        auto clause = s.substr(at);
        if (contains(clause, {"为什么", "解释", "原因",   "异常",     "报错",    "错误", "过程", "分析",
                              "比较",   "代码", "转换",   "算出",     "乘以",    "加上", "减去", "格式",
                              "JSON",   "json", "标点",   "分隔",     "按钮",    "菜单", "控件", "状态",
                              "标题",   "选项", "路径",   "不要",     "不用",    "不含", "是否", "几个",
                              "次数",   "之前", "第一个", "最后一个", "最后进入"}))
            return;
        scalar = contains(clause, {"数字", "整数", "数值", "打印", "stdout", "程序输出", "运行结果",
                                   "读回的", "读到的数", "输出值", "计算结果"});
        visits = contains(clause, {"应用名", "应用的名称", "应用的中文名", "应用名称", "应用顺序",
                                   "哪些应用", "访问顺序", "打开顺序", "进入的应用", "实际打开",
                                   "实际访问", "去过的应用", "中文名称", "应用中文名"});
        auto prefix = s.substr(at > 21 ? at - 21 : 0, at > 21 ? 21 : at);
        only = contains(prefix, {"只", "仅", "原样", "直接", "逐字"});
    }
    string grounded(const string &text, const string &out, const string &history) const {
        long long n;
        if ((!scalar && !visits) || (scalar && !integer(out, n)) || (visits && history.empty()))
            return text;
        if (!visits && !history.empty())
            return text;
        if (!scalar && !out.empty())
            return text;
        if (only)
            return scalar ? (visits ? out + " " + history : out) : history;
        if (!visits)
            return text;
        // For free-form replies, replace an inconsistent citation, without
        // adding another generation or issuing any additional tool calls.
        bool matches = true;
        size_t last = 0;
        for (size_t pos = 0;;) {
            auto end = history.find(" → ", pos);
            auto name = history.substr(pos, end - pos);
            auto found = text.find(name, last);
            if (found == string::npos) {
                matches = false;
                break;
            }
            last = found + name.size();
            if (end == string::npos)
                break;
            pos = end + string(" → ").size();
        }
        if (scalar) {
            auto pos = text.find(out);
            auto digit = [&](size_t i) { return i < text.size() && text[i] >= '0' && text[i] <= '9'; };
            if (pos == string::npos || (pos && (digit(pos - 1) || text[pos - 1] == '-')) ||
                digit(pos + out.size()))
                matches = false;
        }
        return matches ? text : (scalar ? "实际输出 " + out + "，" : "") + "已访问 " + history + "。";
    }
    // Projection is limited to a homogeneous list of receipt fields. Rich
    // format requests and ambiguous combinations remain with the model.
    template <class Ledger> static string fields(const Ledger &windows, const string &goal) {
        if (windows.log.empty())
            return {};
        size_t last = string::npos;
        for (const string word : {"列出", "回复", "回答", "报告", "给出", "写出", "列举", "告诉我"}) {
            auto pos = goal.rfind(word);
            if (pos != string::npos && (last == string::npos || last < pos))
                last = pos;
        }
        if (last == string::npos)
            return {};
        auto spec = goal.substr(last);
        if (!contains(goal.substr(0, last), {"只", "仅"}) ||
            !contains(spec, {"标题", "模式", "选中项"}) ||
            contains(spec, {"解释", "原因", "是否",   "比较", "倒序",   "逆序", "额外", "加上",
                            "按钮", "控件", "页码",   "编号", "和应用", "文件", "结果", "第一",
                            "最后", "第二", "第一个", "选项", "不要",   "不用", "不同", "相同",
                            "JSON", "json", "格式",   "英文", "代码",   "逐行", "换行", "竖线",
                            "冒号", "空格", "引号",   "逗号", "箭头"}))
            return {};
        if (windows.log.size() > 1 && !contains(goal, {"顺序", "依次", "各自", "分别", "按序", "逐个"}))
            return {};
        if (contains(spec, {"分隔", "隔开", "隔开来"}) && !contains(spec, {"顿号"}))
            return {};
        bool title = contains(spec, {"标题"}), mode = contains(spec, {"模式"}),
             selected = contains(spec, {"选中项"});
        if (int(title) + int(mode) + int(selected) != 1)
            return {};
        string result;
        for (auto &v : windows.log) {
            auto &value = title ? v.title : mode ? v.mode : v.selection;
            if (value.empty() || value.find_first_of("\n\r") != string::npos)
                return {};
            if (!result.empty())
                result += "、";
            result += value;
        }
        return result;
    }
};
} // namespace runtime66
} // namespace native_agent
