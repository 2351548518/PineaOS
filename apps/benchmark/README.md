# 跑分 · benchmark

打开页面只选择测试项目。点「开始测试」并确认后，才会运行相应负载。支持 CPU、计算机视觉、显示、NPU 和短时稳态测试。运行中可停止，程序按温度与超时条件保护设备。

成功完成的最近 16 份记录保存在 `/root/benchmark/pinea/history-v2.json`，可从历史页导出 CSV。测试使用独立的计时方法，建议在同一版本和相近温度下比较。显示耗时包含托管提交和限帧，不等同于屏幕的物理刷新率。

## 项目与构建

[Rust 界面](src/benchmark.rs) 通过 [PineaSDK](../../frameworks/PineaSDK/README.md) 的 ABI 16 接收触摸和绘制事件，[设备适配层](app/benchmark_adapter.py) 负责板端接口。部署阶段见 [project.toml](project.toml) 中的 `status` 和[项目索引](../README.md)。

在电脑上进入本项目目录运行以下命令。

```powershell
python -B build.py --test --bundle
```

构建产物为 ARM64 应用库 `build/libapp.so`、板端 Linux 测试程序 `build/tests` 和独立更新包 `build/benchmark.zip`。更新包需要板端已安装的 PineaSDK 16。可加 `--release` 启用 ThinLTO。构建只在电脑上生成文件，不会自动安装或运行板端测试。

电脑可运行 `python -B tests/test_benchmark_adapter16.py` 做模拟测试。详见[指标定义、温度限制及短测方法](PORT.md)。[硬件短测脚本](tests/smoke.py) 会运行实际负载。

## 原版备份

在此目录运行 `python -B build.py --verify` 可核对电脑上的 [本地 pre-rust-016 快照](../README.md) 和 `maixapp/apps/benchmark` 中的文件。

需要查看原始目录时，运行 `python -B build.py --export-original` 可在本机备份根目录下生成单独的 `benchmark.tar`。归档可能含设备配置，请勿公开。两条命令均不修改开发板。
