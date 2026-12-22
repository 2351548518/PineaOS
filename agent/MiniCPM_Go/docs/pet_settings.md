# MiniCPM Go · 首页宠物和单屏设置

首页点头像或名字进入宠物页。点另一只伙伴后，可用「对话」直接回首页。会话名、任务、工具、桌面各有独立的触摸区域。原有「工具 → 常用 → 宠物」仍可使用。

| 对话 | 宠物 |
| --- | --- |
| ![任务中的宠物](ui60/board/home.png) | ![伙伴与动作](ui60/board/badge.png) |

![单屏宠物设置](ui60/board/pet-settings.png)

- 左侧可以分别控制安静模式、跨应用悬浮和独占应用悬浮。独占应用悬浮只在支持的应用显示，触摸会传给下方应用，开关均需确认。
- 右侧点「伙伴光线」或「悬浮尺寸」可直接选值。点空白处或侧滑返回可取消。暂时隐藏持续一小时，可提前恢复。
- 底部「悬浮读屏问题」通过系统输入法编辑，仅保存单行问题，限 1 至 96 字。保存不会触发读屏。未发送的聊天草稿会保留。
- 左上角或侧滑返回上一级，右上角「回到对话」直接回到首页。

| 光线选择 | 独占悬浮确认 |
| --- | --- |
| ![选择光线](ui60/board/pet-theme.png) | ![独占悬浮](ui60/board/pet-exclusive.png) |

以上图片来自开发板上运行的 Rust 前台，使用内置示例数据和离屏窗口。可对照[设计预览](ui60/preview.html)。

## 实现和回归

[首页](../native/ui/layout.rs)复用已有后台会话刷新读取当前皮肤。通过[共享图集](../native/ui/layout/pets.rs)按需缩小到 40、53、80 像素。首页空闲与任务进行中使用不同姿态。缩略图像素缓存合计最多 105,816 字节。设置页不再通过进程间通信重复发送 76,800 字节的头像。界面和触屏逻辑在 Rust 运行。[本地档案适配器](../app/runtime/pet_runtime.py)仍使用 Python，负责已有档案、统计和设置存取。

| 范围 | 验收结果 |
|---|---|
| [板端单测](ui60/board/rust60.log) | 65 项通过，2 项额外的服务和终端测试默认跳过 |
| [隔离界面](ui60/board/qa60.log) | 89 个页面状态通过，回到原页面时核对内容是否一致 |
| [正式启动入口](ui60/board/launch60.log) | 正式桌面 Session 的私有显示缓冲区内验证对话、宠物、单屏设置、弹层取消、返回、任务与 AI 入口。只检测固定控件，未保存真实会话画面 |
| [临时档案](ui60/board/profile60.log) | 已安装的桥接程序覆盖 6 只宠物、96 个动作及全部 7 项设置，不写真实偏好 |
| 电脑回归 | 650 项通过，23 项跳过 |

## 核验及恢复

本次版本只更换 `go-ui53`、`companion54.py`、`session.py` 和 `frontend21`。程序备份保存在[电脑](../build/backup60.zip)及板端下方目录。两份文件的 SHA-256 均为 `fdec62f9dc3c3886d2c6ec534dbe2e947277dd724038bf48cd0ec9c07cd0c33b`，不含会话及宠物档案。

在配对板以 root 运行下列命令可核对版本。

```sh
cd /root/pinea-v022-session/desk/qa48/mgo/build/desk60
sha256sum backup60.zip
python3 -IB release_pet_profile.py verify
```

仅在需要撤回本版且桌面空闲时，在该目录运行以下命令。恢复会重启桌面服务，后续版本更换程序时应使用对应版本的恢复脚本。

```sh
python3 -IB release_pet_profile.py restore
python3 -IB release_pet_profile.py verify
```
