# 桌面右上角的电量和 Wi‑Fi

点击宠物气泡右边的 Wi‑Fi 或电池，均可打开控制中心。顶部下滑手势仍然可用。状态卡替代原有的齿轮，翻页时固定在顶部。

板上以实测数值和示例气泡绘制的页头（`system39/header.png`）

白天整页示例（`system39/home.png`） · 夜间整页示例（`system39/evening.png`） · [生成整页预览](../tools/preview_status.py)

## 怎样读图标

右上角的七种状态（`system39/board-states.png`）

第一格由板端读数生成，其余六格是模拟输入。自左至右为满格信号、100%、充电到 100%、低电量、断开连接、电量和连接状态未知、已连接但信号强度未知。

- 电池内为百分数。充电时图标变绿并显示闪电。未充电且电量 ≤ 20% 时变红。电池缺失或读数无效时显示 `--`，保留真正的 0%。
- Wi‑Fi 从一个深色圆点逐级增加到三道弧线。斜线表示断开，青绿色圆点配灰色弧线表示已连接但未取得信号强度，问号表示未读到连接状态。图标仅反映无线链路，不探测互联网可达性。

## 数据与性能

[采集模块](../app/pacing.py)读取板载 CW2015 的 `/sys/class/power_supply/cw2015-battery/uevent`，采用 [Linux power supply 接口](https://www.kernel.org/doc/html/latest/power/power_supply_class.html) 的容量和充电状态。连接 USB 时这块板曾报告 `Discharging`，此时不显示闪电。未拔插电源或校准电芯。

通过 `/sys/class/net/wlan0/operstate`、`carrier` 和 `/proc/net/wireless` 读取当前链路。信号分档采用 −78、−67、−55 dBm 三个阈值，各有 2 dB 的迟滞区间，减少临界值附近的跳动。无需扫描热点、读取密码或访问外网。

[桌面主循环](../app/main.py)在回到桌面和可见空闲时按需采样，Wi‑Fi 最快每 2 秒，电量最快每 10 秒。没有新增常驻进程。[状态卡](../app/desktop_ui.py)只缓存最近四种读数的图块。只有读数变化时才更新该状态，保留原有时钟、壁纸和应用网格缓存，其他页下次显示时同步更新。

## 验证记录

- 采样计时（`system39/readings.log`）为板上 16 次读取的结果。电量和 Wi‑Fi 的中位耗时分别约 1.0 和 3.2 毫秒。
- 桌面回归 220 项（`system39/units.log`）和图层合成 6 项（`system39/layers.log`）均通过。包含[输入、点击分发与翻页缓存](../tests/test_meters.py)和[数字边界、四种主题、六种宠物](../tests/test_status_ui.py)测试。使用模拟事件检查点击和断网逻辑，未实际断开网络。
- 安装后绘制（`system39/render.log`）使用[板端脚本](../tests/qa_status.py)核对运行程序的哈希，再通过已安装的绘图模块生成示例页头。未读取屏幕、相机或个人消息。
- 预检（`system39/preflight.log`） · 安装（`system39/install.log`） · 当前版本（`system39/check.log`） · 恢复检查（`system39/restore.log`）

## 备份和恢复

电脑上 `build/system39/before/` 保留四个更新前的文件和清单。板端快照为 `/root/pineadesk-rollback/meters39-f64188qs`。在板上可运行以下只读检查。

```sh
cd /root/pinea-v022-session/desk
python3 -IBu tools/publish_status_bar.py --check
python3 -IBu tools/publish_status_bar.py --check-restore meters39-f64188qs
```

如需恢复齿轮入口，回到空闲桌面，在上述目录执行 `python3 -IBu tools/publish_status_bar.py --idle-restore meters39-f64188qs`。这会重启桌面服务。本次已核验快照，未实际回退。
