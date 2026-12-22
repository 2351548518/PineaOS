# 松果桌面系统控制中心

## 操作

从屏幕顶部向下滑动，控制中心覆盖当前页面。底部只显示一条手势条。面板展开后，在面板上向上滑动或从左右边缘向内滑即可收起。手指抬起前的整段输入都留给面板，收起后要再从底边上滑一次才会离开应用。短距离慢拉松手会复位，短促快速划动按方向决定展开或收起。

左侧是 MiniCPM Go 内的面板，右侧是桌面上的面板。数字为示例（`quick-panel-21.png`）

应用内可看设备状态、调节亮度、切换主题和预热策略。原应用仍在执行，相机预览会继续使用镜头。上滑不会关闭麦克风或终止原任务。桌面面板另有最近使用、刷新应用和后台任务入口。在亮度条区域，横向拖动调亮度，竖向上滑收起面板。预览使用示例数据。

## 设计依据

Android 的[窗口焦点说明](https://developer.android.com/reference/android/app/NativeActivity#onWindowFocusChanged(boolean))将输入焦点和应用生命周期分开。系统面板可以获取焦点，同时让前台应用继续运行。[Android SystemUI 的手势结束逻辑](https://android.googlesource.com/platform/frameworks/base/+/8bfdef2a60082afced9f3405563fe930c6ec835c/packages/SystemUI/src/com/android/systemui/shade/NotificationPanelViewController.java#3769)结合滑动速度和方向决定最终位置。松果 CAM 的屏幕为 640 × 480，保留一级面板，适合一次下拉、一次收起。

## 实现与边界

* [C++ 会话管理器](../launcher/session_manager.cpp) 由 systemd 启动，在正常会话直接执行 [ARM64 前端](../native/frontend.c)。[构建器](../native/compile_frontend.py) 把 29 个桌面模块和 native_blit 通过 Cython 编译为内置模块。构建清单记录源文件、可执行文件与 libpython 的 SHA-256。
* [Rust 手势与合成](../control_center/shade.rs) 根据按下位置决定本次触摸的归属，处理短拉、回拉、侧滑、速度、松手缓动和遮罩。面板和底层分别持有图像，拖动时只混合露出的区域。展开时保留应用最新帧，停止向显示层提交被完全遮挡的内容。
* [控制中心](../app/shade.py) 只接管显示和输入。[桌面](../app/main.py) 继续处理应用消息、共享帧和确认应答。[设置与相册](../../../frameworks/PineaSDK/app/pinea_runtime.py) 在同一个页面实例上继续轮询，退出面板不会重建导航栈。面板内容按[分区缓存](../app/quick_panel.py)生成，设备状态定期更新。
* 前端仍动态链接 CPython 3.13，依赖 MaixPy、Pillow 及部分 Python 对象。个别独立工作进程与异常恢复也使用 Python。前端当前没有实现完全去掉 Python 运行时。外部独占显示或绕过桌面的程序不经过这层输入路由。
* [MiniCPM Go](../../../agent/MiniCPM_Go/app/automation/background/gesture_runner.py) 仅将通过精确程序路径、工作目录、启动参数及触屏持有者校验的桌面识别为会话所有者。跑分选择器按当前应用库、入口及适配器校验版本。没有新增自动触控目标或扩大操作范围。

## 真板验证

性能和用例记录见本地测试数据（`control-21-results.json`）。事件由测试脚本注入板上触控接口，测试时桌面宠物暂停。测试只读取进程、帧计数和显示状态，不保存或上传照片、录音或应用画面。

* [主回归](../tests/qa_resume.py) 覆盖桌面、MiniCPM Go、跑分选择器、设置的设备信息二级页和相机预览。最终版本完成 1780 次显示检查，背光和显示提交计数未发现中断。对比窗口前后的进程启动时间、库映射和共享帧标识。设置页收起面板再侧滑一次仍在设置内。
* 相机启动时需等到驱动给出首个有效帧率。面板完全展开后的三段检查，分别收到 36、36、30 帧，VIN 为 24.02 Hz。三段的相机进程相同。没有实际拍照或录像。
* [额外回归](../tests/rust_navigation.py) 覆盖分类、目标检测、手势分类、人体姿态、姿态解算和本地聊天，另在桌面第 4 页验证下拉再收起后仍在原页。其他应用共享同一条托管路径，尚未逐个真机复测。亮度、边缘冲突和触摸穿透用模拟屏幕和实板 Rust 动态库验证，没有改变设备亮度。
* 主回归从松手到应用内面板展开状态为 110～115 ms，收起为 85～113 ms，包含设置页内快捷入口后的收起。测试按约 24 ms 间隔轮询。测量没有使用外置高速相机，不能给出物理触屏延迟或保证每一帧都无黑屏。

### 性能与资源

MiniCPM Go 和跑分单独按约 4 ms 间隔采样，显示控制器报告 59.27 Hz。两页的下拉和上滑动作从松手到状态切换用了 89.9～96.2 ms，拖动阶段的帧提交间隔 P95 分别落在 19.8～24.7 ms。拖动测试只有 18～19 帧，P95 基本等于本次样本的最大值。仍有部分帧间隔高于约 16.9 ms 的单帧预算。

退出时清除启动图、预览和合成闭包对画面的引用。仅在桌面空闲时回收循环引用、释放已不用的堆内存，保留当前页和相邻页。下面两组数据来自本轮两个 ARM64 构建，先后运行主回归、拖动与额外六个应用测试，回到桌面恢复宠物后各采样约 10 秒。PSS 按比例分摊共享内存。CPU 按单核满载为 100% 计算。

| 指标 | 加入回收前 | 最终构建 |
| --- | ---: | ---: |
| 桌面进程 PSS | 87.9 MiB | 68.5 MiB |
| 桌面 CPU | 5.5% | 5.2% |
| 桌面、预热、宠物合计 PSS | 150.9 MiB | 133.4 MiB |
| 宠物进程 CPU | 19.8% | 19.9% |

这是本轮缓存策略的对照结果。采样时的应用历史、绘制缓存与上一版报告不同，无法据此判定编译前端比所有旧版更省内存。背景任务、媒体专用内存和内核未计入桌面组。最终核验时图形服务处于运行状态，未记录自动重启。板上通过 109 项组件测试和 4 项 Rust 测试，电脑桌面测试 364 项中跳过 21 项，剩余全部通过，另通过 62 项 SDK 测试和 29 项 Go 集成测试。

### 复测方法

以下命令在本板暂存目录运行。执行真机交互前请停在桌面并保持屏幕空闲。第一组和第三组会开启本地镜头预览，测试完成后自动回到桌面。第二组只测 MiniCPM Go 与跑分选择页，使用显示控制器的接收计数记录提交时间。第四组在桌面宠物恢复稳定后采样约 10 秒。

```sh
cd /root/pinea-v016-72e9/desk
python3 -IBu tests/qa_resume.py --idle-all
python3 -IBu tests/qa_paths.py --idle-shades
python3 -IBu tests/rust_navigation.py --idle-navigation --panels
sleep 8
python3 -IBu tests/idle_home.py --idle
```

## 重建与回退

电脑在 PineaDesk 目录使用本地已准备好的工具链。构建时使用 native/.cross21 内的 Cython、Zig、目标 Python 头文件与 libpython，Rust 构建使用相邻 PineaSDK 的交叉工具链。

```powershell
python -IB native/test_native_frontend.py
python -IB native/build.py
python -IB native/compile_frontend.py --jobs 5
```

本板的暂存目录保留在 /root/pinea-v016-72e9/desk。发布需要同时暂存相同版本的桌面、会话管理器、前端和原生库，以及相邻 projects 目录下的 SDK 运行时和 Go 集成文件。不要单独替换运行中的前端文件。已备份到 /root/pineadesk-rollback。以下只读命令核对当前构建、四份快照、12 个文件及 SDK 切换顺序。

```sh
cd /root/pinea-v016-72e9/desk
python3 -IBu tools/publish_frontend.py --check
python3 -IBu tools/publish_frontend.py --check-restore native21-yt3x00zw native21-cyknlm34 native21-mlpyhwa_ native21-15ywpbzb
```

若要撤销本轮全部变动，先让设备停留桌面，使用以下命令。脚本会重新核验版本，另存现有文件，切换 SDK，并重启一次图形服务。只有核验原始版本完全一致才可执行。若设备此后又更新过，请先核对最新快照。

```sh
cd /root/pinea-v016-72e9/desk
python3 -IBu tools/publish_frontend.py --idle-restore native21-yt3x00zw native21-cyknlm34 native21-mlpyhwa_ native21-15ywpbzb
```

本次仅验证回退计划，未实际回退最后安装的版本。
