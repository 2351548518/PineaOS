#include "../verification/evidence.hpp"
#ifdef NDEBUG
#undef NDEBUG
#endif
#include <cassert>
#include <cstdio>
#include <memory>
using namespace native_agent::evidence63;
static auto parse(const char *s) {
    auto r = std::unique_ptr<cJSON, decltype(&cJSON_Delete)>(cJSON_Parse(s), cJSON_Delete);
    assert(r);
    return r;
}
static Goal goal(const char *message) {
    Goal g;
    g.init(message, true);
    return g;
}
static void browse() {
    for (const char *request :
         {"打开应用，只浏览首页，回到桌面", "进入主界面，列出有哪些可点击的控件，然后返回聊天",
          "打开应用，查看首页的暂停按钮在哪里", "进入应用只看第一屏，不点击也不切换",
          "打开应用后别点按屏幕，读屏后返回", "打开应用，禁止点击任何控件",
          "打开应用，只浏览首页的模式菜单", "打开文字识别，别去点击任何按钮",
          "打开应用，不进行任何操作，回到桌面", "查看首页，别按任何键",
          "打开应用，不能暂停、切换或翻页", "打开应用，查看当前页，不改变任何设置",
          "打开相机，截图但不拍摄", "打开相机，只浏览首页，不点击拍照",
          "打开应用\n不用点击暂停按钮\n回到对话", "打开应用，不要点 按任何按钮，马上退出",
          "打开应用，只看首页的模式切换按钮"}) {
        auto g = goal(request);
        assert(g.readOnly && !g.change && !g.menuOnly && !g.photo && !g.writeLevel &&
               g.targetLevel < 0);
    }
    auto g = goal("打开相机，截图但不拍照，回到聊天");
    assert(g.readOnly && g.chat && !g.previewOnly);
    for (const char *request :
         {"只打开模式列表，然后返回", "仅展开模式菜单，不切换模式", "仅查看模式列表再返回首页",
          "打开模式列表，不点击任何选项", "仅查看选择列表，保留原模式"}) {
        auto menu = goal(request);
        assert(menu.menuOnly && menu.change && !menu.readOnly && !menu.previewOnly);
    }
    for (const char *request :
         {"打开应用，点按暂停然后恢复", "进入应用，查看首页后点击暂停", "展开模式列表，切换模式",
          "暂停识别后继续识别", "打开文字识别点击暂停"}) {
        auto action = goal(request);
        assert(action.change && !action.readOnly && !action.menuOnly);
    }
    auto level = goal("打开设置查看亮度，不要调整");
    assert(level.readLevel && !level.writeLevel && !level.readOnly && level.targetLevel < 0);
    assert(!goal("打开设置把亮度调到70%").readOnly);
    assert(!goal("打开相机拍一张照片").readOnly);
    g.init("打开相机拍照", false);
    assert(!g.photo && !g.readOnly && !g.chat && !g.change);
}
int main() {
    browse();
    for (auto task : {"打开相机", "打开相机不拍照", "打开相机拍照模式", "请勿拍照", "等我按快门",
                      "支持拍照吗", "取消拍照", "不要拍照", "如何拍照", "能否打开相机拍照",
                      "不需要拍照", "拍照是什么意思", "不要打开相机拍照"}) {
        assert(!goal(task).photo);
    }
    assert(goal("打开相机").previewOnly);
    for (auto task : {"如果亮度低就将亮度调整到70%", "把亮度调整到70%，再调到60%", "不要把亮度调到70%",
                      "亮度调至5%", "请问亮度调到50%好吗", "亮度改成110%", "亮度设为70.3%"})
        assert(goal(task).targetLevel < 0);
    assert(goal("打开设置把亮度调到70%，返回桌面摸宠物").targetLevel == 70);
    assert(goal("打开相机拍照").photo && !goal("打开相机拍照").view);
    assert(goal("请打开相机 拍一张照片之后打开相册 查看照片").view);
    assert(goal("请拍两张照片").multiple);
    assert(!goal("拍一张照片保存到相册").view);
    Photo p;
    auto paused = parse(R"({"app":"camera","paused":true,"rev":3})");
    auto resumed = parse(R"({"app":"camera","paused":false,"rev":4})");
    assert(!p.accept(paused.get(), "camera") && !p.accept(resumed.get(), "camera"));
    assert(!p.missing(false).empty() && p.outcome(true) == "missed");
    p.begin("0123456789abcdef");
    assert(p.outcome(true) == "check");
    bool rejected = false;
    try {
        p.begin("0123456789abcdea");
    } catch (const std::invalid_argument &) {
        rejected = true;
    }
    assert(rejected);
    auto other = parse(R"({"app":"camera","photo":"0123456789abcdee","saved":true,"indexed":true})");
    auto fake = parse(R"({"app":"camera","photo":"0123456789abcdef","saved":"true","indexed":true})");
    assert(!p.accept(other.get(), "camera") && !p.accept(fake.get(), "camera"));
    auto saved = parse(R"({"app":"camera","photo":"0123456789abcdef","saved":true,"indexed":false})");
    assert(p.accept(saved.get(), "camera") && !p.missing(false).empty() && p.outcome(true) == "check");
    auto indexed = parse(R"({"app":"photos","photo":"0123456789abcdef","saved":true,"indexed":true})");
    assert(p.accept(indexed.get(), "photos") && p.missing(false).empty() && !p.missing(true).empty());
    assert(!p.accept(indexed.get(), "photos", true));
    auto rendered = parse(
        R"({"app":"photos","photo":"0123456789abcdef","saved":true,"indexed":true,"displayed":true})");
    assert(p.accept(rendered.get(), "photos", true) && p.missing(true).empty() &&
           p.outcome(true) == "photo");
    assert(Goal::level("67%") == 67 && Goal::level("120%") == -1 && Goal::level("1%2") == -1);
    auto level = goal("打开设置把亮度调整到70%");
    assert(!level.levelProblem(70, false).empty() && !level.levelProblem(69, true).empty() &&
           level.levelProblem(70, true).empty());
    puts(
        "PASS browse-only, negative controls, menu navigation, shutter, preview, single image proof, readback");
}
