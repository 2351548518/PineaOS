# MiniCPM Go 0.12.0 · 一个 Rust 前台

点桌面图标进入对话，左上角进入工作区，底部加号打开全部工具。工作区保留管理会话、任务、记忆、技能、AI 操作和后台中心，将原来的「完整聊天」改为「执行权限」。从桌面直接点 AI 操作或后台任务会进入对应功能页，返回时都回同一套对话页。

| 工作区 | 全部工具 |
| --- | --- |
| ![工作区](ui54/drawer.png) | ![全部工具第一页](ui54/tools.png) |
| ![语音预览](ui54/voice.png) | ![本机终端预览](ui54/terminal.png) |
| ![视频确认](ui54/consent.png) | ![拍照模式](ui54/camera.png) |

上图为真板使用合成数据离屏绘制的预览。切换工具无需重启应用。返回箭头或边缘侧滑退一级，右上角「回到对话」结束当前工具导航。输入草稿、待确认内容与表单隔离。终端输入直接写入对应的伪终端，不进入聊天历史。

## 实现

- [应用入口](../native/ui/main.rs)保留 `go-ui53` 文件名以兼容原安装路径。PineaDesk 校验入口标记和 ELF，直接启动 Rust。缺失或校验失败会拒绝启动。原先由 Rust 使用 exec 切换到 Python 客户端的路径已移除。显示文件和触控通道设置为执行新程序时自动关闭。
- [路由和表单](../native/ui/features/mod.rs)、[绘制](../native/ui/layout/features.rs)、[语音](../native/ui/voice.rs)、[终端](../native/ui/terminal.rs)、[本地游戏](../native/ui/features/play.rs)由 Rust 管理。全工具共 28 个入口。中文拼音词库编入二进制。每次工具输入限 4096 字节，每行交互终端输入限 1023 字节。
- [业务适配](../app/runtime/ui_bridge.py)通过管道传入数据和确认状态，返回受限的 JSON 与可选 RGB 图像。照片预览由 Rust 保存在内存，确认后才提交。语音和本地模型使用独立的无窗口进程。部分业务和媒体后端仍使用 Python。系统桌面 PineaDesk 也保留自己的运行时。
- `app/main.py` 仅用于应用注册。历史 Python 页面仅存于电脑测试样本目录 `tests/fixtures/legacy_ui` 和备份。生产清单排除旧面板、聊天、工具页和对应的编译扩展。

## 本次真板验证

| 测试 | 结果 |
| --- | --- |
| ARM64 单元测试 | 26 项常规测试与 1 项单独的本机终端隔离服务测试通过 |
| 模拟触控 | 40 个检查点、23 种不同画面，包括语音静音、文件编辑确认取消和视频授权取消 |
| 实际 PineaDesk Session | 桌面图标、后台、AI 三个入口均执行相同 ELF，前台进程映射不含 libpython 或 Pillow |
| 工作区与扩展 | 38 个只读入口和 22 个本地模型目录通过，可能修改状态的入口使用临时资料 |
| 隔离业务测试 | 通过文件创建、读写、改名、归档、取消、定时任务、会话分支、计划和应用交接包检查 |
| 异常路径 | 在测试进程中模拟 ELF 摘要错误，桌面拒绝启动，没有创建备用进程 |

本次三个入口在离屏 Session 中首帧约 29–33 毫秒。前台进程采样峰值 9372 KiB，未计业务子进程、桌面和后台服务。计时从 Session 启动到首次提交帧，不包含物理显示延迟。未开启真实音视频设备，未使用个人 MAP 调用或真实远程主机。工具目录检查只覆盖入口与数据格式，未逐一执行全部写操作。

## 验证与恢复

电脑端可运行 `python -B tools/layout.py test -q tests` 与 `python -IB tools/build_ui.py --test`。重新编译后应同步核对 PineaDesk 的 `GO53_ELF` 与 `GO53_ENTRY`，并编译匹配的桌面程序。安装记录见 [发布脚本](../tools/release_single_frontend.py)。本次主机备份位于 `build/system54/v54-s0q24ta9.zip`，SHA-256 为 `81e5f6cb7870d6d1592d87ee6a89ae89cf8a57adc4b9260353100512408cecc6`。回归统计位于同一目录的 `entry-checks.jsonl` 和 `read-checks.jsonl`。

在这台板子上以 root 运行以下命令可核对当前安装。

```sh
cd /root/pinea-v022-session/desk/qa48/mgo
python3 -IB tools/release_single_frontend.py --verify v54-s0q24ta9
```

如需退回旧双前台，先回到空闲桌面并结束音视频和任务，再执行以下命令。恢复使用板端备份 `/root/minicpm-go-rollback/v54-s0q24ta9`，会重启桌面服务。会话数据库、工作目录与凭证不在替换范围内。

```sh
cd /root/pinea-v022-session/desk/qa48/mgo
python3 -IB tools/release_single_frontend.py --restore v54-s0q24ta9
```
