# 从平铺项目迁移到 PineaOS

原来每个应用在 `projects/` 下独立开发。现在一套板端软件共同维护一个 Git 历史，每个应用仍有独立清单、源码、测试和打包入口。跨应用修改、桌面接口升级和 Agent 能力更新可以在同一个提交中验收。

| 原项目位置 | 当前路径 | 作用 |
| --- | --- | --- |
| `projects/PineaDesk` | [desktop/PineaDesk](../desktop/PineaDesk/README.md) | 系统桌面、窗口、输入与显示 |
| `projects/PineaSDK` | [frameworks/PineaSDK](../frameworks/PineaSDK/README.md) | 公共 SDK、构建器与宿主适配 |
| `projects/MiniCPM_Go` | [agent/MiniCPM_Go](../agent/MiniCPM_Go/README.md) | 智能体、会话、语音和工具 |
| `projects/<应用 ID>` | [apps](../apps/README.md) | 51 个应用，按原 ID 分目录 |
| `projects/PineaNetwork` | [services/PineaNetwork](../services/PineaNetwork/README.md) | 网络状态与后台检查 |
| `projects/PineaBluetooth` | [services/PineaBluetooth](../services/PineaBluetooth/README.md) | 蓝牙和音频服务 |
| `projects/o5-board-status` | [services/o5-board-status](../services/o5-board-status/README.md) | 板况工具服务 |

[硬件配置](../hardware/pineacam.toml) 供校验工具和 Cargo 选择目标。[服务索引](../system/units.toml) 区分当前入口和历史方案，各服务的实际 unit 保留在模块内。原厂镜像、内核二进制和厂商整套 SDK 保留在仓库外。旧参考仓库的 Git 历史不并入本仓库。

## 已有环境

从旧目录选择性复制后，用 SHA‑256 核对原始内容，再修改构建路径和兼容检测。原目录未作为新项目的运行依赖。历史版本如需回查，可从原备份按项目读取。注意不要在两棵目录上同时继续开发。

从新仓库根执行以下命令可以列出 12 个仅本机使用的资源。第二条仅供已有旧工程的开发者使用，按清单复制缺少的文件，遇到不一致的已有文件会停止。不会扫描用户相册或读取个人密钥。

~~~powershell
python -IB -X utf8 tools/pinea.py assets
python -IB -X utf8 tools/pinea.py assets --from-projects ../projects
~~~

桌面和 MiniCPM Go 的 PET2 资源也可以运行 `python -IB desktop/PineaDesk/tools/pets32/bake.py` 重新生成。手势分类模型参见[导出步骤](../apps/gesture_classifier/README.md)。无权重时仅能测试页面和协议，不可发布该应用。Node 依赖包、语音和历史多媒体夹具需自行准备。原厂图标与备份不随源码分发。

| 变量 | 本地配置 |
| --- | --- |
| `PINEA_TOOLCHAIN` | 包含 rustc 和 ARM64 目标标准库的目录 |
| `PINEA_SYSROOT` | 与板端系统匹配的链接文件目录 |
| `PINEA_BACKUP_ROOT` | 包含 `pre-rust-016` 的备份根目录，旧环境可指向 `../projects/_backups` 的绝对路径 |
| `PINEA_ZIG`、`PINEA_QEMU_CACHE` | Zig 可执行文件、离线虚拟机依赖缓存 |
| `PINEA_SSH_HOST`、`PINEA_SSH_USER`、`PINEA_SSH_FINGERPRINT` | 本机目标、用户和独立核实的主机指纹 |
| `PINEA_SSH_KEY`、`PINEA_MAP_KEY_FILE` | 仓库外的私钥文件、单行 MAP 密钥文件路径 |

配置仅按需设置在本地环境中。不要提交包含这些值的环境文件。旧目录的设备专用脚本、日志、测试照片和还原包仍留在原位置。

## 迁移验收范围

- 根工作区包含 51 个应用和 PineaSDK。独立的 go-harness 保留原有 panic 和链接策略。应用与 Agent 目录校验还覆盖 MiniCPM Go、PineaDesk 和两个桌面交互入口。
- 首次迁移在本地重新构建了 51 个应用的 ARM64 库、测试程序及安装包。SDK 和应用共 156 个产物通过重复构建比对。桌面前端及图形库完成交叉编译。
- MiniCPM Go 使用 52 项合成应用数据运行 22 组 QEMU 测试。详见[离线验收说明](../agent/MiniCPM_Go/tools/offline70/README.md)。
- [原有 70 与 70b 记录](../agent/MiniCPM_Go/docs/QA70.md) 仍可查阅。迁移不更新设备。板端应用状态以设备实际安装为准，历史测试数字不代表当前构建已上板。

若要回退工作区，停止使用新目录并重新打开保留的旧工程即可。若已另行部署到板端，还需使用同一批次的设备备份恢复。
