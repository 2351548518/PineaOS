# PineaOS

[![CI](https://github.com/2351548518/PineaOS/actions/workflows/ci.yml/badge.svg)](https://github.com/2351548518/PineaOS/actions/workflows/ci.yml)

面向[松果 CAM](https://openbmb.cn/docs/hardware/pineacam/introduction) 的桌面、应用和智能体。适配 AX630C、1 GiB 内存和 640 × 480 触控屏。

## 在空白 SD 卡上安装

**[下载 SD Kit 0.3.0-2 与校验文件](https://github.com/2351548518/PineaOS/releases/tag/sd-kit-0.3.0-2) · [完整烧录教程和恢复步骤](tools/sd_image/README.md)**

准备松果 CAM **1.1.12 SD 启动版**的匹配系统备份、一张可清空的 16 GB 或更大 SD 卡和读卡器。公开下载提供本地合成工具，原厂固件和模型需要从你自己的备份中提取。暂未提供可直接下载的整盘镜像。不同批次即使版本相同，也可能无法通过组件校验。

1. 正常关机断电，将原卡读成完整的磁盘镜像并核验，收好原卡。不要把含个人数据的原始备份发给他人。
2. 下载上面的 ZIP 和下方的 `.pyz`，按[教程](tools/sd_image/README.md)解压、自检并合成 `PineaOS.img`。核对本次生成的 `.img.sha256`。
3. 在 [balenaEtcher](https://etcher.balena.io/) 选生成的 `.img`，核对目标为**可清空的备用卡**，写入整卡并完成校验。Windows 提示格式化时取消，安全弹出卡。
4. 断电插卡后正常开机，不按 BOOT。**首次启动会先自动扩展根分区和文件系统，再安装桌面。** 保持供电，等 PineaDesk 就绪后到「设置 → 设备信息」查看剩余存储。打开 MiniCPM Go 并返回，再正常重启确认。网络、设备绑定和模型密钥需要自行配置。

镜像仍为 11,142,168,576 字节。新版合成的镜像会保留启动分区，将卡尾的可用空间分配给根分区。已有卡上的系统不会因更新 `.pyz` 而改分区。**重刷会覆盖数据，请先备份。**

在一张 61.85 GB 的松果 CAM 备用卡上实测同一扩容服务，根分区从 10.25 GiB 增至 57.47 GiB，设置中剩余存储从 0.7 GiB 增至 46.7 GiB。再次开机自动跳过扩容，原有设置和会话均通过校验。实际剩余空间取决于卡容量和已有文件。

需要回到原来的环境时，正常关机断电后换回原卡。若只想在现有系统上安装，请按下面的步骤操作。

## 安装 PineaOS

**[下载 ARM64 安装包](https://github.com/2351548518/PineaOS/releases/download/v0.3.0/PineaOS-0.3.0-pineacam-arm64.pyz) · [下载 SHA-256 校验文件](https://github.com/2351548518/PineaOS/releases/download/v0.3.0/PineaOS-0.3.0-pineacam-arm64.pyz.sha256) · [版本说明](https://github.com/2351548518/PineaOS/releases/tag/v0.3.0)**

`v0.3.0` 是约 95 MiB 的 ARM64 安装包，需在原厂系统上运行。**不要把 .pyz 写进 SD 卡或交给烧录工具。** 安装时保留原厂启动器、分区、内核和设备绑定。在松果 CAM 备用卡上从备份恢复原厂 1.1.12 启动器、应用、内核和配套驱动进行验收，保留了网络和设备身份。建议先在备用卡上试用，保留可启动的原卡及个人数据备份。

### 1. 准备设备

- 适用范围为原厂 **1.1.12** 的松果 CAM，使用板载 64 位 Linux、systemd、MaixPy 和 `/usr/local/bin/python3`（CPython 3.13）。其他版本、普通 PC、空卡及已改装的 PineaOS 暂不支持覆盖安装。
- 确保有 root SSH 访问权限、稳定供电以及上传后至少 420 MiB 可用空间。关闭应用自启动，停在原厂桌面。安装过程不需要 MAP Key，也无需在板上下载依赖。
- 手势分类需要原厂应用目录中未修改的 `clf_dump.npz` 和 `trainSets.npz`。安装时会用设备已有的 NumPy 在板上生成分类参数。如果检查报错，请恢复与固件匹配的原厂应用文件。
- 已安装 v0.2.0 或预览版的设备，请在桌面空闲时先用**旧版本对应的安装包**执行下文的 `restore`，再按新版步骤操作。旧版卸载后若提示端口忙，请稍等片刻并确认 18765 和 18766 端口空闲。安装器会保留旧会话、个人 Key 和设置。自行部署过终端、MCP 或蓝牙音频的设备需先按原方案备份卸载扩展，检查失败时切勿直接删除冲突目录。
- 下载上方两个同版本文件，保留原文件名。GitHub 自动生成的 `Source code` 供开发使用。

### 2. 从电脑传到板上

在下载目录打开终端。将下面两处 `BOARD_IP` 换成设备「设置 → 网络」里显示的实际地址。首次连接请先核对设备的 SSH 主机指纹。

~~~sh
scp -O PineaOS-0.3.0-pineacam-arm64.pyz PineaOS-0.3.0-pineacam-arm64.pyz.sha256 root@BOARD_IP:/root/
ssh root@BOARD_IP
~~~

也可用已有的 SFTP 工具把两个文件放进 `/root/`。下面的命令均在**板上的 root 终端**执行。

### 3. 校验、安装并临时试用

~~~sh
cd /root
PKG=PineaOS-0.3.0-pineacam-arm64.pyz
sha256sum -c "$PKG.sha256" &&
  /usr/local/bin/python3 -IB "$PKG" check &&
  /usr/local/bin/python3 -IB "$PKG" install &&
  /usr/local/bin/python3 -IB "$PKG" try
~~~

`sha256sum` 应显示 `OK`。首次安装会解包 Node 并用本机系统库创建隔离环境，需等待几分钟。检查失败时，后续命令会停止。若提示启动器、运行库或文件目录不匹配，请保留报错，勿删除原文件强行安装。

`install` 会备份应用索引、安装组件并执行自检。`try` 只在本次开机临时切换桌面，屏幕可能短暂变黑。桌面或必要服务未就绪时会尝试切回原厂。**试用阶段重启会恢复原厂桌面**，已装文件仍在。再次试用只需执行 `try`。

### 4. 确认后再设为开机桌面

先确认能看到 PineaDesk，能点开「设置」、返回桌面、打开 MiniCPM Go 并正常退出。保持 SSH 在线，查看状态。

~~~sh
/usr/local/bin/python3 -IB /root/PineaOS-0.3.0-pineacam-arm64.pyz status
~~~

确认终端、本地 MCP、蓝牙音频和板况服务显示 `active`，远程 MCP 默认显示 `inactive`。确认显示 `Desktop ready: True` 且屏幕和触控均正常后，才执行以下命令。执行后再运行 `status` 应看到 `Boot enabled: True`。然后在桌面空闲时正常重启，重新通过 SSH 登录，再执行一次上面的 `status`，确认两项均为 `True`。

~~~sh
/usr/local/bin/python3 -IB /root/PineaOS-0.3.0-pineacam-arm64.pyz enable
~~~

### 5. 恢复原厂桌面

退出应用、结束运行中的终端和工具任务，保留并使用**安装时的同一份文件**。试用期间和开启自启动后均可执行。

~~~sh
/usr/local/bin/python3 -IB /root/PineaOS-0.3.0-pineacam-arm64.pyz restore
~~~

恢复会撤销安装器添加的启动配置，移除未改动的程序文件和 MiniCPM Go 注册项。原始索引和安装清单保留在 `/var/lib/pineaos-installer-restored-*`。后来安装的应用、改过的文件、服务账户、对话及个人 Key 会保留。若索引被改写到无法安全区分原记录，程序会停止并提示检查备份。若已启用开机桌面且 SSH 无法连接，可关机断电后换回备份卡。[安装器和恢复细节](tools/packaging/README.md)

### 安装后能用哪些功能

v0.3.0 把此前需要在开发板上另装的组件并入同一个离线安装包。使用相同的原厂固件和模型时，普通用户不需要复制开发者的存储卡、配置或账户。

| 功能 | 随包提供 | 设备或使用者提供 |
| --- | --- | --- |
| 桌面和应用 | PineaDesk、PineaSDK、51 个 ARM64 Rust 应用模块和配套硬件服务 | 原厂入口、驱动、MaixPy 运行环境与本地模型。手势分类参数在安装时生成 |
| 宠物与语音 | 六只宠物的图集、动作、参考音色、相机帧与 ISP 扩展、回声消除库 | 离线互动可直接使用。使用云端时自行设置 MAP Key，并按提示授权音视频 |
| MiniCPM Go | 对话与任务、工作区、记忆、技能、独立终端沙箱、Lua、Node、Cordis 和本地 MCP | 在设备上创建自己的会话和文件。[远程 MCP](agent/MiniCPM_Go/docs/remote_mcp.md) 默认禁用，需另行授予服务器与工具权限 |
| 蓝牙与音量 | 蓝牙管理、板载音量控制、BlueALSA 耳机输出 | 默认用板载扬声器，耳机由用户配对并选择输出 |
| 官方 O5 Harness | 保留独立入口，附带本机板况工具 | 使用本机官方程序和设备绑定。仅在兼容配置中注册工具，已存在的同名配置不会被替换 |

- 本包不含用户会话、记忆、照片、录像、个人录音、网络配置、配对记录、API Key 或设备凭据。官方 O5 的设备绑定不自动授权 MiniCPM Go。联网诊断会向 MAP 做不带密钥的连通性检查。
- 终端运行在独立账号和受限文件系统中，仅供处理任务输入。使用第三方插件前请先检查来源和权限。安装本身不启动云端对话。
- MiniCPM Go 云端功能使用自己的 MAP 账户，可能产生费用。要首次配置个人 Key，请先结束当前任务，再在板上交互终端执行下方命令。输入时不回显。安装器不会覆盖已有 Key，恢复桌面也不会删除它。

~~~sh
/usr/local/bin/python3 -IB /root/PineaOS-0.3.0-pineacam-arm64.pyz key
~~~

## 开发者入口

| 想做什么 | 入口 |
| --- | --- |
| 找到相机、设置、相册等 51 个应用 | [应用索引](apps/README.md) |
| 修改桌面、触控、控制中心或窗口管理 | [PineaDesk](desktop/PineaDesk/README.md) |
| 调整绘制、输入法、视觉接口和应用 ABI | [PineaSDK](frameworks/PineaSDK/README.md) |
| 开发对话、工具调用、记忆或语音交互 | [MiniCPM Go](agent/MiniCPM_Go/README.md) · [离线验收](agent/MiniCPM_Go/tools/offline/README.md) |
| 排查系统连接和状态服务 | [网络](services/PineaNetwork/README.md) · [蓝牙](services/PineaBluetooth/README.md) · [板况](services/o5-board-status/README.md) |
| 查看平台、服务和测试边界 | [硬件配置](hardware/pineacam.toml) · [服务清单](system/units.toml) · [迁移说明](docs/MIGRATION.md) |

## 平台分层

[系统单元和配置](system/layout.toml) · [硬件适配](hardware/README.md) · [媒体和电源服务](services/README.md) · [共享资源](assets/README.md) · [模型目录](models/README.md) · [依赖清单](third_party/README.md) · [暂存和校验](tools/deploy/README.md)

框架、应用、Agent 和设备服务按模块独立构建。详细路径和历史兼容方式见[迁移指南](docs/MIGRATION.md)。常用命令也可用 `make check`、`make test` 等目标执行。

## 首次检出

安装 Git、Python 3.12 和 Rust 稳定版工具链。在仓库根目录执行以下命令。基础检查不需要板子、模型密钥或原厂备份。

~~~sh
git clone https://github.com/2351548518/PineaOS.git
cd PineaOS
python -IB -X utf8 tools/pinea.py check
python -IB -X utf8 tools/pinea.py test
rustup target add aarch64-unknown-linux-gnu
python -IB -X utf8 tools/pinea.py arm64
~~~

- `check` 核对已跟踪文件、Python 语法、应用目录和 Agent 能力表、SDK 依赖及服务入口。
- `format` 按语言检查已跟踪的源码。请先按照[格式检查说明](CONTRIBUTING.md#格式检查)准备工具。需要批量整理时加 `--write`。
- `test` 使用合成轨迹检查 Agent 判分与板况服务，只访问本地测试端点。
- `arm64` 对 51 个应用、共享框架、Agent 和设备服务运行离线 Cargo 检查。它不链接板端驱动。

要单独检查系统设置，可以运行 `cargo check --locked --offline --target aarch64-unknown-linux-gnu -p pinea-settings`。应用保留各自的源码、清单、测试与打包入口。修改 SDK 时可在同一提交中更新所有受影响的应用。

## 开发与发布

[开发指南](CONTRIBUTING.md) 说明主机回归、交叉编译和版本管理。[本地资源清单](assets/local.txt) 列出不随 Git 分发的输入。缺少相应资源时不能直接部署完整桌面、手势模型和语音包。

[版本记录](CHANGELOG.md) 分开记录离线候选版和板端验收。此前各子项目记录的版本号和历史测试不等于整个系统已升级。

## 分发范围

公开源码适用于阅读和评估。尚未指定统一的开源许可证。原厂固件、模型、字体、第三方依赖和素材的许可分别适用。仓库不包含 API 密钥、用户照片、个人会话、完整备份或系统镜像。
