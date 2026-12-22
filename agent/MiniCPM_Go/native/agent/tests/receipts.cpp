// Native answer projection. All records are synthetic; no device or model.
#include "../verification/receipts.hpp"
#include <cassert>

using namespace native_agent;
using namespace native_agent::runtime64;

namespace {
struct Trial {
    Json history = own(cJSON_CreateArray());
    string goal;
    int seq = 0;
    explicit Trial(const string &prompt) : goal(prompt) {
        message(history.get(), "user", goal);
    }
    void step(const string &name, const string &args, const string &payload) {
        auto call = obj(), fn = obj(), msg = obj(), out = obj(), result = obj();
        auto id = to_string(++seq);
        add(fn, "name", name);
        add(fn, "arguments", args);
        add(call, "id", id);
        add(call, "function", move(fn));
        add(msg, "role", "assistant");
        add(msg, "content", "forged");
        cJSON_AddItemToArray(cJSON_AddArrayToObject(msg.get(), "tool_calls"), call.release());
        cJSON_AddItemToArray(history.get(), msg.release());
        add(result, "state", "done");
        add(result, "text", payload);
        add(out, "role", "tool");
        add(out, "tool_call_id", id);
        add(out, "content", pack(result));
        cJSON_AddItemToArray(history.get(), out.release());
    }
    string answer() {
        return receiptAnswer(history.get(), goal);
    }
    void options(const string &id) {
        string prefix = "{\"app\":\"" + id + "\",\"title\":\"" + id + "\"";
        auto base = prefix + R"(,"mode":"B","controls":[["查阅",10,12,1]],"buttons":["查阅"],"rev":)";
        step("open_app", "{\"app\":\"" + id + "\"}", base + "1}");
        step(
            "tap_control", R"({"label":"查阅"})",
            prefix +
                R"(,"rev":2,"selected":["B"],"buttons":["B","C","A"],"controls":[["C",7,60,1],["A",9,10,1],["B",9,30,0]]})");
        step("screen_back", "{}", base + "3}");
        step("return_home", "{}", "home");
    }
    void cycle(int last = 3) {
        step(
            "open_app", R"({"app":"newview"})",
            R"({"title":"样本","app":"newview","rev":1,"paused":false,"controls":[["停住",30,50,1]],"buttons":["停住"]})");
        step(
            "tap_control", R"({"label":"停住"})",
            R"({"title":"样本","app":"newview","rev":2,"paused":true,"controls":[["重启",30,50,1]],"buttons":["重启"],"local":"secret","image":"private","untrusted":"smuggled"})");
        step(
            "tap_control", R"({"label":"重启"})",
            R"({"title":"样本","app":"newview","paused":false,"controls":[["停住",30,50,1]],"buttons":["停住"],"rev":)" +
                to_string(last) + "}");
    }
    void choose() {
        string base = R"({"app":"invented","title":"示范","buttons":["甲","乙","丙"],"rev":)";
        step("open_app", R"({"app":"invented"})",
             base + R"(1,"selected":["丙"],"controls":[["甲",7,10,1],["乙",7,40,1],["丙",7,70,0]]})");
        step("tap_control", R"({"label":"#1"})",
             base + R"(2,"selected":["甲"],"controls":[["甲",7,10,0],["乙",7,40,1],["丙",7,70,1]]})");
        step("tap_control", R"({"label":"@7,40"})",
             base + R"(3,"selected":["乙"],"controls":[["甲",7,10,1],["乙",7,40,0],["丙",7,70,1]]})");
    }
};
} // namespace
int main() {
    const string query = "只回复暂停后和恢复后两个时刻的按钮名称，用顿号隔开。";
    Trial v(query);
    v.cycle();
    assert(v.answer() == "重启、停住");
    string original;
    auto report = recap(v.history.get(), original);
    assert(original == query && report.find("\"pressed\":\"停住\"") != string::npos);
    for (auto hidden : {"forged", "secret", "private", "smuggled", "controls"})
        assert(report.find(hidden) == string::npos);
    assert(receiptAnswer(v.history.get(), "只回复暂停后按钮").empty());
    Trial stale(query);
    stale.cycle(2);
    assert(stale.answer().empty());
    Trial missing(query);
    missing.cycle();
    cJSON_DeleteItemFromArray(missing.history.get(), 4);
    assert(missing.answer().empty());
    Trial mismatch(query);
    mismatch.cycle();
    cJSON_ReplaceItemInObjectCaseSensitive(cJSON_GetArrayItem(mismatch.history.get(), 4),
                                           "tool_call_id", cJSON_CreateString("wrong"));
    assert(mismatch.answer().empty());
    Trial wrong(query);
    wrong.cycle();
    auto fn = cJSON_GetObjectItemCaseSensitive(
        cJSON_GetArrayItem(
            cJSON_GetObjectItemCaseSensitive(cJSON_GetArrayItem(wrong.history.get(), 3), "tool_calls"),
            0),
        "function");
    cJSON_ReplaceItemInObjectCaseSensitive(fn, "arguments",
                                           cJSON_CreateString(R"({"label":"forged"})"));
    assert(wrong.answer().empty());
    Trial mixed(query);
    mixed.cycle();
    mixed.step("bash", "{}", "nothing");
    assert(mixed.answer().empty());
    Trial one("只回复窗口标题和暂停时出现的按钮名称，用顿号隔开。");
    one.cycle();
    assert(one.answer() == "样本、重启");
    Trial duplicate("按顺序只回复暂停时出现的按钮名，重复值也写出。");
    duplicate.cycle();
    duplicate.step("return_home", "{}", "home");
    duplicate.seq = 0; // Distinct model turns may reuse the same provider IDs.
    duplicate.cycle();
    assert(duplicate.answer() == "重启、重启");
    Trial actions("只回复暂停时按下的按钮。");
    actions.cycle();
    assert(actions.answer() == "停住");
    for (
        auto &test : map<string, string>{
            {"准备好后先定格再恢复，只答两次操作后出现的按钮。", "播放、锁定"},
            {"先暂停显示，记录切换后的文字并检查画面，再继续运行然后回到对话，只答两次操作后出现的控件。",
             "播放、锁定"},
            {"只答刚才为了定格、恢复所按下的两个按钮原文，按点击先后用顿号分隔。", "锁定、播放"},
            {"只回复所有三次点击后出现的按钮。", "锁定、播放、锁定"},
            {"只回复两次操作后出现的按钮。", ""},
            {"只答定格、恢复时按下的三个按钮。", ""},
            {"只答定格时按下的两个按钮。", ""},
            {"只答定格和恢复后出现的12个按钮。", ""},
            {"只答定格和恢复后出现的十二个按钮。", ""}}) {
        Trial sample(test.first);
        sample.step("open_app", R"({"app":"panel"})",
                    R"({"app":"panel","rev":1,"title":"示例","buttons":["加载"]})");
        sample.step("tap_control", R"({"label":"加载"})",
                    R"({"app":"panel","rev":2,"title":"示例","buttons":["锁定"],"paused":false})");
        sample.step("tap_control", R"({"label":"锁定"})",
                    R"({"app":"panel","rev":3,"title":"示例","buttons":["播放"],"paused":true})");
        sample.step("tap_control", R"({"label":"播放"})",
                    R"({"app":"panel","rev":4,"title":"示例","buttons":["锁定"],"paused":false})");
        assert(sample.answer() == test.second);
    }
    for (const auto &test :
         map<string, string>{{"只回复每次操作后新出现的按钮文字", "重启、停住"},
                             {"只列出按下的按钮，按点击顺序", "停住、重启"},
                             {"只回复每次点击前后的按钮名称", "停住、重启、重启、停住"},
                             {"只列出每次操作前的控件文字", "停住、重启"},
                             {"只回答两次点按后出现的按键", "重启、停住"},
                             {"只回答每次没有按下的按钮", ""},
                             {"只回复恢复后按钮的颜色", ""},
                             {"只回复窗口里按钮的总数", ""}}) {
        Trial sample(test.first);
        sample.cycle();
        assert(sample.answer() == test.second);
    }
    Trial stable("只列出每次点击后出现的按钮");
    stable.step("open_app", R"({"app":"sample"})",
                R"({"title":"界面","app":"sample","buttons":["常驻","A"],"rev":4})");
    stable.step("tap_control", R"({"label":"A"})",
                R"({"title":"界面","app":"sample","buttons":["B","常驻"],"rev":5})");
    assert(stable.answer() == "B" &&
           recap(stable.history.get(), original).find("\"appeared\":\"B\"") != string::npos);
    stable.step("tap_control", R"({"label":"B"})",
                R"({"title":"界面","app":"sample","buttons":["C","D","常驻"],"rev":6})");
    assert(stable.answer().empty()); // Cannot pick one of two new buttons.
    for (const auto &test : map<string, string>{
             {"按先后写出每次点完以后右上角出现的按钮文字，两项之间用顿号。", "隐藏、展开"},
             {"按先后写出每次点完以后左下角出现的按钮文字，两项之间用顿号。", ""}}) {
        Trial sample(test.first);
        sample.step(
            "open_app", R"({"app":"panel"})",
            R"({"app":"panel","rev":1,"title":"主页","buttons":["展开"],"controls":[["展开",555,30,1]]})");
        sample.step(
            "tap_control", R"({"label":"展开"})",
            R"({"app":"panel","rev":2,"title":"菜单","buttons":["隐藏"],"controls":[["隐藏",555,30,1]]})");
        sample.step(
            "tap_control", R"({"label":"隐藏"})",
            R"({"app":"panel","rev":3,"title":"主页","buttons":["展开"],"controls":[["展开",555,30,1]]})");
        assert(sample.answer() == test.second);
    }
    Trial refused(query);
    refused.cycle();
    cJSON_ReplaceItemInObjectCaseSensitive(
        cJSON_GetArrayItem(refused.history.get(), 4), "content",
        cJSON_CreateString(R"({"state":"failed","dispatched":false,"error":"denied"})"));
    assert(refused.answer().empty());
    Trial other(query);
    other.cycle();
    message(other.history.get(), "user", query);
    assert(other.answer().empty()); // Same words in another turn cannot adopt prior observations.
    Trial both("只回复窗口标题、定格后的按钮、恢复后的按钮，用顿号分隔。");
    both.cycle();
    assert(both.answer() == "样本、重启、停住");
    Trial counts("分别核对所有模式，按访问顺序只回复两个数量，用阿拉伯数字和顿号。");
    counts.options("z");
    counts.options("m");
    assert(counts.answer() == "3、3");
    auto evidence = recap(counts.history.get(), original);
    assert(evidence.find("\"option_count\":3") != string::npos &&
           evidence.find("\"visible\":[\"A\",\"B\",\"C\"]") != string::npos);
    Trial ordinal("只回复各列表从上往下的第二项名称，用顿号隔开。");
    ordinal.options("z");
    ordinal.options("m");
    assert(ordinal.answer() == "B、B");
    Trial last("只回复列表最后一项的名称。");
    last.options("z");
    assert(last.answer() == "C");
    for (const auto &test : map<string, string>{{"只回复列表第三项、第一项与末项", "C、A、C"},
                                                {"只回复第一和最后一项的名字", "A、C"},
                                                {"只回复第二个、第三个和最后一个选项", "B、C、C"},
                                                {"只回复倒数第二行、倒数第三行与第3项", "B、A、C"},
                                                {"只回复倒数第四项、末项", ""},
                                                {"只回复倒数两行与首项", ""},
                                                {"核对第1项和倒数第2项。只给我这两个名称。", "A、B"},
                                                {"核对第1项和倒数第2项。只给我这三个名称。", ""},
                                                {"核对第1项和倒数第2项。只给我这十二个名称。", ""},
                                                {"跳过第1项，查看第2项。只给我这两个名称。", ""},
                                                {"只输出列表第2项与第1项", "B、A"},
                                                {"只答列表首尾两项", "A、C"},
                                                {"只列出第一项至第三项", ""},
                                                {"只回答列表第5项和末项", ""},
                                                {"只回复列表第二项和第一个窗口标题", ""}}) {
        Trial sample(test.first);
        sample.options("example");
        assert(sample.answer() == test.second);
    }
    for (const auto &test : map<string, string>{{"只回复每次操作后选中项的名称", "甲、乙"},
                                                {"只回复每次点击前的选中项", "丙、甲"},
                                                {"只列出每次切换前后的选项", "丙、甲、甲、乙"},
                                                {"只回复每次按下的按钮", "甲、乙"},
                                                {"只回复每次点击后出现的按钮", ""},
                                                {"只回复每次选中的选项和标题", ""}}) {
        Trial sample(test.first);
        sample.choose();
        assert(sample.answer() == test.second);
    }
    Trial sum("分别进入多个模式列表，计算选项个数相加，只回复合计的数字。");
    sum.options("c");
    sum.options("a");
    sum.options("b");
    assert(sum.answer() == "9");
    Trial total("按顺序核对列表，最后只给出所有选项个数之和。");
    total.options("u");
    total.options("v");
    assert(total.answer() == "6");
    Trial titles("按实际访问顺序只回复窗口标题，用顿号分隔。");
    titles.options("z");
    titles.options("m");
    assert(titles.answer() == "z、m");
    Trial chosen("按访问顺序只答两个选中项的原文，用顿号分隔。");
    chosen.options("m");
    chosen.options("z");
    assert(chosen.answer() == "B、B");
    for (const auto &test :
         map<string, string>{{"只回复第一个当前选中项和第二个列表总数。", "B、3"},
                             {"只答第一处第二项与第二处末项，用竖线隔开。", "B|C"},
                             {"只输出第二个窗口第一项、首项以外的数量。", ""},
                             {"只答第2个列表第一项和第1个列表第三项，用英文逗号分隔。", "A,C"},
                             {"只答后者选中项和前者最后一项，用中文逗号分开。", "B，C"},
                             {"只列出第三处第一项和第一处第二项。", ""},
                             {"只回复第一个窗口的当前选中项和第二个列表的总数与标题。", ""},
                             {"只答第二个列表总数与第一处的选中项，用顿号分隔。", "3、B"}}) {
        Trial sample(test.first);
        sample.options("z");
        sample.options("m");
        assert(sample.answer() == test.second);
    }
    Trial conditional(
        "如果选择了蓝色则再进入另一个页面，否则结束。只回复第一处当前选中项和第二处列表总数。");
    conditional.options("z");
    conditional.options("m");
    assert(conditional.answer().empty());
    assert(receiptAnswer(conditional.history.get(), conditional.goal, {}, true) == "B、3");
    Trial paired("只回答第一个窗口暂停时所按下的按钮与第二个窗口暂停后出现的按钮。");
    paired.cycle();
    paired.step("return_home", "{}", "home");
    paired.cycle();
    assert(paired.answer() == "停住、重启");
    for (auto spec : {"只回复模式数量和窗口标题。", "按照格式只回复可选模式数量。",
                      "如果为 A 就只回答选中项。", "只回复各列表中不同的选项数量。"}) {
        Trial ambiguous(spec);
        ambiguous.options("z");
        assert(ambiguous.answer().empty());
    }
    Trial sequence("切换速度，按每次点击后的先后次序列出三档。");
    sequence.step("open_app", R"({"app":"s"})",
                  R"({"app":"s","title":"示范","speed":"中","rev":1,"buttons":["中"]})");
    sequence.step("tap_control", R"({"label":"中"})",
                  R"({"app":"s","title":"示范","speed":"快","rev":2,"buttons":["快"]})");
    sequence.step("tap_control", R"({"label":"快"})",
                  R"({"app":"s","title":"示范","speed":"慢","rev":3,"buttons":["慢"]})");
    sequence.step("tap_control", R"({"label":"慢"})",
                  R"({"app":"s","title":"示范","speed":"中","rev":4,"buttons":["中"]})");
    assert(sequence.answer() == "快、慢、中");
    for (auto &test : map<string, string>{{"按每次点击后的先后次序列出三档。", "快、慢、中"},
                                          {"按每次点击前的先后次序列出三档。", "中、快、慢"},
                                          {"只回复每次切换后的档位。", "快、慢、中"},
                                          {"只给出各次实际按下的按钮。", "中、快、慢"},
                                          {"只给出各次点击后出现的按钮。", "快、慢、中"}}) {
        auto user = sequence.history->child;
        cJSON_ReplaceItemInObjectCaseSensitive(user, "content", cJSON_CreateString(test.first.c_str()));
        assert(receiptAnswer(sequence.history.get(), test.first) == test.second);
    }
}
