#pragma once
#include "intent.hpp"
#include "../verification/delivery.hpp"

namespace native_agent {
namespace runtime68 {

// A standalone prohibition on running an engine or script can coexist with
// an independent request to inspect a UI. It can only select a narrower
// public-window tool set. Never erase an unscoped prohibition or a condition.
inline string windowOnlyInstruction(const string &text) {
    if (!contains(text, {"不运行", "不执行", "不要运行", "不要执行", "禁止运行", "禁止执行", "无需运行",
                         "无需执行"}) ||
        contains(text, {"如果",     "否则",     "若",         "条件", "假设", "假如", "举例", "解释",
                        "不要操作", "不要打开", "只回答是否", "？",   "?",    "吗",   "例如", "示例",
                        "“",        "「",       "\"",         "复述", "翻译", "原样"}))
        return {};
    string rebuilt;
    bool scoped = false;
    for (size_t p = 0; p < text.size();) {
        size_t stop = text.size(), width = 0;
        for (const string sep : {"，", ",", "。", "；", ";", "\n", "！"}) {
            auto end = text.find(sep, p);
            if (end < stop) {
                stop = end;
                width = sep.size();
            }
        }
        auto part = trim(text.substr(p, stop - p));
        bool constraint = false;
        for (const string verb : {"不运行", "不执行", "不要运行", "不要执行", "禁止运行", "禁止执行",
                                  "无需运行", "无需执行"}) {
            if (part.rfind(verb, 0) != 0)
                continue;
            const auto target = trim(part.substr(verb.size()));
            for (const string noun : {"推理", "模型推理", "本地推理", "模型", "任何模型", "测试程序",
                                      "程序", "代码", "脚本", "命令", "任何命令"})
                if (target == noun)
                    constraint = true;
        }
        if (constraint)
            scoped = true;
        else
            rebuilt += part;
        rebuilt += text.substr(stop, width);
        p = stop + width;
    }
    string safety = rebuilt;
    for (const string word : {"识别", "类别", "分别", "级别", "个别", "区别"})
        for (auto p = safety.find(word); p != string::npos; p = safety.find(word, p + 1))
            safety.replace(p, word.size(), " ");
    if (!scoped ||
        !contains(rebuilt, {"打开", "进入", "点击", "点按", "访问", "核对", "查看", "试选"}) ||
        contains(safety,
                 {"保存", "创建", "执行",   "运行",     "脚本",   "命令", "终端", "上传", "截屏",
                  "截图", "画面", "录音",   "拍摄",     "拍照",   "修改", "删除", "发送", "安装",
                  "亮度", "触摸", "工作区", "输入密码", "麦克风", "录像", "拒绝", "禁止", "不",
                  "别",   "跳过", "排除",   "并非",     "无需",   "请勿", "暂缓"}))
        return {};
    return rebuilt;
}

// A scalar file contract is tied to a named data operand in the same clause.
// It never applies to code, free-form text, or multiple candidate filenames.
inline bool decimalFile(const string &instruction, const string &name) {
    if (name.empty() || program53::isScript(name))
        return false;
    auto clauses = runtime64::delivery::splitClauses(instruction);
    for (size_t end = 0, pos = 0; pos < clauses.size(); pos = end + 1) {
        end = clauses.find('\n', pos);
        if (end == string::npos)
            end = clauses.size();
        const string part = clauses.substr(pos, end - pos);
        if (!contains(part, {"纯数字", "只写数字", "单个非负整数", "一个非负整数"}) ||
            !contains(part, {"写入", "写到", "覆盖", "保存到", "存入", "存为"}) ||
            contains(part, {"每行", "多行", "分别写", "追加", "列数字", "逐行", "不要", "不以", "不写",
                            "禁止", "示例"}))
            continue;
        auto p = part.find(name);
        if (p == string::npos)
            continue;
        auto atom = [](unsigned char ch) {
            return (ch >= 'a' && ch <= 'z') || (ch >= 'A' && ch <= 'Z') || (ch >= '0' && ch <= '9') ||
                   ch == '_' || ch == '.' || ch == '-' || ch == '/';
        };
        if ((p && atom(part[p - 1])) || (p + name.size() < part.size() && atom(part[p + name.size()])))
            continue;
        if (part.find('.') != string::npos &&
            count(part.begin(), part.end(), '.') > count(name.begin(), name.end(), '.'))
            continue;
        return true;
    }
    return false;
}
inline bool decimalValue(const string &body) {
    auto value = body;
    if (!value.empty() && value.back() == '\n')
        value.pop_back();
    if (!value.empty() && value.back() == '\r')
        value.pop_back();
    return !value.empty() && value.find_first_not_of("0123456789") == string::npos;
}

inline string finalText(const string &text) {
    auto response = parse(R"({"choices":[{"finish_reason":"stop","message":{"role":"assistant"}}]})");
    auto choice = cJSON_GetArrayItem(cJSON_GetObjectItemCaseSensitive(response.get(), "choices"), 0);
    auto msg = cJSON_GetObjectItemCaseSensitive(choice, "message");
    cJSON_AddStringToObject(msg, "content", text.c_str());
    return pack(response);
}
} // namespace runtime68
} // namespace native_agent
