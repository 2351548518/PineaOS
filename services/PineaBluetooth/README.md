# 松果 CAM 蓝牙与跨设备输入

本次安装配套 [系统设置](../../apps/settings/README.md)、[PineaSDK](../../frameworks/PineaSDK/README.md)、[桌面](../../desktop/PineaDesk/README.md) 和 [MiniCPM Go](../../agent/MiniCPM_Go/README.md)。[松果 CAM 硬件表](https://openbmb.cn/docs/hardware/pineacam/introduction)列出蓝牙 5.4。本机有 hci0、BlueZ 和 Linux HID 支持。

## 从设置开始

设置首页有两列四行，左右滑动或点底部按钮切换两页。第一页左侧第二行是「蓝牙」。

1. 给键盘、鼠标或耳机开启配对模式。进入「设置 → 蓝牙」，打开蓝牙，点「开始搜索」。每次搜索最长 25 秒，每页显示三台设备。
2. 点设备名称，核对类型和地址，选「配对设备」。出现数字比对时请核对两端。若板上显示要求在键盘输入的配对码，请在实体键盘键入后按回车。
3. 已配对设备可连接、断开、信任或取消信任。仅对自己的常用设备开启信任。「取消配对」需要再确认一次。列表里可能有系统缓存记录，能看到名称不等于仍在附近。
4. 打开蓝牙设置本身不会向周边广播。只有需要手机或电脑主动找板子时才点「设为可发现」，限时两分钟。离开蓝牙页面后，服务在约五秒内关闭自动搜索和临时可发现。

| 场景 | 操作和限制 |
| --- | --- |
| 耳机或音箱 | 使用支持 A2DP 的设备。连接后在详情点「音频切到耳机」，重新开始播放。切回扬声器或断开设备后，新播放走板载输出。默认始终保留板载扬声器。只接入了系统的 ALSA 播放链路，直开硬件的程序可能不跟随。不支持耳机麦克风、HFP 通话或 LE Audio。 |
| 鼠标 | 常规蓝牙 HID 鼠标驱动桌面指针，左键点按、拖动。触屏优先。自行独占绘图或触屏的程序可能无法使用。键盘和指针共用同一个事件节点的复合设备不会被当成独立鼠标。 |
| 键盘 | 在共享输入页使用实体键盘，支持字母、数字、方向键、删除、Shift 等。空格选择第一候选字。隐藏编辑器时释放设备。支持独立 HID 键盘事件节点，不提供后台按键监听。 |
| 手机、电脑 | 支持配对和向板子发送短文字，板端确认后回传结果。手机通常由客户端主动连接 GATT 服务。在蓝牙系统设置中显示已配对，不一定会一直显示已连接。 |

## 把电脑或手机上的文字送入输入框

1. 在板上进入「设置 → 蓝牙 → 蓝牙消息传输」，点「开启可发现并接收消息」，保持页面打开。使用对端系统配对，核对设备。低功耗广播名为 PineaCAM，经典蓝牙有时显示系统主机名。
2. 电脑运行 `python tools/serve.py`。它在 127.0.0.1 临时提供一次 [蓝牙便笺](tools/send.html) 页面，自动请求打开默认浏览器，打开页面后即可退出服务。需要支持 Web Bluetooth 的浏览器。Android 可使用安全上下文打开同一静态页面，或使用支持自定义 BLE GATT 服务的客户端。普通局域网 HTTP 页面不适用。
3. 点「选择设备」，选择已配对的板子，发送一条短消息，例如「你好」。页面不会自动重发。一次只使用一个发送端，等待板端确认。协议回执不区分多个同时订阅的客户端。
4. 板上可拒绝、只接收，或点「接收并放入键盘」。最后一种会将这一条消息保留在蓝牙服务内存里两分钟，可被下一次复制替换。打开 MiniCPM Go 普通聊天输入框，未在组词时点「蓝牙粘贴」。确认内容后由你决定是否发送。密码、终端和 AI 操作指令框不展示此入口。
5. 接收文字不会启动命令、向模型发送请求或上传文件。用户自行粘贴并发送之后，文字按目标应用的规则处理。请勿传输密钥或私人信息。

BLE 客户端应在已配对的加密连接中，先订阅 TX，再向 RX 写入单条 UTF-8 文本，使用带响应写入。最长 36 个字符且不超过 120 字节，还受对端协商的 MTU 限制，首次建议不超过 20 字节。两次写入需间隔至少 1.5 秒，等待板上确认时不能再写入。板上确认窗口约 25 秒。回执超时后请在板端核对，避免重复发送。

| Nordic UART 兼容接口 | UUID | 作用 |
| --- | --- | --- |
| 主服务 | `6e400001-b5a3-f393-e0a9-e50e24dcca9e` | 广播发现 |
| RX | `6e400002-b5a3-f393-e0a9-e50e24dcca9e` | 接收文字 |
| TX | `6e400003-b5a3-f393-e0a9-e50e24dcca9e` | 通知 OK 或 DECLINED |

## 共用键盘

九键连续点 9、6，或切换至 26 键输入 wo，选择「我」。可点「换拼音」、候选条左右箭头和「选首字」。输入框可以点按移动光标。ABC 切英文及大小写，123 切数字和符号。Wi-Fi 密码页有专用大键盘，默认持续显示本次键入的密码，可随时点「隐藏」。蓝牙配对码使用专用数字键盘。

本地字典覆盖 401 个音节、6765 个单字条目和 234 条常用词组，拼音预先映射到九键数字。没有云端联想或输入历史学习。输入页覆盖 MiniCPM Go、使用 Studio 和 Workbench 的应用，以及设置专用编辑页。第三方自绘键盘需主动接入 SDK。

## 构建与部署

- [服务实现](src/bt.cpp) 使用 C++17、GIO 和 BlueZ 的 D-Bus 接口。[配对与 GATT](src/profiles.hpp)、[设备控制](src/control.hpp)、[键盘交接](src/clipboard.hpp) 分离。Linux 上安装编译器、pkg-config 和 GIO 开发文件后执行 `make` 和 `build/pinea-bt --test`。浏览器客户端测试使用 `node --test tests/send.test.cjs`。
- [原生蓝牙界面](../../apps/settings/src/bluetooth.rs) 和 [键盘](../../frameworks/PineaInput/src/ime.rs) 用 Rust 实现。在 Windows 主机的 PineaOS 仓库根目录运行以下命令重建相关应用。更换 MiniCPM Go 可执行文件时，需同步桌面的二进制校验值并重建桌面。
- BlueALSA 3.0.0 以单独服务提供 A2DP Source。Ubuntu Jammy ARM64 组件经发行版 InRelease、Packages 和软件包摘要校验后，部署到 /opt/pineacam/bluetooth 及其 lib 目录。没有替换系统的 BlueZ 和 ALSA 库。路由仅对使用 plughw:0,1 播放链路的新流生效。
- 蓝牙管理通过 /run/pinea-bt/control 的 root 专用 socket 按需启动。剪贴内容仅存在服务进程，/run/pinea-bt/clip 只含代次编号。空闲且无需维持音频输出或文本时，管理进程约 33 秒后退出。BlueALSA 独立运行。

```powershell
python frameworks/PineaSDK/build.py settings app_store map_voxcpm_cam2 map_vision_cam2 picoclaw map_ocr_cam2 modelbest_update speech image_generation local_vlm local_chat maixhub map_omni_cam2 --test --bundle
python agent/MiniCPM_Go/tools/build_ui.py --test
```

## 本机验证与恢复

- 真板已验证 16 个设置入口、手势翻页、临时搜索、开关可发现、BLE 广播、系统音频服务、默认板载输出和 MiniCPM Go 三种入口。153 项 ARM64 Rust 测试通过。设置测试使用模拟 Wi-Fi 密码，未切换无线网络。
- [隔离交接测试](tests/handoff.py) 用私有挂载空间和 [模拟收信进程](tests/mock_bt.cpp)，在板上将合成 GATT 消息粘贴进真实 Rust 界面，并与手动输入逐像素比较。没有在用户蓝牙服务中注入设备。未使用外部实体设备配对、外放或测试键鼠，实际兼容性仍需对应设备确认。
- 电脑备份在 `build/backup56.zip`，SHA-256 为 `1d9ec05fe9fbd2abc0f63b51dc9bc403ac9832fb125fec3ac1843418eeaf1490`。板端同一目录留有备份、部署清单和 [回退程序](tools/release_bluetooth.py)。仅涵盖此次涉及的程序、配置和服务文件，不包含蓝牙配对密钥或用户会话。
- 以下命令仅用于本次安装的板子。先回到空闲桌面，断开耳机，确认没有后续升级。脚本会核对各程序文件摘要，版本不匹配时应停止回退。

```sh
cd /root/pinea-v022-session/desk/qa48/mgo/build/desk56
python3 -IB release_bluetooth.py verify
python3 -IB release_bluetooth.py restore-ui
python3 -IB release_bluetooth.py restore-system
python3 -IB release_bluetooth.py verify
```
