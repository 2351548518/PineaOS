// No device or account. Exercise the actual binder and quote grammar.
#include "../runtime/session.hpp"
#include <cassert>
using namespace native_agent;

int main() {
    auto targets = [](const string &goal) {
        screen51::Display d;
        d.identify(goal);
        return d.names;
    };
    for (const auto &p : board_env::targets) {
        const string id = p.first;
        for (auto label : {id, board_env::packageName(id), board_env::windowTitle(id)}) {
            auto names = targets(label);
            assert(names.size() == 1 && names.count(id));
            runtime66::Scope quoted("请打开「" + label + "」", targets);
            assert(!quoted.ambiguous && quoted.text == "请打开" + label);
            runtime66::Scope example("复述一下“打开" + label + "”", targets);
            assert(targets(example.text).empty());
            assert(targets("打开 " + label + ".txt 文件").empty());
            assert(targets("读取 /tmp/" + label).empty());
            assert(targets("打开用" + label + "处理图像的工具").empty());
        }
        assert(targets("读取 /tmp/" + id + "/output.log").empty());
        assert(targets("访问 https://demo.invalid/" + id).empty());
        assert(targets("访问 https://demo.invalid:8080/search?" + id + "=true").empty());
        assert(targets("打开 C:\\demo\\" + id).empty());
        assert(targets("打开 " + id + "-example").empty());
    }
    for (const string s :
         {"打开 camera.jpg 文件", "打开相机.png", "打开my.photos.json", "打开用相机画面提取文字的工具",
          "启动可以管理相册的应用", "进入能做文字识别的软件", "打开检测人脸表情的 App",
          "查看 ./data/相册/目录", "打开camera/preview"}) {
        assert(targets(s).empty());
    }
    for (const string s : {"打开设置", "打开设置的应用管理", "读取camera.jpg再打开设置",
                           "先打开设置，然后查看 photos.log", "进入设置，打开可以从相机取景的应用",
                           "打开 settings.", "打开 settings，再读取 /camera/photos",
                           "执行camera.py并进入设置", "打开设置核对版本号1.2.3"}) {
        auto names = targets(s);
        assert(names.size() == 1 && names.count("settings"));
    }
    assert(targets("打开相机拍照之后打开相册查看照片").size() == 2);
    puts("PASS full package and page labels, quotations, file operands and functional descriptions");
}
