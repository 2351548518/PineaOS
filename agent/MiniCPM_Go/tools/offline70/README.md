# MiniCPM Go 离线构建与验收

从仓库根目录执行 `Set-Location agent/MiniCPM_Go`。以下命令在该目录运行，不涉及板卡、MAP 调用或用户记录。

## 仅检出源码

以下自检使用 Python 标准库和仓库中的 Rust 源码。`fresh68.py` 还会检查相邻应用的菜单项、名称和控件绑定。

```powershell
python -IB -X utf8 tests/fresh68.py
python -IB -X utf8 tests/holdout70.py --self-test
python -IB -X utf8 tests/transfer70.py --self-test
```

## Windows 交叉编译

- Rust 编译器和 ARM64 Linux 目标标准库默认位于 `frameworks/PineaSDK/build/toolchain`，链接库位于 `frameworks/PineaSDK/build/sysroot`。需要换路径时设置 `PINEA_TOOLCHAIN` 和 `PINEA_SYSROOT`。编译前台使用固定的虚拟源码前缀 `/pinea`，避免在程序中写入电脑本地路径。
- Zig 默认使用 `desktop/PineaDesk/native/.cross21/ziglang/zig.exe`。可设置 `PINEA_ZIG` 指向匹配版本。C++ 工具链需要在本模块 `build/env70/sys/` 中放入与板子匹配的 GCC 11 和 ARM64 Linux 头文件，包括 `c++/11`、`aarch64-linux-gnu/c++/11`、`cjson`、`openssl`、`sqlite3.h`。需要同时提供 [cross.py](cross.py) 中 `LIBS` 所列六个动态库。
- 上述目录均为本地缓存，未放进版本库。脚本不会下载交叉编译依赖。

```powershell
python -IB tools/build_ui53.py --test
python -IB native/crates/harness-core/build.py --tests
python -IBu tools/offline70/cross.py
```

前两条命令生成 Rust 前台、共享库及对应的 ARM64 测试程序。最后一条命令生成 C++ Agent 和默认 22 个测试程序，输出到 `build/env70/`。可传入 `worker53` 或 `SUITE` 中的测试名选择单独编译。编译后才会替换旧文件，诊断信息在同目录的 `*.compile` 中。执行单个测试前也要编译 `worker53`。

## 在无网络的虚拟机中运行

Windows Python 需要 `zstandard`。`PINEA_QEMU_CACHE` 指向原开发环境中的 `kernel29` 缓存目录，默认使用 `desktop/PineaDesk/build/kernel29`。该目录需要 `InRelease`、`main.xz`、`qemu/` 及 `debs/` 中的 BusyBox 和虚拟机内核包。同级目录需要 `kernel27/hostdeps-index/jammy/Packages.xz`。本模块 `build/env70/emulation/` 需有 `universe.xz`、`qemu-user-static.deb` 及 [packages.py](packages.py) 所列的 ARM64 依赖包。脚本仅从本地加载，使用已有的 Ubuntu 清单摘要、包摘要与 QEMU 目录摘要核验输入。

```powershell
$env:APPS70 = '1'
python -IBu tools/offline70/run.py
```

`APPS70=1` 添加 52 项合成应用元数据，核对候选筛选和目录读取。默认使用 WHPX，若宿主机未启用虚拟化，可尝试 `$env:ACCEL70 = 'tcg'`。运行时虚拟机没有网卡、持久化磁盘或传感器。脚本检查低权限身份、Agent 无任务启动行为、每个测试的退出码以及整组状态。输出 `PASS70 22` 表示默认 C++ 测试全部通过。Rust 测试、真实模型、驱动与板上交互需分开验证。每次运行的哈希和串口日志保存在本地 `build/env70/emulation/`。

完整部署还需[本地资源与身份配置](../../README.md#电脑工作台与部署)。
