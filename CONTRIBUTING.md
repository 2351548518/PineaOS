# 开发指南

## 提交方式

从 `main` 创建短期分支，例如 `feat/settings-wifi` 或 `fix/agent-receipts`。每次提交聚焦一个可验证的改动，共同影响 SDK、桌面和应用的接口变更可原子提交。并行工作使用独立的 Git worktree，避免共享生成目录。

1. 先读相关模块的 README 和测试，复现问题。
2. 修改源码后更新对应测试。新增应用时同步更新 `project.toml`、Cargo 工作区锁文件、[应用索引](apps/README.md) 及 [Agent 应用目录](agent/MiniCPM_Go/native/agent/context/board_catalog.hpp)。
3. 用 `git add <具体文件>` 和 `git diff --cached` 复核提交内容。检查新路径、工作区锁文件、临时输出及敏感信息。
4. 在 PR 中列出测试、未测项及回退办法。合并后以同一提交打包。

## 源码规范

源码文件使用简短的英文小写下划线命名，例如 `screen_operator.py`、`board_acceptance.py`。版本、批次和开发轮次放在 Git 历史或发布清单中。算法、协议和硬件型号中的必要数字可保留，例如 `o5_native.cpp` 和 `i2c`。新增技术名词时同步维护 [文件检查器](tools/quality/source_style.py) 和 [正反例](tests/integration/test_source_style.py)。约定入口如 `__init__.py`、`Makefile` 及带优先级的系统脚本保留原语义。

全仓库使用 UTF-8 无 BOM，源文件以换行结束，去除行尾空格，缩进遵循 [.editorconfig](.editorconfig)。Windows 命令脚本使用 CRLF，其他源码使用 LF。Rust 按 rustfmt 约定编写，Python 遵循 PEP 8，C/C++ 使用 [.clang-format](.clang-format) 中的 LLVM 派生样式，避免在同一行堆叠多条语句。代码格式调整与行为修改分开评审，涉及序列化、测试向量和二进制校验的源文件需逐一核实输出。

[旧路径索引](tools/quality/source_names.toml) 记录仓库内文件的移动。可运行 `python -IB -X utf8 tools/quality/source_style.py --lookup agent/MiniCPM_Go/app/runtime/bridge54.py` 查询。继续移动文件时同步更新映射目标。新增文件先暂存再运行 `python -IB -X utf8 tools/pinea.py check`。CI 自动检查命名、大小写冲突、路径映射、文本编码、制表符和行尾空白。检查器还核对 C/C++ 和 Rust 的本地引用、Python 模块与标准库的重名、JSON/TOML 语法和重复键。

目录使用 ASCII 名称，避免新增迭代编号。硬件、应用及服务标识原样保留。型号、固件标识和系统加载顺序所需的数字按具体名称或完整路径核对。文档与发布清单也应以用途命名。后续目录迁移应一起更新构建入口、评测脚本和兼容路径表。

板端文件名、服务名、评测批次 ID 和 ABI 与源码名分别维护。部署使用 [Agent 映射](agent/MiniCPM_Go/tools/layout.py) 和 [桌面映射](desktop/PineaDesk/tools/desk_sources.py)。冻结评测脚本改动会影响源码摘要，应核对新旧差异并更新直接引用的源码校验值，历史采集结果沿用原始批次及回执 ID。运行 `python -IB -X utf8 agent/MiniCPM_Go/tests/recheck_apps.py --self-test` 可离线验证评测加载、正反例和不同批次隔离。

## 格式检查

在仓库根目录准备格式工具。CI 使用 Rust 1.100.1 的 rustfmt，Python 工具版本固定在 [requirements.txt](tools/quality/requirements.txt)，网页脚本使用 Prettier 3.7.4。以下为 Windows PowerShell 示例，工具安装在本地忽略目录中。

~~~powershell
python -m venv .local/format
.local/format/Scripts/python.exe -m pip install -r tools/quality/requirements.txt
npm install --prefix .local/format --no-audit --no-fund --ignore-scripts prettier@3.7.4
rustup toolchain install 1.100.1 --profile minimal --component rustfmt
$env:PATH = "$PWD\.local\format\Scripts;$PWD\.local\format\node_modules\.bin;$env:PATH"
$env:RUSTUP_TOOLCHAIN = "1.100.1"
python -IB -X utf8 tools/pinea.py format
~~~

Linux 环境将虚拟环境的 `bin` 和 `node_modules/.bin` 加入 PATH，参见 [CI 工作流](.github/workflows/ci.yml)。`make format` 和 `tools/pinea.py format` 默认只检查。新增文件先暂存。批量改写前请检查工作区，完成后复核差异。

~~~sh
python -IB -X utf8 tools/pinea.py format --write
git diff --check
python -IB -X utf8 tools/pinea.py format
python -IB -X utf8 tools/pinea.py check
~~~

- Ruff 检查 Python 语法、未定义名称和高风险表达式。rustfmt 按跟踪路径逐文件检查，避免重写模块树旁的生成物。clang-format 保持头文件顺序。网页和脚本分别使用 Prettier 与 shfmt。
- [受保护输入](tools/quality/format_inputs.toml) 逐文件核对 SHA-256。升级生成器、固件入口或冻结测试时，先验证消费者和历史数据，再显式更新对应记录。所有文件仍接受命名和文本检查。Makefile 与 Windows 命令脚本保留各自缩进和换行约定。
- 通过 [命名映射](tools/quality/source_names.toml) 查询旧路径。板上应用 ID、二进制入口、导入别名和 ABI 可含协议版本号。修改兼容接口时需单独验证板端包、构建脚本和旧版本升级。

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
