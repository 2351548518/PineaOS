# PineaOS

[![CI](https://github.com/2351548518/PineaOS/actions/workflows/ci.yml/badge.svg)](https://github.com/2351548518/PineaOS/actions/workflows/ci.yml)

面向松果 CAM 的桌面、应用和智能体开发仓库。当前适配 AX630C、1 GiB 内存和 640 × 480 触控屏。代码运行在板载 Linux 上，此仓库提供源码和构建工具，暂不提供可直接刷写的固件镜像。

## 从哪里开始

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
