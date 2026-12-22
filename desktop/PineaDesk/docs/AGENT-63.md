# MiniCPM Go 前台交接和照片核验

## 控制权

Rust 窗口可以在聊天页让出控制权。桌面在 J 或 T 输入轮询里发送 P，窗口同意就用 P 挂起，拒绝就用 F 继续。挂起的窗口在原套接字上等待 K，恢复时重新绘制。用户主动离开聊天页或操作受控应用，会中止当前操作权。单独待在桌面不会授予新任务前台权限。

操作沿用 desktop.request 和 /run/minicpm-go-screen49/result。生产请求使用 origin=go 和本轮随机 run，后续每个动作还要匹配窗口 owner、动作 tag 和页面版本 rev。目标页变动后须重新观察。跨应用时用 home 关闭本次控制的窗口，在无人接触的桌面短暂保留同一轮的交接权。交接最长 38 秒。挂起窗口仍遵守内存压力回收策略。

| 操作 | 成立条件 | 结果 |
| --- | --- | --- |
| open | Go 已让出或同轮交接有效 | 相机至少有三个实拍预览帧，其他页面沿用原控件校验 |
| release | 当前租约匹配，页面可以独立运行 | 停止自动操作，将应用留给用户 |
| chat | 当前受控窗口或同一轮的桌面交接 | Go 提交第一帧后才回复 chat |
| brightness | 设置中的显示页，用户指定 10 至 100 的整数 | 读回 PWM 或背光设备，页面数值一致后才确认 |
| shutter | 本轮相机租约有效、预览就绪、未暂停且未录像 | 以本轮动作 ID 占位，核验后返回 saved 和 indexed |
| check_photo | 只需本次动作 ID | 只读核验，不打开相册，不重复触发快门 |
| open_photo | 交接有效，文件身份匹配且在相册索引可见 | 单图绘制核验后回复 displayed，用户接管相册 |

消息卡片的 U 加 8 字节照片标识使用同一个单图入口。校验失败回复 N，停在对话中。通过后回复 K，按 P 协议切到相册。原始照片路径、缩略图以及其他相册内容均不通过这些协议发给模型。

## 单次快门的故障处理

1. 在 /var/lib/pineadesk/receipts63 用 16 位小写十六进制动作 ID 独占创建记录。目录权限为 0700。写入前先同步目录，已有记录只允许核验。
2. 编码器在发布 JPEG 前预写目标路径及设备号、inode、大小和修改时间。发布采用不覆盖的硬链接，正常结束后写入包含最终文件变更时间的回执。
3. 断在占位与预写之间，结果未知。断在预写与最终回执之间，只有原 inode、大小、修改时间、链接数、完整性和解码检查都通过才可找回。文件被删除或替换，拒绝用其他照片代替。
4. Rust 相册通过原有 Scan 核验目标确实出现在可见列表。扫描有 4096 个条目上限，核验另有 600 毫秒上限。超限时可能已保存但尚未核实收录。后续只做只读复查。
5. 单图浏览在第一次 tick 前丢弃相册队列，检查生成的首帧，并等桌面显示后确认。进入失败不会转到普通相册列表。

## 回归

从 PineaOS 根目录运行以下离线测试。设备上的 Rust 单元测试使用临时目录，配合已安装 SDK 时可另跑 test_sequence.py --installed。该测试使用模拟镜头和合成 JPEG。

    python -B -m pytest -q desktop/PineaDesk/tests/test_handoff63.py desktop/PineaDesk/tests/test_operator51.py
    python -IB frameworks/PineaSDK/tools/check_apps.py PineaSDK camera photos
    python -IB frameworks/PineaSDK/build.py photos --release --test --bundle

桌面主进程通过 frontend21 内置模块运行。修改 desktop/PineaDesk/app 中的代码后，需同步更新前台二进制与独立子进程会导入的源文件。
