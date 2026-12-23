# PineaSDK 0.16 · 松果 CAM

[共享 Rust 宿主与设置优化](native_host/README.md)记录 51 个应用的原生窗口、输入、FreeType 绘制、真板回归与历史恢复验证。

[共享输入法](../PineaInput/src/ime.rs)提供中文九键、中文全键、英文、数字、符号、光标与候选词。详情见[蓝牙键鼠与跨设备输入](../../services/PineaBluetooth/README.md)。在密码字段设置 `secret`，在命令和其他敏感输入中关闭 `bluetooth_paste`。应用只在编辑器持有焦点时读取 [HID](../PineaInput/src/hid_keys.rs)。

[侧滑返回与应用生命周期](docs/back_gesture.md)介绍 51 个 Rust 应用如何消费返回事件，以及桌面与 SDK 的配套测试方法。

[ARM64 绘制和系统性能实测](../../desktop/PineaDesk/docs/system_performance.md)覆盖本轮 51 个 Rust 应用的发布与 SDK 回归，包含可独立复测的 RGB 逐帧比较。

[查看所有应用与验收情况](../../apps/README.md)

## 项目边界

每个 Rust 应用都是独立 crate，有自己的 `Cargo.toml`、`src/lib.rs`、`build.py`、`project.toml` 和构建产物。桌面只需要应用 ID、已校验的启动入口以及 SDK 的加载接口。板上的 `/opt/pineacam/apps16` 是当前版本链接，每个应用各占一个子目录。

| 位置 | 职责 |
|---|---|
| [src/lib.rs](src/lib.rs) | 应用生命周期和事件协议。ABI 16 通过 pd_start、pd_frame、pd_event、pd_close 与宿主交换数据 |
| [PineaUI](../PineaUI/README.md) | 640 × 480 RGB 画布、控件和字体掩码合成 |
| [PineaInput](../PineaInput/README.md) | 中英文输入、九键检索及硬件按键 |
| [PineaMedia](../PineaMedia/README.md) | 视觉应用共用的缩放、坐标换算、标注、暂停和轨迹 |
| [native_host/lib.rs](native_host/lib.rs) | 接管 ABI 16 窗口句柄、事件分发、输入分类、绘制和空闲等待策略 |
| [app/pinea_runtime.py](app/pinea_runtime.py) | 加载动态库，运行设备及桌面协议循环，管理适配器和兼容路径 |
| [app/pinea_vision.py](app/pinea_vision.py) | 通过 MaixPy 和厂商原生库使用相机、NPU 和模型 |
| [app/pinea_hal.py](app/pinea_hal.py) | 按需加载[相机](../../hardware/camera/README.md)、[模型](../../hardware/npu/README.md)、[传感器](../../hardware/sensors/README.md)和设备服务客户端 |
| [PineaDesk](../../desktop/PineaDesk/README.md) | 常驻会话、触摸导航、桌面、切换动画和兼容路径 |

设置和相册在桌面进程内加载，其他 Rust 应用由托管进程按需加载。点开一个应用不需要把所有库装入内存。共用组件集中维护，部分 Rust 代码会静态编入每个应用库。桌面仍保留未安装 SDK 时使用的旧页面。

## 在电脑上构建

从 PineaOS 仓库根运行。可用带有 AArch64 Linux 标准库的 Rust 工具链检查整套工作区，也可以指定一个 Cargo 包。检查阶段不需要板端链接文件，仓库锁文件不依赖外部 crate。

~~~powershell
cargo check --locked --offline --workspace --all-targets --target aarch64-unknown-linux-gnu
cargo check --locked --offline -p pinea-settings --target aarch64-unknown-linux-gnu
python -IB -X utf8 frameworks/PineaSDK/tools/index_projects.py
python -IB -X utf8 frameworks/PineaSDK/tools/pinyin_index.py
~~~

[拼音索引生成器](tools/pinyin_index.py)从 MiniCPM Go 的 [ICU / GB2312 字表](../../agent/MiniCPM_Go/app/ui/chat/pinyin.txt)重建候选顺序和九键拼写。默认只检查，一同更新两份字表时加 `--write`。基础字表由 [pinyin.py](../../agent/MiniCPM_Go/tools/pinyin.py)生成。

制作板端安装包需要 Python 3.11+ 和以下本地文件。环境变量建议使用绝对路径，均不入库。

| 环境变量 | 用途 | 缺省目录 |
|---|---|---|
| `PINEA_TOOLCHAIN` | Windows Rust 编译器、AArch64 Linux 标准库和 rust-lld，本机验证版本 1.100.1 | `frameworks/PineaSDK/build/toolchain` |
| `PINEA_SYSROOT` | 与固件匹配的链接库及 Scrt1.o、crti.o、crtn.o 等启动文件 | `frameworks/PineaSDK/build/sysroot` |
| `PINEA_BACKUP_ROOT` | 可选本机备份根目录，包含 pre-rust-016 | 仓库同级的 `_backups` 目录 |

首次全量构建前，请先在本机生成[手势分类权重](../../apps/gesture_classifier/README.md)。其他应用可直接按项目 ID 构建。

```powershell
python -B apps/human_pose/build.py --test --bundle
python -B frameworks/PineaSDK/build.py settings photos --test --bundle
python -B frameworks/PineaSDK/build.py --test --bundle
python -B frameworks/PineaSDK/tests/test_layout.py
```

三个构建示例依次处理一个应用、两个应用和全部 Rust 项目。默认使用优化级别 3，`--release` 额外启用 ThinLTO。`--test` 生成在板端执行的测试程序。电脑上的 `test_layout.py` 验证各项目入口、库、压缩包与目录索引。

每个 `build/<应用ID>.zip` 只包含本应用的 `libapp.so`、专用适配器和哈希清单，供现有 ABI 16 宿主使用。它不含系统安装器、模型、媒体或密钥。全量构建会另行生成 `frameworks/PineaSDK/build/host59/libpinea_host59.so` 和同目录的 `pinea-studio`。请配套部署[新版宿主及桌面](native_host/README.md)。单独构建宿主请执行 `python -IB frameworks/PineaSDK/native_host/build.py --test`。构建与打包都不会连接板子。MiniCPM Go 保留原有工程和构建流程。

### 本地模型适配器

image_generation、local_vlm、speech 和四个 map 应用共用 local_chat 的 inference_adapter.py 和 worker_adapter.py。打包会校验两个文件及入口，并在这七个 ZIP 的 bundle.json 中写入 requires，键是相对安装路径，值是对应文件的 SHA-256。部署单个 ZIP 前需核对目标机这两个文件的摘要，缺件或版本不符时请同步部署配套的 local_chat。整套发布工具在候选目录和最终目录中都会核对这些文件。应用本身的 files 清单与 ABI 16 保持不变。

## 共享模块和发布配套

PineaUI 定义事件和画布。PineaInput 与 PineaMedia 只依赖 PineaUI。PineaSDK 统一导出已有接口并维护 ABI 16。Cargo 读取四份 Cargo.toml，直接调用 rustc 的构建器按同一顺序链接本地库。应用仍有独立入口和单独的 ZIP。

板端适配器需要与 SDK 一同更新。用 [sdk_sources](tools/assemble.py) 生成要平放在 sdk/ 下的文件清单，包含硬件适配、设备租约客户端和[模型目录](../../models/pinea_models.py)。临时目录和最终安装目录均使用同一份清单。旧固件缺少这些模块时请先在临时目录验证整组文件。正式更换前保存上个版本的目录链接，失败时切回旧目录。

从源码树运行下列无硬件测试。也可以把 [test_hal.py](tests/test_hal.py) 放在板端临时目录，与 sdk/ 和 camera/ 同层并执行。测试使用模拟驱动，不采集真实画面或音频。

~~~sh
python -IB -X utf8 frameworks/PineaSDK/tests/test_hal.py
~~~

## 用 Cargo 编译 ARM64 开发库

若要使用 Cargo 的增量编译，在仓库根打开一个临时 PowerShell 窗口。以下示例假定 Cargo 在 PATH 中，且上表中的交叉编译文件位于缺省目录。未准备手势权重时，去掉 `--features pinea-gesture-classifier/local-weights` 仍可编译开发版。

~~~powershell
$tc = (Resolve-Path frameworks/PineaSDK/build/toolchain).Path
$libs = (Resolve-Path frameworks/PineaSDK/build/sysroot).Path
$env:RUSTC = Join-Path $tc "bin/rustc.exe"
$env:CARGO_TARGET_AARCH64_UNKNOWN_LINUX_GNU_LINKER = Join-Path $tc "lib/rustlib/x86_64-pc-windows-msvc/bin/rust-lld.exe"
$env:CARGO_ENCODED_RUSTFLAGS = ("-Clinker-flavor=ld.lld", "-Lnative=$libs", "-Clink-arg=-z", "-Clink-arg=defs", "-Clink-arg=-z", "-Clink-arg=now", "-Clink-arg=-z", "-Clink-arg=noexecstack") -join [char]31
cargo build --locked --offline --workspace --target aarch64-unknown-linux-gnu --features pinea-gesture-classifier/local-weights
~~~

此命令仅生成 Cargo 开发库。发布时使用上文的 `build.py` 生成规定名称的库、适配器包和校验清单。桌面、ARM64 宿主和 MiniCPM Go 原生组件单独构建。

## 电脑端全量回归

在仓库根执行下列两条命令。校验过程不替换现有构建文件，无需连接开发板。

```powershell
python -IB frameworks/PineaSDK/build.py --check
python -IB -X utf8 frameworks/PineaSDK/tools/check_apps.py
```

第一条在临时目录编译并逐字节对照 51 个应用动态库、55 个应用及框架测试程序、51 份应用包、共享宿主库及其测试程序，共 159 个文件。可加应用 ID 缩小范围，例如 `python -IB frameworks/PineaSDK/build.py camera --check`。若对照版本使用 ThinLTO，需额外指定 `--release`。构建时将本机仓库路径映射为 `/pinea`。逐字节核验时应使用同一版本的工具链和链接库。编译通过不代表已在 ARM64 上执行过这些程序。

第二条在独立子进程里逐个运行 SDK 和各应用的 Python 主机测试，避免多个同名适配器相互影响。子进程使用本机 Python 包，需要 Pillow、NumPy、OpenCV 和可用的 FFmpeg。部分测试调用本机回环 HTTP 服务器，Python 套接字只允许回环地址。Windows 会跳过依赖 POSIX 权限或符号链接的测试。未生成本机安装包、私有权重、宿主或备份时，相应的集成验证将单独标记为跳过。可附加 `PineaSDK` 或应用 ID 选择单独的测试目录，共用代码的覆盖范围以对应测试为准。

## 验收和恢复

- [audit_install.py](tools/audit_install.py) 从电脑只读核对板端应用目录、入口、库和适配器。运行 `python -B frameworks/PineaSDK/tools/audit_install.py --verify`，需要 USB SSH 和已固定的主机指纹。
- [hardware.py](tests/hardware.py) 在板端暂存区测试应用、字体、相机和模型。视觉测试只记录统计。
- [hosted.py](tests/hosted.py) 用真实的桌面进程通信协议检查动态库、出帧、暂停和退出，测试期间不将预览落盘。
- [rust_navigation.py](../../desktop/PineaDesk/tests/rust_navigation.py) 用于桌面空闲时的设置、控制中心和跑分入口实测。
- [assemble.py](tools/assemble.py) 和 [publish.py](tools/publish.py) 用于板上暂存区组装和切换版本。实际部署需同时提供同级的 desk 与 projects 暂存目录。更换入口另行处理。若当前版本已有恢复原版的禁用标记，发布时会沿用。
- [entries.py](tools/entries.py) 仅接受完成验收的应用 ID。替换前先核对电脑备份、固件入口摘要、库及适配层哈希。只处理旧程序入口和已列出的旧辅助代码，保留用户文件、训练数据及模型。若同一批中出现校验或安装错误，会尝试恢复该批已经修改的文件，并保留发生并发修改的文件。
- 本机 `pre-rust-016` 备份目录的归档覆盖原应用和启动、更新相关文件。它不包含整盘系统镜像。不要公开上传备份。

在电脑上校验整包或单个应用，以及按需恢复选定应用的示例。最后一条命令会改动板子，使用前确认应用已退出、USB SSH 可用。恢复脚本沿用 MiniCPM Go 工程的已固定 SSH 主机指纹和交互式密码输入，依赖本次部署的板端暂存目录。恢复时为当前发布版本设置禁用标记，重新发布前应核对该标记。若整套 SDK 目录缺失，恢复后无法留下标记，再发布时需检查启用状态。本次选择 human_pose_classifier 实测了从电脑恢复、逐文件校验、重新启用和 12 帧运行。图像分类也已进行恢复演练。其余项目未逐一恢复。

```powershell
python -B frameworks/PineaSDK/tools/backup_apps.py --verify
python -B apps/human_pose/build.py --verify
python -B frameworks/PineaSDK/tools/entries.py restore camera
```

## 当前真板部署

[历史测试记录](docs/app_migration.md) · [全部独立工程](../../apps/README.md)

电脑目录与 52 个用户图标逐一对应。51 个原厂应用均有独立构建的 Rust 页面，MiniCPM Go 沿用独立工程。PineaDesk 让单击和长按都打开新版。桌面只在选择应用后加载对应动态库，设置与相册由桌面会话加载。其余应用使用单次托管进程。新版和原程序的文件状态分别列在项目索引中。

27 个新增应用在真板的预热进程中，首帧中位数 125 毫秒。Rust 画布直接借用到同步提交结束，省掉每帧一次约 900 KiB 的中间分配和复制。跑分首页的绘制与复制时间中位数由 4.829 毫秒降至 4.178 毫秒。不同页面和不同硬件的耗时会有差异。

构建包自带本应用的库和适配器。跨应用的 Python 共享代码仍需与系统版本匹配，例如八个模型应用使用 local_chat 的推理及任务模块，三个推流应用编译时共享 rtsp_stream 的 Rust 界面，四个系统工具使用 SDK 的 pinea_tools.py。部署全套时使用同一个 candidate 版本。

## 上一版的 24 项真机基线

本机固件为 1.1.12，桌面共登记 52 个用户应用。已核验 24 个单独编译的 Rust 应用和共享接口，共 44 个部署文件。22 个应用的厂商入口已移除并换成兼容启动脚本。配置、图标、模型和硬件运行库按需保留。设置与 YOLO-World 默认进入新版，原程序保留以备兼容需要。另外有 27 个应用仍使用原版，MiniCPM Go 单独维护。

这轮新增替换 9 个入口，分别为相机、相册、跑分、图像分类、目标检测、巡线、色块检测、姿态解算、二维码扫描。图像分类从电脑恢复并重新安装实测通过，清理了板上两个与原可执行程序逐字节相同的构建副本。跑分移除 14 个已核对备份的旧脚本及字节码。其余文件保持原位。

| 测试 | 通过情况 |
|---|---|
| ARM64 应用和 SDK | Rust 102 项，设备适配及模拟测试 144 项 |
| 真板桌面 | 102 项单元测试，22 个隔离脚本启动检查 |
| 电脑 | 20 项迁移事务测试，5 项项目、构建包及备份映射检查 |
| 设置 | 蓝牙版已验证 16 个入口，未在入口测试中提交设备设置更改 |
| 姿态解算 | 真机采样 1147 次，取 704 个静止样本走校准及读回流程，用内存替代持久化 |
| 扫码 | 开关镜头 3 次，合成码 7 帧，3 种识别模式。模拟端口接收单次和连续模式各 1 条报文 |

安装检查不包含所有应用的业务验收。复现测试时请先确认镜头、音频、串口和外设的使用范围。

## 独立应用与依赖

- [相机](../../apps/camera/PORT.md) 使用相机和硬件编码接口，照片及录像按日期保存。相册跳转先关闭采集会话。
- [相册](../../apps/photos/PORT.md) 直接使用文件系统、FFmpeg 和 ALSA。已在独立 Linux 挂载命名空间里用合成图验证实际安装的相机写入和相册读取，全程不挂载用户媒体到测试目录。
- [跑分](../../apps/benchmark/PORT.md) 自行实现 CPU、CV、显示提交、NPU 和有时限的稳态测试。独立历史及 CSV 使用新计时口径，未复用原版脚本和用户相册。MiniCPM Go 的跑分选择页检查已更新至新版本并验证切换模式后返回。
- [设置](../../apps/settings/PORT.md) 新版页面直接访问系统接口。原程序暂存在板上，仅用于缺失功能的恢复。未实测无线网络、USB 和系统文件写入，未实现 MaixPy 和独立运行库的安装。
- [巡线](../../apps/line_tracking/README.md) 和 [色块](../../apps/find_blobs/README.md) 使用 SDK 的回归线与旋转矩形算法，按需上报主目标。合成图在真实 Maix 图像库运行，数据送往内存中的模拟端口，未验证外部设备收包。
- [相机应用开关复测](tests/reopen.py) 的 `--idle-camera` 对相机、分类、检测、巡线和色块各执行两次预热启动。10 次释放后 CMM 都回到 62,788 KiB 和 50 个块，峰值 116,872 KiB。349 次背光及显示层采样无中断。相机两次首屏分别在 108 和 110 毫秒，第三帧分别在 508 和 517 毫秒。测试起点为进程收到唤醒请求，不包含用户手势和桌面转场。CMM 仅统计多媒体驱动内存。
- [独立入口检查](tests/entry_boot.py) 在单独进程执行实际安装脚本，显示、触控与应用页用替身隔离。该检查能发现入口路径和导入错误。硬件路径由其他专项测试覆盖。

## 早期 19 个项目的真机基线

| 检查项 | 结果 |
|---|---|
| 桌面和入口 | 52 个用户应用仍可枚举。19 个独立 Rust 库及其适配层共 34 个文件与电脑一致，其中 13 个已替换旧程序入口 |
| ARM64 单元测试 | 73 项通过，包含 SDK 和 19 个应用 |
| 设备适配 | 95 项适配层和模拟测试通过。另用 3 个内存生成的测试码验证条码、二维码和 TAG36H11 |
| 桌面集成 | 64 项回归测试通过。实测设置、相册、跑分、姿态解算、扫码、跟踪计数、自学习跟踪与分类、YOLO-World 的启动与退出 |
| 视觉应用 | 14 项均测试真机取帧、暂停、恢复和退出。自学习分类用临时目录和合成图验证 2 类、6 样本的训练、推理、清空和撤回。跟踪计数用板上 ByteTracker 验证双向跨线 |
| 姿态解算 | 90 次传感器采样，7 个绘制样本中位耗时约 6.5 毫秒。未写入校准值 |

## 启动与资源复测

桌面的待机进程仅预加载通用库、界面运行时和少量字体。选定并校验应用后才访问设备和模型。用过的进程退出时会释放相机，不会交给下一个应用。禁用预热、内存或温度不满足条件时会走冷启动路径。

10 个视觉应用在同一托管协议下的测量结果如下。计时从发出启动请求开始，不包括桌面翻页与合成动画。首张界面通常为加载页。以第 3 张提交的画面作为稳定出帧的参考点，包含相机和模型初始化。它不代表已经检测到特定目标。

| 测试 | 首张界面 | 第 3 张画面 |
|---|---|---|
| 冷启动 | 1,199～1,245 ms | 首轮未记录 |
| 已预热 | 66～78 ms | 444～950 ms |

[重复开关测试](tests/reopen.py) 对人体姿态、自学习分类、自学习跟踪、跟踪计数各运行两次。驱动 CMM 内存从 62,776 KiB 升至峰值 127,096 KiB，每次退出后均回到 62,776 KiB、47 块。282 次采样均有背光和显示层。厂商驱动在单独执行合成训练、反复加载模型时仍会输出 AX_POOL_Exit 和 AX_POOL_SetConfig 告警，未定位根因。驱动内存计数不包含普通进程的全部内存。

实际冷启动还包含 Python、厂商 SDK 初始化等耗时。测试没有评估识别准确率、连续高负载稳定性或每一帧的物理亮度。未在真实媒体上测试删除，未运行压力负载或改动系统设置。
