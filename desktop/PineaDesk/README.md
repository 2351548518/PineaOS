# 松果桌面 PineaDesk

## 两个实时入口

首页先显示 MiniCPM Go、性能测试、设置和相机。检测到原装 O5 启动器和自研客户端同时可用时，下一行并列两个入口。

| 入口 | 用途 | 启动方式 |
| --- | --- | --- |
| O5 Harness | 官方绑定、语音、视频和官方工具 | 校验原厂脚本后，交由系统切换至原厂应用 |
| [实时对话](../../apps/map_omni_cam2/README.md) | 个人 MAP Key 下的工具语音、视频对话和轻松聊 | Rust 界面，选择模式后长按确认 |

桌面在读取应用清单时生成 `o5_harness` 快捷入口。它使用原厂图标，系统登记的 `map_omni_cam2` 保持原样。只对已校验的原厂包装脚本启用，切换前再次核验，跳过悬浮宠物和兼容接管。存在同名物理应用、原厂脚本被替换、缺少可执行文件或 SDK 客户端不可用时，不创建快捷入口。OTA 改变包装脚本后应审核新版本，再更新已知摘要。

设备绑定和自定义工具的适用范围见 [MiniCPM Go 语音协作说明](../../agent/MiniCPM_Go/docs/voice_dispatch.md)。

## 桌面源码分层

| 目录 | 职责 |
| --- | --- |
| [launcher](launcher/session_manager.cpp) | C++ 启动入口、桌面进程守护与会话生命周期 |
| [window](window/window_manager.cpp) | 窗口所有权、覆盖区、帧队列及[状态查询](window/window_status.cpp) |
| [compositor](compositor/layers.rs) | Rust 图层合成、[页面与过渡动画](compositor/blit.rs) |
| [gestures](gestures/shell_gestures.rs) | 触摸方向、导航阈值及等待调度 |
| [control_center](control_center/shade.rs) | 下拉面板手势归属与显示 |
| [status_bar](status_bar/system_bar.py) | 顶栏绘制和交互，源码与编译入口共用 |

桌面逻辑留在 app，设备视频输出归入[显示硬件层](../../hardware/display/VO.md)。旧 native 入口通过 include 转发到同一份 C++ 或 Rust 源码。状态栏继续以 system_bar 导入，Cython 构建和安装使用[统一源码映射](tools/desk_sources.py)，部署目录和已发布模块名保持不变。

在完整仓库中直接使用原有构建命令。若旧部署工具只能逐文件暂存 app、native 和 tools，可在仓库根运行以下命令，把导出的文件覆盖到**临时暂存树**对应路径。输出目录必须尚未创建。导出只含本次分层的入口，其他文件仍由原流程提供。不要将临时目录覆盖回仓库。

```sh
python -IB desktop/PineaDesk/tools/desk_sources.py --output ../desk-source-overlay
python -IB -X utf8 -m unittest discover -s desktop/PineaDesk/tests
```

[内核构建](../../system/kernel/README.md)、[启动修复](../../system/init/README.md)和[离线恢复](../../system/recovery/README.md)独立维护。桌面测试命令会同时加载这些模块的离线测试。历史文档里的板端会话路径仍对应当时分发的安装包。

## 版本与专题

[网络指示与 MAP 实测](../../services/PineaNetwork/README.md) · Wi-Fi 图标上的感叹号表示最近检测到 MAP 路径异常。

[控制中心 · 实时亮度、音量、静音与板端验收](docs/brightness_and_volume.md)

[桌面电量和 Wi‑Fi · 图标说明与真板验证](docs/status_bar.md)

[实时聊 · 宠物说话字幕与真机测试](docs/live_captions.md)

[实时聊 · 宠物动作、5 分钟通话与真板回放](docs/o5_video.md)

[O5 视频全双工 · 实时聊、插话和真机测试](docs/o5_audio.md)

[云端陪伴 · 人设、成长、看图、朗读和实时聊](docs/cloud_companion.md)

[月薪喵和奶娃 · 切换方法、动作预览与真机检查](docs/pet_artwork.md)

[离线养宠、镜头开关和占用恢复](docs/offline_interaction.md)

[控制中心方向修复、真机对照与回退](docs/panel_orientation.md)

[整机回归、架构评估与恢复命令](docs/architecture_review.md) · [系统显示和 ISP 对照](docs/graphics_and_isp.md)

[桌面架构、性能数据和回退](docs/system_navigation.md) · [52 个入口的返回逻辑](../../frameworks/PineaSDK/docs/back_gesture.md)

侧滑先交给当前页面。子页面或对话框可自行消费返回事件。底边上滑是回桌面的独立操作。控制中心展开时，侧滑或上滑都只收起面板。

[控制中心与原生前端](docs/control_center_integration.md)

下拉只展开系统面板。上滑一次收起面板，保留原应用及当前页面。面板关闭后，下一次从底边上滑才会回桌面。

[整机性能测试和回退说明](docs/system_performance.md)记录本板的内存、CPU、动画帧间隔、宠物与相机交接，以及控制中心的实测结果。

[真板测试与界面样例](../../frameworks/PineaSDK/docs/app_migration.md) 覆盖本轮新增的 27 个应用。系统桌面已将 51 个原厂应用的默认入口接到独立 Rust 页面，MiniCPM Go 使用自身工程。部分应用保留原程序，详情见[逐项验收清单](../../apps/README.md)。

已接入 [PineaSDK 0.16](../../frameworks/PineaSDK/README.md)。新应用独立放在 [apps 目录](../../apps/README.md)，设置、相册和视觉应用分别从各自项目构建。[相机](../../apps/camera/PORT.md)、[相册](../../apps/photos/PORT.md)、[跑分](../../apps/benchmark/PORT.md) 和 [设置](../../apps/settings/PORT.md) 已通过应用接口进入独立页面。对已启用 SDK 的页面，单击与长按沿用同一入口。下文记录桌面本体和早期版本的实现。

面向松果 CAM（MaixCAM2，固件 1.1.12）的全屏图形会话。systemd 直接启动 C++ 会话管理器。Rust 处理手势、事件等待、切换与合成。ARM64 前端内置 31 个编译模块，保留 CPython 3.13、MaixPy 和 Pillow 运行时。

[白猫、固定壁纸与最近使用](docs/transition_measurements.md) · [0.14 动画与性能实测](docs/motion_and_companion.md) · [0.13 修复与回退](docs/desktop_repairs.md) · [启动架构、实测和备份恢复](docs/SESSION.md) · [52 个应用的兼容清单](docs/COMPATIBILITY.md) · [MiniCPM Go](../../agent/MiniCPM_Go/README.md)

## 使用

- 顶边下拉打开控制中心，短拉松手收回。可切换壁纸与预热，变更自动保存在本机。
- 左右边缘内滑返回，底边上滑回桌面，中间横滑翻页。点击桌面底栏进入 AI 操作或后台任务。
- 点击底栏「最近」或控制中心的「最近使用」查看最多九个应用。桌面、Go 和跑分选择页还支持从底部上滑并停留约 0.6 秒后松手。卡片上滑只移除记录，后台任务会继续运行。
- 轻点直接打开。已接入 SDK 的应用长按仍进入同一个页面。应用加载时显示麦克风、文件共享和联网提示。打开推流、文件共享、USB 控制等应用就可能立即启动相应功能。
- 默认托管的应用由桌面统一处理下拉手势。兼容方式独占显示及触屏时，手势取决于原程序，可使用应用自身返回按钮或 Func。
- 宠物和两行气泡在翻页时保持在顶栏。点气泡，从顶部头像切换榛果、白露、薄荷、团子、月薪喵和奶娃。Go 的「宠物 → 伙伴与表情」也能切换和预览动作。[宠物动作](../../agent/MiniCPM_Go/docs/PET.md) · [手势识别说明](../../agent/MiniCPM_Go/docs/WAVE.md)

快速启动选「全速」时，在可用内存和温度允许的情况下，Go 首屏完成后就可以在后台准备下个应用的解释器。需要节约内存时可选择「轻量」或「关闭」。

## 在 PineaOS 中开发

以下命令从仓库根目录执行。需要 Python 3.11 或更新版本和 Pillow。公开仓库不包含设备快照、固件备份及交叉编译缓存。

```powershell
Set-Location desktop/PineaDesk
python -B -m unittest discover -s tests
python -B tools/preview.py
python -B tools/motion_preview.py --board-demo
```

预览只用本地绘制的画面，结果在 `build/preview` 和 `build/motion`。若本机没有历史预览素材，动画演示会改用合成画面。固件恢复测试默认使用临时目录中的模拟文件。只有在 `build/system27/firmware` 已存在时，才另行核验原始备份。板端工具仅适用于对应固件，详见[验证与维护](docs/SESSION.md)。

[原生构建](native/README.md)共用 SDK 的 Rust 工具链。本地安装 NumPy 后，运行 `python -IB tools/pet_assets/bake.py` 会重新生成桌面和 [MiniCPM Go](../../agent/MiniCPM_Go/README.md) 共用的宠物资源，并同步两边的 `buddy_cat.py`。该命令会覆盖 Go 端对应文件。板上 `/maixapp/apps` 和历史发布脚本的准备目录布局保持原样。

## 源码

- [C++ 会话管理器](launcher/session_manager.cpp) · [systemd 单元](../../system/services/pineadesk.service) · [Rust 动画](compositor/blit.rs)
- [桌面](app/main.py) · [导航](app/navigation.py) · [控制中心](app/quick_panel.py) · [面板输入](control_center/shade.rs) · [系统设置与相册](app/system_pages.py)
- [客户端](app/client.py) · [显示会话](app/session.py) · [原生显示](app/settings_surface.py)
- [版本历史](docs/legacy_desktop.md)仅供查阅。旧版切换入口和部署命令已不适用于当前系统。
