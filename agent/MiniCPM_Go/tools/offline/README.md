# MiniCPM Go 离线构建与验收

从仓库根目录执行 `Set-Location agent/MiniCPM_Go`。以下命令在该目录运行，不涉及板卡、MAP 调用或用户记录。

## 仅检出源码

以下自检使用 Python 标准库和仓库中的 Rust 源码。`fresh_acceptance.py` 还会检查相邻应用的菜单项、名称和控件绑定。

```powershell
python -IB -X utf8 tests/test_agent_modules.py
python -IB -X utf8 tests/fresh_acceptance.py
python -IB -X utf8 tests/holdout_environment.py --self-test
python -IB -X utf8 tests/transfer_board.py --self-test
```

## Windows 交叉编译

- Rust 编译器和 ARM64 Linux 目标标准库默认位于 `frameworks/PineaSDK/build/toolchain`，链接库位于 `frameworks/PineaSDK/build/sysroot`。需要换路径时设置 `PINEA_TOOLCHAIN` 和 `PINEA_SYSROOT`。编译前台使用固定的虚拟源码前缀 `/pinea`，避免在程序中写入电脑本地路径。
- Zig 默认使用 `desktop/PineaDesk/native/.cross21/ziglang/zig.exe`。可设置 `PINEA_ZIG` 指向匹配版本。C++ 工具链需要在本模块 `build/env70/sys/` 中放入与板子匹配的 GCC 11 和 ARM64 Linux 头文件，包括 `c++/11`、`aarch64-linux-gnu/c++/11`、`cjson`、`openssl`、`sqlite3.h`。需要同时提供 [cross.py](cross.py) 中 `LIBS` 所列六个动态库。
- 上述目录均为本地缓存，未放进版本库。脚本不会下载交叉编译依赖。

```powershell
$env:PATH = "$((Resolve-Path '../../frameworks/PineaSDK/build/toolchain/bin').Path);$env:PATH"
cargo check --workspace --locked --offline --all-targets --target aarch64-unknown-linux-gnu
python -IB tools/rust_build.py --offline --tests
python -IB tools/build_ui.py --test
python -IB native/crates/harness-core/build.py --tests
python -IBu tools/offline/cross.py
python -IBu tools/offline/cross.py native_service
```

Cargo 验证四个 Rust 包的依赖和编译。三个 Python 构建入口分别生成服务运行时、前台、共享库及对应 ARM64 测试程序。`cross.py` 默认生成 C++ Agent 和 25 个测试程序，输出到 `build/env70/`。传入 `native_service` 会将 Rust 运行时与 C++ 服务链接起来。可传入 `worker53` 或 `SUITE` 中的测试名选择单独编译。编译后才会替换旧文件，诊断信息在同目录的 `*.compile` 中。执行单个测试前也要编译 `worker53`。

## 在无网络的虚拟机中运行

Windows Python 需要 `zstandard`。`PINEA_QEMU_CACHE` 指向原开发环境中的 `kernel29` 缓存目录，默认使用 `system/kernel/build/kernel29`。该目录需要 `InRelease`、`main.xz`、`qemu/` 及 `debs/` 中的 BusyBox 和虚拟机内核包。同级目录需要 `kernel27/hostdeps-index/jammy/Packages.xz`。本模块 `build/env70/emulation/` 需有 `universe.xz`、`qemu-user-static.deb` 及 [packages.py](packages.py) 所列的 ARM64 依赖包。脚本仅从本地加载，使用已有的 Ubuntu 清单摘要、包摘要与 QEMU 目录摘要核验输入。

```powershell
$env:APPS70 = '1'
python -IBu tools/offline/run.py --rust
```

`APPS70=1` 添加 52 项合成应用元数据，核对候选筛选和目录读取。默认使用 WHPX，若宿主机未启用虚拟化，可尝试 `$env:ACCEL70 = 'tcg'`。运行时虚拟机没有网卡、持久化磁盘或传感器。脚本检查低权限身份、Agent 无任务启动行为、每个测试的退出码以及整组状态。默认 C++ 测试通过会输出 `PASS70 25`。`--rust` 加入调度、IPC 两个 Rust 单测程序和服务启动检查，对应 `PASS70 27`。共享库单测、真实模型、驱动与板上交互需分开验证。每次运行的哈希和串口日志保存在本地 `build/env70/emulation/`。

加上 `--ui` 可运行前台的 ARM64 测试程序。先执行 `tools/build_ui.py --test`，在 `build/env70/emulation/` 预置 Jammy 的 `libfreetype6.deb`、`libbz2-1.0.deb`、`libpng16-16.deb` 和 `fonts-arphic-uming.deb`。虚拟机只在内存中使用替代中文字体，校验包摘要，挂载临时伪终端。不会读取板载字体或开启网络。`--rust --ui` 对应 `PASS70 28`。两个需要真实系统服务的前台测试默认跳过。

```powershell
python -IBu tools/offline/run.py --rust --ui
python -IBu tools/offline/run.py session_repair summary answer_delivery runtime_artifacts
```

[会话纠错测试](../../tests/session_repair.cpp) 只替换模型回复，使用实际运行时和临时 SQLite 数据库。断言任务终态、工具调用次数与顺序、错误反馈以及权限边界。模型请求脚本固定，结果不能换算为在线模型成功率。

如需额外检查系统服务，先准备仓库根目录下 `services/target/lease-tests` 和 `services/target/aarch64-unknown-linux-gnu/release/` 中的 `pinea-audio`、`pinea-camera`、`pinea-power`。运行 `python -IBu tools/offline/run.py --rust --hardware` 将加入资源租约单测，检查三个服务没有收到激活套接字时能否拒绝启动。完整通过会显示 `PASS70 28`。这些测试不接触实际硬件。

完整部署还需[本地资源与身份配置](../../README.md#电脑工作台与部署)。
