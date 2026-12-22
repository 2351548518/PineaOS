# 系统设置 · settings

[网络检测与异常处理](../../services/PineaNetwork/README.md) · 分别查看 Wi-Fi 接入和 MAP 可达性，重新检测不会断开热点。

[原生配置、网络状态和共享宿主实测](../../frameworks/PineaSDK/native_host/README.md)记录本版改动、兼容范围和恢复方法。

[Rust 实现范围、真板性能对照和恢复说明](docs/settings_performance.md)涵盖原生菜单字模、设备适配器按需加载和显示线程空闲调度。

16 个入口按两列四行分成两页。左右滑动或点底部按钮翻页。右上角打开系统控制中心。

- 第一页左侧第二行进入[蓝牙](../../services/PineaBluetooth/README.md)。可搜索、配对、管理信任、切换耳机播放，也可从电脑或手机接收文字，再从键盘粘贴。

- 已连接 Wi-Fi 或[旧热点关闭、设备正在自动重连](docs/hotspot_recovery.md)时，进入「网络 → 选择 Wi-Fi」即可选择其他网络，也可以用「扫码配网」。确认前保留当前配置。切换取消或失败会尝试恢复旧网络的自动连接。
- [输入 Wi-Fi 密码](docs/password_entry.md)时默认持续显示本次手动输入的字符。点右侧「隐藏」可改成圆点，点「显示」恢复明文。长密码可在输入框内左右滑动核对。
- 「确认临时连接」不会写入开机配置。需要重启后继续连接时，进入「保存选项」并按提示长按确认。固件会在启动分区以明文保存密码。
- USB 选项修改下一次启动的配置。电源操作需长按确认。存在远程会话或无法核实连接状态时，相关更改受限。
- MaixPy 可在确认后查询 PyPI 公开版本。公开版本未经本板兼容性验证，页面不安装软件。运行库只检查本机文件。

无线连接状态机见 [src/wifi.rs](src/wifi.rs)，本地网络接口见 [settings_wireless.py](app/settings_wireless.py)。

## 项目与构建

[Rust 界面](src/settings.rs) 通过 [PineaSDK](../../frameworks/PineaSDK/README.md) 的 ABI 16 接收触摸和绘制事件，[设备适配层](app/settings_adapter.py) 负责板端接口。部署阶段见 [project.toml](project.toml) 中的 `status` 和[项目索引](../README.md)。

在电脑上进入本项目目录运行以下命令。

```powershell
python -B build.py --test --bundle
```

构建产物为 ARM64 应用库 `build/libapp.so`、板端 Linux 测试程序 `build/tests` 和独立更新包 `build/settings.zip`。更新包需要板端已安装的 PineaSDK 16。可加 `--release` 启用 ThinLTO。构建只在电脑上生成文件，不会自动安装或运行板端测试。

电脑可运行 `python -B -m unittest discover -s tests`。模拟测试使用临时配置，不操作真机。详见[连接保护、恢复与功能限制](PORT.md)。

## 原版备份

在此目录运行 `python -B build.py --verify` 可核对电脑上的 [本地 pre-rust-016 快照](../README.md) 和 `maixapp/apps/settings` 中的文件。

需要查看原始目录时，运行 `python -B build.py --export-original` 可在本机备份根目录下生成单独的 `settings.tar`。归档可能含设备配置，请勿公开。两条命令均不修改开发板。


## 设置菜单字模

`src/menu_masks.bin` 只包含固定界面文字的像素掩码，和 `src/menu_masks.rs` 配套。若改动菜单文字，在装有对应 SDK 字体的板端暂存目录中用 [menu_masks.py](tools/menu_masks.py) 重新生成这两个文件，再拷回本目录的 `src` 并重新构建。命令为 `python3 -IB menu_masks.py settings.rs out`。
