# ARM64 安装包维护说明

使用设备请先读[安装与恢复](../../README.md#安装-pineaos)。发布包采用 Python zipapp，板上不需要编译器。校验器仅使用 Python 标准库。安装时的手势参数转换使用原厂 NumPy。原厂驱动、字体、模型和运行时继续由设备提供。

## 变更范围

| 阶段 | 设备上的变化 |
| --- | --- |
| `verify` | 在电脑或板上检查包内清单、文件大小和摘要。执行前先在外部核对下载文件的 SHA-256，包内校验本身不能验证发行人身份。 |
| `check` | 检查原厂启动器摘要、应用目录、服务名、端口、必要库与空间。使用 `/run` 的进程锁防止并发安装。 |
| `install` | 在 `/var/lib/pineaos-installer/` 保存原始 `app.info`、清单和在板上生成的手势分类参数。在 `/maixapp/apps` 新增桌面及 MiniCPM Go 目录，追加 MiniCPM Go 注册项。在 `/opt/pineacam` 放置 SDK 和服务程序，在 `/usr/local/libexec` 安装本机组件，在 `/etc/systemd/system` 添加配套单元。生成本机令牌和服务账户。 |
| `try` | 通过 `/run/systemd/system/launcher.service.d/99-pineaos.conf` 临时切换显示服务。检查会话管理器、前端进程、就绪标志和配套服务。无持久启动配置时，重启清除临时选择。 |
| `enable` | 仅在当前试用仍然就绪时，将同一份配置放到 `/etc/systemd/system/launcher.service.d/99-pineaos.conf`。 |
| `restore` | 只撤销内容与本包相符的启动配置。恢复原厂入口，停止配套单元，按清单核对后清理，存档原索引、清单和本机生成的分类参数。 |

安装器不刷写分区，不替换原厂启动文件，不调整内核。保存的索引仅供恢复应用注册，不能代替原卡备份。用户数据和账户会保留，包括 `/var/lib/minicpm-go` 与 `/var/lib/minicpm-go-ui`。个人 Key 存放在前者的 `map.key`，权限为 0600。转让设备前请单独处理私人数据和账户授权。

## 故障处理

1. 若出现校验失败，重新下载同一发布页的两个文件。若提示目标已存在，不要删除原目录或尝试强制安装。已经成功安装过同一版本时，先用 `status` 判断当前状态。
2. 若 `try` 返回错误，先确认原厂桌面是否恢复。试用且未执行 `enable` 时，正常重启即可回到原厂入口。若只是想清除已安装程序，执行同版 `restore`。
3. 若开机桌面异常但 SSH 可用，优先运行同版 `restore`。如果没有保留安装器，请按原版本重新下载并核验。如果索引有冲突，比较原始备份与当前 `/maixapp/apps/app.info`，避免覆盖后来注册的应用。
4. 若启动配置需要人工恢复，先在 Linux 下挂载备用卡的根分区，确认 `etc/systemd/system/launcher.service.d/99-pineaos.conf` 与本版本 [DROPIN](installer.py) 一致。仅将这一个文件移至该配置目录以外，保留其他启动项及原始文件。正常卸载卡后再启动。回到原厂桌面后运行同版 `restore`。

可在板上用 `systemctl status launcher.service minicpm-go.service pinea-network.service` 查看状态。反馈问题只需提供设备型号、原厂版本、安装步骤和脱敏错误。不要上传完整日志、会话、设备身份或令牌。

## 从准备好的构建目录打包

[源码归档](source.py) 和 [ARM64 安装包](board_release.py) 使用不同的输入。公开 Git 检出本身不含全部编译输入。发布维护者需要与目标系统匹配的本地构建环境。

1. 使用项目工具构建除手势分类以外的 50 个应用的 ARM64 库及 bundle、SDK 的宿主与模型客户端、桌面前端和绘制库、MiniCPM Go UI、Agent 静态库与三个 Rust 服务。保留各模块约定的 build 或 target 输出。参考 [SDK 组装](../../frameworks/PineaSDK/tools/assemble.py)、[桌面构建](../../desktop/PineaDesk/native/compile_frontend.py) 和 [Agent 交叉工具链](../../agent/MiniCPM_Go/tools/offline/README.md)。
   打包器在独立构建目录重新编译手势分类，不启用 `local-weights`。设备端在校验两个原厂输入的大小和 SHA-256 后生成 5904 字节的分类参数，`status` 会核对该文件的摘要。
2. 确保 Agent 离线 sysroot、Zig、GCC 11 ARM64 头文件、桌面 AX 头文件和 Jammy ARM64 的 DRM、GLib、ALSA、SpeexDSP、Lua 开发文件可用。`native_release.py` 的参数目录提供其余头文件和链接库。厂商动态库从设备加载，构建时的符号占位文件不会进入发布包。
3. 从通过检查的干净提交运行以下命令。开发时可给 `board_release.py` 加 `--development`，生成带 `-dev` 标记的临时包，不用于发布。

~~~sh
python -IB tools/packaging/native_release.py /path/to/arm64-headers
python -IB tools/packaging/board_release.py
cd output
sha256sum -c PineaOS-0.2.0-pineacam-arm64.pyz.sha256
python -IB PineaOS-0.2.0-pineacam-arm64.pyz verify
~~~

打包器检查应用 bundle 摘要、桌面模块与前端绑定、MiniCPM Go 和模型客户端摘要、ELF 目标架构和目录白名单。编译产物来自本地构建目录，发布前还须核实构建来源、检查包内文件、扫描敏感信息并测试回退。禁止加入整卡副本、运行时目录、私有语音和内嵌本地权重的构建产物。
