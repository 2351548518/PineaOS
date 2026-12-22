// Offline checks for the real dynamic tool surface. No service, app, file,
// camera, network or hardware requests are issued.
#include "../tools/screen.hpp"
#include <cassert>
using namespace native_agent;
using screen51::Display;
static Display observed(const string &goal) {
    Display d;
    d.init(goal, !nav53::informationOnly(goal));
    d.app = "camera";
    d.visited.insert("camera");
    d.title = d.rootTitle = "相机";
    d.view =
        R"({"app":"camera","title":"相机","paused":false,"preview":true,"buttons":["暂停"],"controls":[["暂停",535,47,1]],"rev":2})";
    return d;
}
int main() {
    for (auto task : {"打开设置，只看首页，不打开相机", "不进入跑分", "打开跑分，不 启 动 设置",
                      "若检查成功就拍照", "如果条件成立，就打开相机拍照", "拍一张，否则返回桌面"}) {
        Display d;
        d.init(task, true);
        assert(!d.intent.denied.empty() && !d.enabled() && !d.allow("open_app") && !d.intent.photo);
        auto tools = own(cJSON_CreateArray());
        d.offer(tools.get());
        assert(cJSON_GetArraySize(tools.get()) == 0);
        d.app = "camera";
        d.view = R"({"paused":false,"preview":true})";
        assert(!d.allow("take_photo"));
    }
    for (const string restriction :
         {"别上传", "别 上 传", "请勿联网", "不联网", "仅在本地", "不要上传", "不外传"}) {
        string task = restriction + "，用视觉模型查看图片并听一下语音，打开设置截图";
        Display d;
        d.init(task, true);
        assert(!d.askedPicture && !nav53::mediaIntent(task, true) && !nav53::mediaIntent(task, false));
    }
    Display branch;
    branch.init("如果数字为奇数打开设置，否则进入跑分", true);
    assert(branch.intent.denied.empty() && branch.enabled() && branch.allow("open_app"));
    assert(nav53::mediaIntent("用视觉模型查看图片和语音", true));
    assert(nav53::mediaIntent("听一下语音", false));
    puts(
        "PASS negative launch scope, unverified conditional effects, media restrictions and positive controls");
    for (const auto &word : {"不要打开相机拍照", "如何打开相机拍照", "怎么拍照", "能否拍照",
                             "禁止按下快门", "只预览，不拍照"}) {
        auto d = observed(word);
        assert(!d.allow("take_photo"));
    }
    auto open = observed("请打开相机");
    assert(open.problem({}).empty() && open.needLeaveOpen());
    assert(!open.allow("return_home") && !open.allow("tap_control") && !open.allow("take_photo"));
    auto capture = observed("打开相机拍照");
    assert(capture.allow("take_photo") && !capture.allow("tap_control"));
    assert(!capture.allow("return_home") && !capture.problem({}).empty());
    capture.clicked = {"camera.暂停", "camera.继续"};
    capture.closed(); // replay the 7 logged actions of task #83
    assert(!capture.problem({"open_app", "read_screen", "tap_control", "return_home"}).empty());
    assert(!capture.allow("take_photo"));
    auto chain = observed("打开相机拍照后打开相册查看");
    assert(!chain.allow("open_photo"));
    chain.photo.begin("aaaa1111aaaa1111");
    assert(!chain.allow("take_photo") && chain.allow("check_photo"));
    chain.photo.saved = true;
    assert(!chain.problem({}).empty() && !chain.allow("open_photo"));
    chain.photo.indexed = true;
    assert(!chain.problem({}).empty() && chain.allow("open_photo"));
    auto state = obj();
    chain.save(state.get());
    Display restored;
    restored.init("打开相机拍照后打开相册查看", true);
    restored.restore(state.get());
    assert(!restored.problem({}).empty() && restored.allow("open_photo"));
    assert(!restored.allow("take_photo") && restored.photo.token == chain.photo.token);
    restored.visited.insert("photos");
    assert(!restored.problem({}).empty());
    restored.photo.shown = true;
    assert(restored.problem({}).empty());
    assert(!restored.allow("open_app") && !restored.allow("open_photo"));
    auto partial = observed("打开相机然后打开相册");
    assert(!partial.problem({}).empty());
    auto interrupted = observed("打开相机拍照");
    interrupted.userTookOver = true;
    assert(!interrupted.allow("take_photo") && !interrupted.allow("read_screen"));
    assert(!interrupted.problem({}).empty());
    auto brightness = Display();
    brightness.init("打开设置查看亮度", true);
    brightness.visited.insert("settings");
    brightness.clicked.insert("settings.显示");
    assert(!brightness.problem({}).empty());
    brightness.level = 60;
    assert(brightness.problem({}).empty());
    Display adjust;
    adjust.init("打开设置把亮度调整到70%，然后回桌面", true);
    adjust.app = "settings";
    adjust.visited.insert("settings");
    adjust.title = "显示";
    adjust.level = 60;
    assert(adjust.allow("set_brightness") && !adjust.problem({}).empty());
    adjust.level = 70;
    assert(!adjust.problem({}).empty());
    adjust.levelChanged = true;
    assert(adjust.problem({}).empty() && !adjust.allow("set_brightness"));
    puts(
        "PASS camera handoff, #83 pause replay, photo custody, restoration, foreground takeover, readback");
}
