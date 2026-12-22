// No board services, sensors, network, or model calls.
#include "../tools/screen.hpp"
#include <cassert>
using namespace native_agent;
using W = runtime65::Windows;
static W::Names names = {{"a", "甲站"}, {"b", "乙站"}};
static void step(W &w, string app, int rev, string op, string label, string data) {
    auto page = parse("{\"app\":\"" + app + "\",\"rev\":" + to_string(rev) + "," + data + "}");
    if (op == "open")
        w.entered(app, rev);
    if (op == "tap")
        w.record(app, rev);
    w.observe(app, op, label, page.get());
}
static void expectBlocked(W &w, string app, string label, string title, bool deny) {
    auto pg = parse("{\"app\":\"" + app + "\",\"title\":\"" + title + "\"}");
    assert(w.guard(app, label, pg.get()).empty() != deny);
}
template <class F> static void invalid(F f) {
    try {
        f();
        assert(false);
    } catch (const invalid_argument &) {
    }
}
int main() {
    const string live = R"("title":"取景","paused":false)";
    const string frozen = R"("title":"取景","paused":true)";
    for (string goal :
         {"先打开甲站，歇一会，恢复显示后再进入乙站，暂停一下再继续。",
          "依次打开甲站和乙站，分别暂停再恢复。", "先到甲站，接着到乙站。每一站都暂停后继续。",
          "先问我甲站和乙站谁在前，两边都定格再恢复。"}) {
        W w;
        w.bind(goal, names, true, false, false);
        assert(w.changes.size() == 2);
        for (auto &kv : names) {
            auto id = kv.first;
            step(w, id, 1, "open", "", live);
            assert(!w.gap(id, names).empty() && !w.explicitPlan());
            step(w, id, 2, "tap", "暂停", frozen);
            assert(!w.gap(id, names).empty());
            expectBlocked(w, id, "继续", "取景", false);
            step(w, id, 3, "tap", "继续", live);
            assert(w.gap(id, names).empty());
            expectBlocked(w, id, "暂停", "取景", true);
        }
        assert(w.explicitPlan());
        auto frame = obj();
        w.save(frame.get());
        W copy;
        copy.bind(goal, names, true, false, false);
        copy.restore(frame.get(), names, {"a", "b"});
        assert(copy.explicitPlan());
        auto visits = cJSON_GetObjectItemCaseSensitive(frame.get(), "visits65");
        auto trail = cJSON_GetObjectItemCaseSensitive(visits->child, "proof68");
        cJSON_DeleteItemFromArray(trail, 2);
        invalid([&] {
            W bad;
            bad.bind(goal, names, true, false, false);
            bad.restore(frame.get(), names, {"a", "b"});
        });
    }
    W::Names single = {{"a", "甲站"}};
    W count;
    count.bind("打开甲站，暂停再恢复，两轮。", single, true, false, false);
    step(count, "a", 1, "open", "", live);
    for (int rev : {2, 4}) {
        step(count, "a", rev, "tap", "暂停", frozen);
        step(count, "a", rev + 1, "tap", "继续", live);
        assert(count.gap("a", single).empty() == (rev == 4));
    }
    W wrong;
    wrong.bind("打开甲站，暂停再继续", single, true, false, false);
    step(wrong, "a", 1, "open", "", live);
    step(wrong, "a", 2, "tap", "别页", R"("title":"旁页","paused":false)");
    assert(!wrong.gap("a", single).empty());
    invalid([&] { step(wrong, "b", 3, "tap", "继续", live); });
    W drill;
    drill.bind("在甲站进入铃声页，读出标题后退回甲站主页。接着在乙站点击排序，恢复原排序。", names,
               true, false, false);
    string main = R"("title":"主界面","controls":[["铃声",11,44,1],["语言",11,99,1]])";
    step(drill, "a", 1, "open", "", main);
    assert(!drill.gap("a", names).empty());
    expectBlocked(drill, "a", "语言", "主界面", true);
    expectBlocked(drill, "a", "铃声", "主界面", false);
    step(drill, "a", 2, "tap", "铃声", R"("title":"铃声")");
    assert(!drill.gap("a", names).empty());
    step(drill, "a", 3, "back", "", main);
    expectBlocked(drill, "a", "语言", "主界面", true);
    assert(drill.gap("a", names).empty());
    step(drill, "b", 1, "open", "", R"("title":"乙站","sort":"上")");
    step(drill, "b", 2, "tap", "上", R"("title":"乙站","sort":"下")");
    assert(!drill.gap("b", names).empty());
    step(drill, "b", 3, "tap", "下", R"("title":"乙站","sort":"上")");
    assert(drill.explicitPlan());
    const string picker =
        R"("title":"菜单","selected":["暖"],"controls":[["暖",10,10,0],["冷",10,60,1]])";
    const string mode = R"("title":"主页","mode":"暖")";
    W menu;
    menu.bind("打开甲站，点击选择模式，试选冷，切换后再改回原模式。", single, true, false, false);
    step(menu, "a", 1, "open", "", mode);
    step(menu, "a", 2, "tap", "选择模式", picker);
    step(menu, "a", 3, "back", "", mode);
    assert(!menu.gap("a", single).empty());
    step(menu, "a", 4, "tap", "选择模式", picker);
    step(menu, "a", 5, "tap", "冷", R"("title":"主页","mode":"冷")");
    assert(!menu.gap("a", single).empty());
    step(menu, "a", 6, "tap", "选择模式",
         R"("title":"菜单","selected":["冷"],"controls":[["冷",0,0,0]])");
    step(menu, "a", 7, "tap", "暖", mode);
    assert(menu.explicitPlan());
    W view;
    view.bind("打开甲站和乙站，各点击选择模式，读取列表后返回首页，保留原模式。", names, true, false,
              false);
    for (auto &kv : names) {
        step(view, kv.first, 1, "open", "", mode);
        step(view, kv.first, 2, "tap", "选择模式", picker);
        assert(!view.gap(kv.first, names).empty());
        step(view, kv.first, 3, "back", "", mode);
        assert(view.gap(kv.first, names).empty());
    }
    assert(view.explicitPlan());
    for (string op : {"关闭模式菜单", "收起列表", "退出菜单", "关掉列表"}) {
        W inspect;
        inspect.bind("打开甲站，点开选择模式，查看第三项名称，" + op + "，回到聊天。", single, true,
                     false, false);
        step(inspect, "a", 1, "open", "", mode);
        step(inspect, "a", 2, "tap", "选择模式", picker);
        assert(!inspect.gap("a", single).empty());
        expectBlocked(inspect, "a", "冷", "菜单", true);
        W changed = inspect;
        step(changed, "a", 3, "tap", "冷", R"("title":"主页","mode":"冷")");
        assert(!changed.gap("a", single).empty());
        step(inspect, "a", 3, "back", "", mode);
        assert(inspect.gap("a", single).empty());
    }
    W distributed;
    distributed.bind("请依次比较甲站与乙站。每个窗口都要点开选择模式，看完退回首页。", names, false,
                     false, false, true);
    assert(distributed.changes.size() == 2 && distributed.plans.at("a").list &&
           distributed.plans.at("b").list);
    W clarifying;
    clarifying.bind("甲站和乙站需要先问我顺序。每次点开模式列表，读完关闭菜单。", names, true, false,
                    false, true);
    for (auto id : {"a", "b"})
        assert(clarifying.plans.at(id).list && clarifying.plans.at(id).parent);
    for (string longer : {"导航扩展", "离线导航", "离线导航扩展"}) {
        W::Names related = {{"short", "导航"}, {"long", longer}};
        for (bool reverse : {false, true}) {
            const string first = reverse ? "long" : "short", second = reverse ? "short" : "long";
            W scoped;
            scoped.bind("先打开" + related.at(first) + "，暂停再恢复。然后再进入" + related.at(second) +
                            "，点击选择模式后返回首页。",
                        related, true, false, false);
            assert(scoped.order == vector<string>({first, second}));
            assert(scoped.plans.at(first).pause && !scoped.plans.at(first).list);
            assert(scoped.plans.at(second).list && !scoped.plans.at(second).pause);
        }
        assert(W::mentionsIn("只去" + longer, related).empty());
    }
    assert(W::mentionsIn("去甲乙丙", {{"a", "甲乙"}, {"b", "乙丙"}}).empty());
    assert(W::mentionsIn("只去面板", {{"a", "面板"}, {"b", "面板"}}).empty());
    W repeated;
    repeated.bind(
        "请核对甲站和乙站，先问我哪个在前。在甲站点击铃声并返回首页。在乙站进入选择模式后返回首页。",
        names, true, false, false);
    assert(repeated.changes.size() == 2 && !repeated.plans.at("a").list && repeated.plans.at("b").list);
    assert(repeated.plans.at("a").requested("铃声") && !repeated.plans.at("b").requested("铃声"));
    for (string report :
         {"返回对话时只列出还原后的甲站类别和乙站列表从上往下第二项，用顿号分开。",
          "最终仅输出暂停后的乙站名称和甲站选项。", "只回复乙站和甲站各自的暂停按钮。"}) {
        W mixed;
        mixed.bind("请依次进入甲站和乙站。在甲站的类别栏试选冷，再切回进入时的类别，只操作类别栏。"
                   "到乙站后点选择模式，看一眼列表再退回主页，保留原选项。" +
                       report,
                   names, true, false, false);
        assert(mixed.plans.at("a").cycle && !mixed.plans.at("a").pause);
        assert(!mixed.plans.at("b").cycle && !mixed.plans.at("b").pause && mixed.plans.at("b").list);
        step(mixed, "a", 1, "open", "", mode);
        step(mixed, "a", 2, "tap", "冷", R"("title":"主页","mode":"冷")");
        assert(!mixed.gap("a", names).empty());
        step(mixed, "a", 3, "tap", "暖", mode);
        step(mixed, "b", 1, "open", "", mode);
        step(mixed, "b", 2, "tap", "选择模式", picker);
        assert(!mixed.gap("b", names).empty());
        step(mixed, "b", 3, "back", "", mode);
        assert(mixed.gap("b", names).empty() && mixed.explicitPlan());
        expectBlocked(mixed, "b", "选择模式", "主页", true);
    }
    W guarded;
    guarded.bind("如果甲站已暂停就打开乙站", names, true, false, true);
    assert(!guarded.explicitPlan() && guarded.plans.empty());
    W quote;
    quote.bind("解释「在甲站点击暂停」", single, true, false, false);
    assert(quote.plans.empty());
    W no;
    no.bind("打开甲站，禁止点击暂停。", single, false, false, true);
    assert(no.changes.empty() && !no.explicitPlan());
    puts(
        "PASS 68: per-visit evidence, pause/restore, repeated cycles, page scope, mode proof, checkpoint validation");
}
