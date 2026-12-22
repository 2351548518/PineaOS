# 离线导出系统文件

从 PineaOS 根目录使用 Python 3.11 或更高版本运行。脚本只读取本地文件，写入新的暂存目录。不会连接开发板、执行安装脚本或启用任何 systemd 单元。

## 旧组件兼容目录

~~~powershell
python -IB -X utf8 tools/deploy/stage.py build/stage-legacy
python -IB -X utf8 tools/deploy/stage.py build/stage-legacy --verify
python -IB -X utf8 tests/regression/test_stage.py -v
~~~

[路径清单](../../system/layout.toml) 记录从提交 `058e6ef` 迁移的 12 个单元和配置文件。保留桌面两个历史入口，`desktop/PineaDesk/tools/session12.service` 对应当前桌面，`desktop/PineaDesk/tools/pineadesk.service` 对应旧版。导出同时带上 `services/o5-board-status/` 的 7 个配套脚本、配置和测试，让同目录读取单元的安装程序可以找到服务文件。其余组件仍需按各模块的说明单独构建。

默认共 19 个文件，另有相对路径的 `SHA256SUMS`。目标可为新目录或已有空目录。脚本拒绝覆盖非空目录、经过符号链接或 Windows 联接点的路径，以及包含 `..` 的目标路径。请使用自己控制的本地目录。导出中断时保留已有内容，可另选新目录重试。

## 可选硬件服务

~~~powershell
python -IB -X utf8 tools/deploy/stage.py build/stage-arm64 --hardware
python -IB -X utf8 tools/deploy/stage.py build/stage-arm64 --hardware --verify
~~~

默认从 `services/target/aarch64-unknown-linux-gnu/release/` 读取已构建的 `pinea-camera`、`pinea-audio` 和 `pinea-power`，可用 `--bin-dir` 指定其他本地目录。脚本核对 ELF64 字节序、AArch64 架构、可执行入口和加载段，并检查 [服务及套接字对应关系](../../system/units.toml)。这些检查仅涉及文件格式与路径，不能证明来源可信或板端驱动可用。

本选项在旧目录布局外增加 9 个文件。三组服务和套接字放入 `rootfs/etc/systemd/system/`，三个可执行文件按单元的 `ExecStart` 位置放入 `rootfs/usr/local/libexec/pinea/`。导出不创建 `.wants` 链接。Windows 文件系统无法保留 Linux 权限，后续制作 Linux 镜像时应将二进制和安装脚本设为 `0755`，单元与配置设为 `0644`。

每次导出都会回读完整暂存树。`--verify` 单独运行时只读检查，请带上导出时相同的选项和本地输入。它会重新生成预期清单，拒绝缺失、额外或已修改的文件，并在 Linux 上核对文件权限。
