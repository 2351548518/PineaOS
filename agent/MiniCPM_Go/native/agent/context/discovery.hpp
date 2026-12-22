#pragma once
#include "../tools/screen.hpp"

namespace native_agent {
namespace runtime70 {
// Match only an imperative with an unresolved application operand. The
// language model, not this guard, maps a described function to its package.
struct Discovery {
    bool choosing = false;
    static bool requested(const string &user, const evidence63::Goal &limits) {
        if (!limits.denied.empty() || limits.photo || limits.view || limits.pet || limits.change ||
            limits.conditional || limits.readLevel || limits.writeLevel || user.size() > 640)
            return false;
        auto text = nav53::nonImperativeNames(user);
        evidence63::Interaction grant(text);
        if (grant.noLaunch ||
            contains(text,
                     {"假设",   "假如",     "如果",     "举例",   "例如",     "比方",     "比如",
                      "解释",   "复述",     "翻译",     "怎么",   "如何",     "能否",     "是否",
                      "可以吗", "能不能",   "可不可以", "我要是", "能打开吗", "先问",     "问我",
                      "先别",   "先不",     "等我",     "征求",   "确认后",   "暂缓",     "取消",
                      "教程",   "只说",     "讨论",     "写入",   "保存",     "执行命令", "运行脚本",
                      "终端",   "上传",     "截屏",     "截图",   "快门",     "删除",     "安装包",
                      "重启",   "拨打",     "发送到",   "依次",   "逐个",     "分别进入", "再打开",
                      "再进入", "然后打开", "然后进入", "各个",   "所有应用", "全部应用", "文件夹",
                      "://",    "/",        "\\"}))
            return false;
        if (!contains(user, {"软件", "应用", "工具", "功能", "APP", "App", "app", "界面", "页面",
                             "首页", "主页", "标题", "程序"}))
            return false;
        auto raw = trim(grant.positive);
        // Require an affirmative navigation clause, not a substring of a
        // quoted, deferred or descriptive sentence. A preceding clause can
        // describe the requested capability without being an imperative.
        if (contains(text,
                     {"不执行", "先别", "不要操作", "不要实际", "不实际", "不许",   "别打开", "禁止",
                      "请勿",   "以后", "稍后",     "明天",     "分钟后", "小时后", "过会",   "稍等",
                      "等到",   "下次", "再帮",     "将来",     "举个",   "句子",   "演示",   "例子",
                      "假定",   "听说", "打算",     "如果",     "若",     "否则",   "？",     "?"}))
            return false;
        size_t start = string::npos;
        for (size_t i = 0; i < raw.size();) {
            auto end = raw.find('\n', i);
            string clause = trim(raw.substr(i, end - i));
            for (const string prefix :
                 {"麻烦", "请", "你", "帮我", "给我", "替我", "现在", "直接", "实际", "先", "去"})
                if (clause.rfind(prefix, 0) == 0)
                    clause = trim(clause.substr(prefix.size()));
            for (const string verb :
                 {"打开", "启动", "进入", "访问", "点开", "前往", "调出", "进去", "带我去"}) {
                if (clause.rfind(verb, 0) != 0)
                    continue;
                if (start != string::npos)
                    return false;
                start = raw.find(clause, i);
                break;
            }
            if (end == string::npos)
                break;
            i = end + 1;
        }
        if (start == string::npos)
            return false;
        if (contains(raw, {"吗", "能否", "可否", "不必", "打开过", "打开了", "打开失败", "进入了",
                           "打不开", "之前", "除非", "但凡", "暂时别", "不准", "想知道", "是否", "指令",
                           "命令行", "禁止进入"}))
            return false;
        // Do not interpret an application named in an explanation as an
        // operative target. Ambiguous navigation never widens the grant.
        auto clause = raw.substr(start);
        clause = clause.substr(0, clause.find('\n'));
        return !contains(clause, {"？", "?", "需要打开", "该打开", "建议打开", "请勿", "哪一款", "哪款",
                                  "哪一个", "哪些应用", "哪个应用"});
    }
    static string instruction() {
        return "本轮只按用户所述用途找一个应用并浏览其首页。根据环境清单理解用途，选择具体应用，不要遍历清单。"
               "只有唯一匹配且其 ID 在 open_app 枚举中才可打开它。多项接近、找不到、未获许可或需求不清时，"
               "只调用 go_ask 指出可能的名称并请用户说明。不可用相似但用途不同的应用代替。打开后依据实际回执回答，"
               "未读到的页面内容不得臆测。用户要求的格式优先。";
    }
    void start(screen51::Display &display, const board_env::Snapshot &env = board_env::current()) {
        auto choices = env.browseCandidates();
        if (choices.empty()) {
            display.intent.denied = "本次没有可核实的应用目录，未打开应用。请提供明确的应用名。";
            return;
        }
        display.names = move(choices);
        display.intent.readOnly = true;
        display.askedPicture = false;
        choosing = true;
    }
    void bind(screen51::Display &display, const string &target) {
        auto it = display.names.find(target);
        check(choosing && display.intent.readOnly && it != display.names.end(),
              "目标不在本轮可浏览范围");
        auto selected = *it;
        display.names.clear();
        display.names.insert(selected);
        choosing = false;
    }
};
} // namespace runtime70
} // namespace native_agent
