# 本机服务

[系统单元](../system/units.toml) 同时登记网络、蓝牙、板况及媒体服务。单元实体在 [system/services](../system/services/)。三个新服务是独立可执行文件，使用 [同一个 Rust 运行库](runtime/src/lib.rs)，由 systemd 套接字按需拉起。默认不安装、不启用。

| 服务 | 本地接口 | 职责 |
| --- | --- | --- |
| [PineaCamera](PineaCamera/) | /run/pinea-camera.sock | 协调相机与 NPU，支持单独占用或同时申请 |
| [PineaAudio](PineaAudio/) | /run/pinea-audio.sock | 分开管理麦克风和扬声器，支持双工同时申请 |
| [PineaPower](PineaPower/) | /run/pinea-power.sock | 按需返回电量、充电、温度和 CPU 频率 |

请求以 LF 结束，最长 31 字节。HOLD 后接按名称排序的逗号分隔资源，返回单字节 Y、B 或 E，分别表示持有、忙、无效。客户端保持连接，正常释放时关闭写端并等待服务端释放，进程意外退出时由 EOF 回收。STATUS 返回 S1 和本服务占用位图。电源 READ 返回 P1、电量百分比、充电标志、毫摄氏度和千赫兹，读不到数值时返回 -1。电源和相机套接字仅限 root，音频还允许 audio 组供受限语音进程使用。服务不接收图像、音频或任意文件路径。

[Python 客户端](../hardware/clients/pinea_device.py) 按固定顺序申请多服务资源，失败后释放已有申请。没有套接字时兼容旧系统，连接拒绝或设备忙会报告失败。桌面后台读取电量，异常时沿用内核读数。

资源协调只覆盖接入的进程。设备仍由原本的驱动和使用者打开。旧版本和直接访问硬件的程序仍需依靠原有设备锁。服务重启会丢失内存中的持有状态，应在设备空闲时切换，出现服务异常后关闭并重新打开相关应用。

## 离线与隔离测试

~~~sh
cargo test --offline --workspace --locked --manifest-path services/Cargo.toml
cargo build --offline --workspace --locked --manifest-path services/Cargo.toml
python3 -IB tests/hardware/services.py
python3 -IB tests/performance/broker.py --bin services/target/debug
~~~

在配置了 Windows ARM64 交叉工具链及 sysroot 的机器运行 `python -IB tools/pinea.py devices`。详见[离线暂存](../tools/deploy/README.md)。测量脚本只访问新建的临时套接字，并在退出时停止自己启动的进程。

## 双 USB 网卡诊断

[usb_link](runtime/src/bin/usb_link.rs) 随 `tools/pinea.py devices` 构建。它是按需运行的 ARM64 命令行工具，无需安装服务。运行前核对目标板有一个 UDC 和两个接口 `usb0`、`usb1`。通过独立的 Wi-Fi 管理通道运行，避免诊断本身在 USB 链路上产生流量。

1. 在板上运行 `./usb_link` 获取初始 JSON。主机端记录两张网卡的收发统计，Windows 可使用 `Get-NetAdapterStatistics`。
2. 在同一开机周期内从主机分别向两条链路发送已知探测，核对路由和对应网卡的发送增量。用独立连接验证应答。向诊断工具输入一个英文句点并回车，取得新的采样。输入结束后工具自动退出。
3. 两个接口都已发出探测且均无响应时，输入英文感叹号并回车。仅这个标记允许判读双路停滞。单纯空闲时用句点即可。计数下降、载波变化和错误增量优先报告。
4. `usb0`、`usb1` 数组依次是接收字节、包、错误、丢弃和发送侧相同四项。`irq` 为所有 CPU 的 DWC3 中断总数。`pending` 为尚待处理的事件字节数，`dsts` 为 DWC3 状态寄存器原值，`pm_ms` 为控制器运行时挂起累计毫秒数。缺失的可选观测记为 `null`。

`dual_probe_failed_flat_irq_with_sof` 表示在提交双路探测失败标记后，两次采样之间收发完成计数和中断均未增加，控制器仍有帧号变化。这只能缩小故障范围。两路都有计数增长也不能代替应用层应答验证。寄存器解码适用于本项目 4.19 版内核的 DWC3 高速设备模式。为避免中断 USB 串口或其他功能，工具不会切换驱动、写寄存器、重置设备或改电源策略。
