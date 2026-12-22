# MiniCPM Go 52 真板验收

本次修改位于 MiniCPM_Go、PineaDesk、PineaSDK 及少数共享 Rust 应用源文件中。沿用原聊天页。任务的模型、工具、结果和会话仍归同一个 Agent 管理。

## 使用方法

在聊天页输入具体目标。下列是可试的指令，真板批量测试走本地控件接口，没有把这几句发到 MAP。

- 打开相册，把排序切换成最早优先，核对后再切回最新优先，回桌面。
- 先打开本地聊天，看看有哪些模式，然后打开设置看亮度，最后回到桌面。
- 打开 RTSP 推流，查看当前待选尺寸，切换一次，最后切回原值并退出。

只需控件信息时，可以直接描述要操作的按钮。需要视觉核对时可明确说“请截图核对”。模型任务中的目标、公开控件与工具结果可能发给 MAP。请求截图会额外调用 MiniCPM-V，每个目标最多三张。当前授权页只有跑分选择和设置的显示子页能返回完整画面，其他窗口按可见控件裁取并遮挡。相册首页只给排序控件，图片和数量不在公开区域。没有可用区域时拒绝出图。当前批量验收没有发任何真实页面给云端。

## 对照两份源码做了哪些改动

| 参考实现 | 这次落到板上的行为 |
|---|---|
| [DeepSeek 消息与回合](../../../../reference/deepseek-harness/packages/core/agent-loop/src/agent.ts) | [循环](../native/agent/runtime/loop.hpp)逐轮接收工具回执，同一批禁止重号，后续轮允许提供方重复使用短编号。对恢复的写操作核对历史回执和参数。 |
| [DeepSeek 原生窗口观测](../../../../reference/deepseek-harness/packages/computer-use/cua/src/native-observation.ts)和[坐标映射](../../../../reference/deepseek-harness/packages/computer-use/cua/src/coordinates.ts) | [窗口工具](../native/agent/tools/screen.hpp)只向当前任务暴露目标应用，区分相机、测距和热成像等重名项。前台切换或触摸接管后失效。 |
| dsh-Go 的 [MainTapAdmission](../../../../reference/dsh-Go/app/android/app/src/main/kotlin/io/github/ccch1mneyyy/dsh_app/phone/a11y/MainTapAdmission.kt)、[ScreenObservation](../../../../reference/dsh-Go/app/android/app/src/main/kotlin/io/github/ccch1mneyyy/dsh_app/phone/a11y/ScreenObservation.kt)和[遮挡逻辑](../../../../reference/dsh-Go/app/android/app/src/main/kotlin/io/github/ccch1mneyyy/dsh_app/phone/a11y/ScreenMask.kt) | [桌面执行器](../../../desktop/PineaDesk/app/screen_operator.py)复核窗口持有者、版本、控件和位置。拒绝旧点按后保留同一窗口供重新观察。真实用户接管时停止。测试序列只在 tests 下，生产模型逐步选择工具。 |
| [DeepSeek MCP 传输](../../../../reference/deepseek-harness/packages/mcp/mcp-client/src/transport.ts)与 [dsh-Go 配置](../../../../reference/dsh-Go/packages/dsh_client/lib/src/mcp_server_draft.dart) | [远程 MCP 及 npm](remote_mcp.md)加入受限 Streamable HTTP、JSON、SSE、分页、固定工具参数与离线包。默认停用远程服务，现有本地 Cordis 套接字保持可用。 |

[遮罩代码](../../../frameworks/PineaUI/src/projection.rs)与画布同帧记录可见区域。只有当前帧命中的固定控件可见，被遮盖的私有图像和不匹配的文字区域优先排除。该接口只在观察窗口开启，不常驻存储截图。控件数据与截图是两个渠道。部分选项只返回结构化选中值。没有通用的自动点击任意像素权限。

## 实测范围

- [Rust 测试](qa52/sdk52.log)共 52 个测试程序、219 项通过。另有 [51 个隔离页面](qa52/isolated52.log)，其中 49 个测试了遮罩像素，跑分验证全图，隔离相册使用单张空白夹具并拒绝出图。
- 真实窗口四批 [1](qa52/apps52-a.log)、[2](qa52/apps52-2.log)、[3](qa52/apps52-3.log)、[4](qa52/apps52-4.log)，以及 [10 个细项](qa52/apps52-details.log)、[开机后 3 个回归](qa52/apps52-boot.log)、[最后 9 个选择控件](qa52/apps52-final.log)，共 73 次打开、436 个请求。51 个应用各至少一次核对了点击后的页面变化及恢复。首轮打开回执中位数 421 毫秒，P95 为 1072 毫秒。回桌面中位数 845 毫秒，P95 为 1274 毫秒。返回计时包含测试等待桌面稳定的 280 毫秒，不能用来估算黑屏时间或动画帧率。
- [验收脚本](../tests/qa_apps.py)直接按前台协议发送请求、等候真实回执，不调用模型。它验证窗口和控件能力，不衡量自然语言成功率。推流页面只改待选尺寸，扫码只改识别类型，文件共享只切换选项，相册只切换排序。麦克风、USB 输出、传输、安装和支付等业务均未触发。专用外设用模拟样图。详见[测试说明](application_coverage.md)。
- [本地任务](qa52/regress52.log)24 例、128 步通过。[原生循环测试](qa52/native52.log)验证工具失败、重复调用、分支、限流和窗口释放。电脑端本次 MiniCPM Go 562 通过 22 跳过，PineaDesk 564 通过 36 跳过，PineaSDK 96 通过 1 跳过。跳过项不计成功。
- [正式服务任务 72](qa52/boot52.log)通过 goctl 提交纯本地计算。重启前算出 323 并等待 90 秒。更换 boot ID 后保留前两条回执，自动完成核对、加 7、核对三步，得到 330。未直接修改正式数据库。另有 [20 个隔离任务](qa52/simulation52.log)验证重新入队、问答与 21 条历史回执。独立执行 6 次 SIGKILL 边界测试。正常重启一次，未作物理拔电试验。详细边界见[恢复设计](task_recovery.md)。整板重启后又更新了 9 个页面的操作支持，只重启桌面，最后[校验文件与服务](qa52/verify52.log)。
- [语音转换](qa52/voice-boot52.log)用 96 秒合成流测得新旧每秒 CPU 时间 2.048 和 6.350 毫秒。进程增量峰值分别为 88 和 12352 KiB。该基准不含真实麦克风、扬声器、网络或回声消除。[5 个模块](qa52/extensions52.log)隔离对照后已[启用并验证回退](qa52/activated52.log)，[启动后再次验证](qa52/extensions-boot52.log)。这些扩展仍使用 CPython、Pillow，PCM 与部分语音决策使用 C++。完整原生化仍需迁移显示和对话适配。
- [MCP 板端 6 项](qa52/mcp52.log)使用回环模拟服务。电脑端 17 项 MCP 测试覆盖本地调用、远程传输、ESM/CJS 和包验证。没有拿真实账号连接外部服务器。尚不包含通用 npm 安装、任意 Node 原生扩展、完整 OAuth、自动续期或任意远程服务发现。

在电脑的项目目录运行 `python -IB tests/verify_extension_evidence.py` 可复核测试记录。重启测试入口是 [qa_boot.py](../tests/qa_boot.py)，该脚本不会自行重启设备。

## 更新与回退

电脑备份 `build/system52/backup52.zip` 已校验 62 份原程序，新加语音库与 5 个扩展原先不存在。压缩包 SHA-256 为 `f808805e2d1c5683b8a479c3c4b8f2639083ac5ab0af9aace8700f901421daaa`。它只覆盖改动的程序。独立远程 MCP 传输程序和停用配置不在备份内。卸载扩展不会删除源码。板上部署目录为 `/root/pinea-v022-session/desk/qa48/mgo`。

```sh
cd /root/pinea-v022-session/desk/qa48/mgo
/usr/local/bin/python3 -IB tools/release_extensions.py --verify v52-0s1909_2
/usr/local/bin/python3 -IB tools/activate_extensions.py --verify
```

如需退回升级前的程序，在设备空闲时从同一目录执行下列命令。保留聊天、文件与任务数据库。若以后主动启用了远程 MCP，先单独停用该服务。修补源文件后也需要重编扩展或先卸载，防止旧的二进制覆盖新源码。

```sh
/usr/local/bin/python3 -IB tools/activate_extensions.py --remove &&
/usr/local/bin/python3 -IB tools/release_extensions.py --restore v52-0s1909_2
```
