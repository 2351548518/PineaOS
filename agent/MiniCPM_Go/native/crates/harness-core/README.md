# MiniCPM Go 前台任务核心

这个独立 Rust crate 负责前台计划的解析、校验、超时和回执顺序。相机、相册、设置和宠物的实际操作仍由 PineaSDK 的前台应用执行。核心只保留步骤编码和时间戳，不接触图片、文件路径、语音或账号。

## 编译与检查

在本目录运行下列命令，使用 PineaSDK 已安装的 ARM64 工具链，无需下载 crate。

```powershell
python -IBu build.py --tests
python -IBu build.py --tests --check
```

第一条在 MiniCPM_Go/build/harness45 下生成 libgo_harness.so 和 harness-tests。第二条在临时目录重新编译并逐字节校验。编译期间 rustc 会直接执行 checks.rs 的常量测试。在配有对应 Rust 宿主工具链的机器上也可以用 `cargo test --offline` 跑原生测试。

将 sdk_native.py 和 libgo_harness.so 与 SDK 一同暂存到 PineaSDK/app，发布后它们同在 /opt/pineacam/apps16/sdk 目录。ARM64 测试程序和 check_bridge.py 不属于运行时。可在测试目录执行下列两条命令。它们只创建内存中的计划，不操作硬件。

```sh
./harness-tests
python3 -IBu check_bridge.py --installed
```

## 调用约定

- `Runner(steps, start_ms)` 接收由 2 至 8 个固定关键字组成的计划，每次会话最多一个快门。所有时间参数都用同一个单调时钟的整数毫秒。
- `read` 只允许紧跟 `settings`、`camera` 或 `home`。由所在页面确认亮度、相机预览或桌面宠物状态后再提交回执，不触发快门或修改设置。
- `current(offset=0)` 返回计划下标，超出范围或已停止返回 -1。它没有时间参数，执行前要先调用 `status(now_ms)`。
- 可能产生副作用的操作先调用一次 `begin(now_ms)`，检查返回值是否为当前下标。重复领取会停止整个计划。只读预览和当前页面的显示确认允许直接提交回执。
- `ack(name, now_ms)` 只能接受当前步骤的精确名称。返回值是已完成的步骤数，亮度值必须与请求一致。遇到超时、未知写入结果、触摸接管或异常，调用方必须停止，不能重发。
- `status(now_ms)` 的 0 为活动中，1 为已完成。负值依次为无效句柄 -1、超过 35 秒或时钟倒退 -2、回执错误 -3、重复领取 -4、取消 -5。已完成后再调用 begin 或 ack 返回 -6。
- `cancel()` 停止计划，`close()` 释放槽位。上限 16 个并发计划。句柄为不透明票据，不得自行解引用。Rust 使用锁保护固定表。传入的字节缓冲区须在调用期间保持可读且不变。

