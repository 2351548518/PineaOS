# 开发指南

## 提交方式

从 `main` 创建短期分支，例如 `feat/settings-wifi` 或 `fix/agent-receipts`。每次提交聚焦一个可验证的改动，共同影响 SDK、桌面和应用的接口变更可原子提交。并行工作使用独立的 Git worktree，避免共享生成目录。

1. 先读相关模块的 README 和测试，复现问题。
2. 修改源码后更新对应测试。新增应用时同步更新 `project.toml`、Cargo 工作区锁文件、[应用索引](apps/README.md) 及 [Agent 应用目录](agent/MiniCPM_Go/native/agent/runtime/board_catalog.hpp)。
3. 用 `git add <具体文件>` 和 `git diff --cached` 复核提交内容。检查新路径、工作区锁文件、临时输出及敏感信息。
4. 在 PR 中列出测试、未测项及回退办法。合并后以同一提交打包。

## 回归测试

先运行 [基础检查](README.md#首次检出)。完整主机回归使用 Python 3.12、FFmpeg 和隔离的 Python 环境。在 Windows PowerShell 下运行以下命令。

~~~powershell
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r tools/requirements-ci.txt
.venv/Scripts/python.exe -IB -X utf8 tools/pinea.py host
~~~

`host` 检查 SDK、应用、桌面和网络重试。FFmpeg 需在 PATH。缺少硬件、模型或构建产物时，一部分用例会显式跳过，报告中应保留这些数字。CI 使用单独的 Windows 和 Linux 运行器。Linux 原生服务测试依赖 C/C++ 编译器、make、pkg-config、libcurl、GLib 开发文件和 Node.js。

~~~sh
make -C services/PineaNetwork all check
make -C services/PineaBluetooth test
~~~

使用 Gitleaks 8.30.1 扫描待发布内容。配置只排除已核对的测试字面量、头文件校验值和缓存字段赋值。不要按目录跳过整个插件或测试库。

~~~sh
gitleaks dir . --config .gitleaks.toml --redact=100
gitleaks git . --config .gitleaks.toml --redact=100
~~~

## 交叉编译

应用正式打包使用 Windows ARM64 交叉工具链与板端 sysroot。参考 [SDK 构建说明](frameworks/PineaSDK/README.md) 和 [手势权重准备](apps/gesture_classifier/README.md)。下列命令仅在本地构建并核对产物。

~~~powershell
python -IB -X utf8 apps/settings/build.py --test --bundle
python -IB -X utf8 frameworks/PineaSDK/build.py --test --bundle
python -IB -X utf8 frameworks/PineaSDK/build.py --check
~~~

底层 ABI、入口哈希和资源必须配套。重建结果如有差异，先排查编译器、目录映射、换行符、输入字节和 SDK 版本。只为已核验的明确产物添加校验值。

## 发布和回退

- `VERSION` 表示仓库快照，组件各自的固件或应用版本继续独立记录。标签格式为 `v<VERSION>`。候选版标明离线和真机验证范围。
- `python -IB -X utf8 tools/pinea.py package` 从干净的 Git 提交创建源码 ZIP 和 SHA‑256 校验文件。产物位于 `output/`。GitHub 的 Source archive 工作流可手动运行，也可通过版本标签触发。工作流不会安装固件或操作设备。
- 板端发布先备份应用目录、权限、服务和注册表，核验备份，再在空闲设备上按模块更新。记录提交号、固件、工具链、产物摘要和验收项。若服务异常，使用该次板端备份恢复并重测。代码回退使用 `git revert`，已发布的历史不强制重写。
- 性能变更需在同一板型、固件、工作负载和采样时长下对比。列出冷启动和热启动耗时、CPU、常驻内存以及异常样本。模拟器数据不能代替真机性能。
