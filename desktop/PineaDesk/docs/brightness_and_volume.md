# 松果桌面控制中心

桌面预览（`system42/home.png`） · 应用内静音预览（`system42/app.png`） · [原交互稿](control_center/DESIGN.md)

两张预览均由开发板用实际面板代码和板载字体离屏绘制。图中的电量、时间和其他读数来自测试数据。没有截取应用内容。

## 操作

从屏幕顶边下拉，即可在桌面和当前应用上调节。横向拖动时跟手更新，点按滑轨可直接跳到目标值。上滑收起，回到正在使用的页面。

| 控件 | 行为 |
| --- | --- |
| 黄色亮度条 | 10%～100%，保留最低可见亮度。控制中心收起后，已经打开的「设置 → 显示」会更新读数。 |
| 绿色音量条 | 0%～100%，控制板载扬声器。100% 保持原始信号增益。 |
| 喇叭图标 | 点一下静音，再点恢复。拖到零时记住拖动前的音量。静音时直接向右拖动即可设置新值。 |
| 设备不可用 | 对应滑杆显示「不可用」，其他功能保留。恢复后重新读取。 |

静音只影响扬声器，麦克风和通话仍可继续。需要停止采集时，请在通话页结束通话。系统设置中的音频偏好仍供读取该偏好的应用在打开音频设备时使用。

## 验收范围

| 板端验证 | 结果 |
| --- | --- |
| 应用入口与手势（`system43/routes.log`） | 实际安装的 50 个托管入口和 2 个系统页面均通过。逐个验证入口、窗口绑定、下拉、两条滑杆、静音恢复、上滑和最新帧恢复。使用原生手势库、模拟事件、内存设备和合成帧，未逐个启动业务。 |
| 实际应用和触屏事件（`system42/controls.log`） | 桌面、设置的设备信息页、MiniCPM Go、跑分选择页。每次按住亮度条先后测到 58、68、77、85，按住音量条测到 33、44、56、65。应用进程保持，设置页仍在二级菜单。没有启动跑分。 |
| 本地扬声器与麦克风（`system42/reopen.log`） | 1200 Hz 低电平测试音。静音、重新打开播放、调至 75%、再次静音，相关频带幅值依次为 1.7、2.8、106.8、2.4，单位为相对采样幅值。只计算相关频带，未保存或上传录音。 |
| 播放格式与显示页（`system43/delivery.log`） | 在最后一次更新后，16、24、48 kHz 静音 WAV 逐项确认 100 ms 队列和 20 ms 周期。真实 Rust 设置页配合模拟背光验证 50% → 61% 和无变化时跳过重绘。 |
| 拖动渲染（`system42/perf.log`） | 640 × 480，预热后亮度和音量各 75 帧。滑杆更新与完整 RGB 组装合计中位 3.365 ms，P95 为 3.701 ms，最大 3.884 ms。未计触控采样、实际设备读写、显示扫描和音频排队。 |
| 桌面回归（`system43/units.log`） 和 亮度同步回归（`system43/brightness.log`） | 281 项桌面测试和 7 项 SDK 测试通过。 |

第一轮低音量测试在用户打开控制中心时停止。第二轮完成分档音量和第一次静音后，采集进程提前结束。调整采集保护时限后，单独完成重开播放流及取消静音验证。没有使用真实云端通话或用户相册媒体做本轮测试。桌面服务重新启动时显示驱动会将背光初始化为 50%。安装后已通过控制中心恢复用户最新的 61%，PWM 为 57950 / 100000，板载最大背光系数为 95%。软件音量恢复到 100%。本次未做整机重启测试。

## 工作方式

- [触摸分发](../app/main.py) 与 [控制逻辑](../app/shade.py) 共用窗口层。横移至少 12 像素且达到纵移两倍时锁定滑杆。纵向手势优先收起，已经锁定的水平拖动越过另一行时仍调原项。写入按显示周期合并，抬手补最后一笔并读回。宠物实时聊保留后台更新，控制中心不复制通话画面。
- [界面绘制](../app/quick_panel.py) 缓存标题、静态底图、各行与数字字形。拖动只重绘目标行，最后组装 RGB 帧。每次移动都无需创建命令行进程或写入配置文件。
- 实测硬件 DAC 静音位会在重新开始播放时自动解除。[板级音频配置](../../../system/config/95-pinea-speaker.conf) 为现有应用使用的 `plughw:0,1` 加入 [ALSA softvol](https://www.alsa-project.org/alsa-doc/alsa-lib/pcm_plugins.html) 控件 `Pinea Speaker`。使用 101 档，只衰减，不放大。音频采集和其他地址沿用原路径。控制中心直接用 libasound 读写共享控件。新应用如果绕过此路径直开 `hw:0,1` 或独占显示，需要另外适配。
- 第二次更新缩短了 [MiniCPM Go 语音文件](../../../agent/MiniCPM_Go/app/main.py) 和 [模型回复播放](../../../apps/local_chat/app/worker_adapter.py) 的队列。已进入硬件缓冲的音频仍可能有短暂尾音。100 ms 仅指这两条路径的缓冲长度，其他播放链路保留各自的时序。[系统页面](../../../frameworks/PineaSDK/app/pinea_runtime.py) 只在显示页收起面板时回读一次亮度。

## 版本与恢复

| 版本 | 安装核验 | 回滚核验 |
| --- | --- | --- |
| 控制中心与 ALSA 配置 | 41 个文件（`system42/check.log`） | 快照 controls42-braz4hw6（`system42/restore.log`） |
| 播放缓冲与设置同步 | 43 个文件（`system43/check.log`） | 快照 controls43-k66wl5bo（`system43/restore.log`） |

电脑端差异备份位于项目下的 `build/system42/before` 和 `build/system43/before`，包含安装前的改动文件及各自的 release.json。板端完整快照位于 `/root/pineadesk-rollback/`。两个版本均已校验快照和部署文件的 SHA-256，未实际回退。

需要恢复时先回到桌面。以下命令仅适用于当前这台开发板，按顺序执行。每个安装或恢复操作只重启桌面服务。第一组可单独使用，第二组会同时撤下新增的扬声器路由。若检查不通过，请停止并核对当前版本。

```sh
cd /root/pinea-v022-session/desk
python3 -IBu tools/publish_audio_route.py --check-restore controls43-k66wl5bo &&
python3 -IBu tools/publish_audio_route.py --idle-restore controls43-k66wl5bo
```

```sh
cd /root/pinea-v022-session/desk
python3 -IBu tools/publish_controls.py --check-restore controls42-braz4hw6 &&
python3 -IBu tools/publish_controls.py --idle-restore controls42-braz4hw6
```

