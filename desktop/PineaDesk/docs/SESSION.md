# PineaDesk 0.12 系统会话

本页记录 0.12 的部署与数据。当前版本的触屏、启动项和验证结果见 [0.13 修复记录](desktop_repairs.md)。

## 板端架构

本机是 1 GiB 的 MaixCAM2，Linux 4.19.125 aarch64，固件 1.1.12。屏幕逻辑分辨率 640 × 480。沿用厂商 Linux、内核、显示和传感器驱动。图形会话专用于 Maix 应用，未引入 X11 或 Wayland 桌面环境。

1. systemd 按固件原有顺序运行 pineacam-boot。接着直接执行 [C++ 管理器](../launcher/session_manager.cpp)。[pineadesk.service](../../../system/services/pineadesk.service) 已启用。launcher.service 只是同一单元的别名，让启动引导与 MaixVision 的依赖关系继续有效。
2. C++ 进程在前台程序结束时处理应用切换，验证注册表、入口类型、路径及归属。桌面异常结束时自动重新创建前台。连续失败会停用预热和伴侣进入恢复模式。没有旧版 Unix 请求桥接进程。
3. 桌面由 /usr/local/libexec/pineadesk/pineadesk-session 直接启动，已移除 app.info 中的 pinea_desk 条目。资源目录 /maixapp/apps/pinea_desk 仍供摄像头适配器和现有应用按固定路径读取。原厂 /maixapp/apps/launcher 运行目录已删除。
4. 桌面负责物理显示和托管输入。[Rust 模块](../compositor/blit.rs)处理动画合成，Python 适配器通过共享内存与进程内通信转交画面。原生适配器仅接管显示。独立应用关闭后重建桌面，可能短暂黑屏。具体范围见[逐项清单](COMPATIBILITY.md)。
5. 状态采集并入桌面，独立应用前台期间才额外启动短时状态进程。空闲时数据库连接查询后即关闭，最多缓存 3 秒。WAL 数据变化会提前刷新。壁纸与预热选项在用户更改时原子写入 /var/lib/pineadesk/options.json。
6. 系统手势预留左右各 22 个像素、上下各 24 个像素。横向最小位移 60，纵向 58，主方向位移至少为另一方向的 1.25 倍。起点在屏幕中间的滑动由页面处理。授权 AI 的跨应用操作继续使用独立前台，以便核对目标进程和触屏持有者。

## 真机验证

- 热切换后关闭空闲桌面渲染器，约 2.43 秒后确认恢复，包含 450 毫秒稳定性检查。独立打开官方跑分选择页并返回，前后属于同一 C++ 管理进程，未运行测试项目。
- 校验并移除旧启动器后执行一次系统重启。首次 SSH 检查时开机 14.17 秒，桌面已就绪。C++ 管理器 PID 2877，主服务重启次数为 0。最后一次渲染器热更新后 PID 为 4522，Rust 库已验证能加载。最后一轮渲染器和偏好设置改动用热更新验证，没有第二次重启。
- 通过 [模拟触控测试](../tests/navigation_live.py) 访问内置设置、控制中心、AI 操作、后台任务、聊天和托管跑分。两轮分别 76、83 个采样点，背光和显示层均有效。离散采样不能排除单帧闪烁。未访问真实个人相册。
- 四种主题各 7 页，预绘画面与实时绘制的像素和触摸区域相同。预绘读取约 21–27 毫秒，首屏直接绘制约 466–498 毫秒。这是页面素材载入耗时，不是应用首帧时间。
- 本地测试 239 项，231 项通过，8 项跳过。真机另行通过 17 项状态条、2 项偏好读写与 35 个 Python 入口的合成接口检查。未逐个执行应用内业务操作。

| 本地识别与轻量预热，静置 12 秒 | 0.11 PSS | 0.12 PSS | 0.12 单核 CPU |
| --- | ---: | ---: | ---: |
| 管理器 | 17.0 MiB | 0.40 MiB | 0.00% |
| 桌面渲染 | 47.1 MiB | 52.05 MiB | 6.41% |
| 预热解释器 | 26.3 MiB | 27.11 MiB | 0.00% |
| 陪伴识别 | 29.9 MiB | 29.85 MiB | 22.71% |

上表为不同时间的短时采样，渲染器在翻页或使用相册后可能持有更多缓存。最后一次采样的 MemAvailable 约 252 MiB。CPU 占用以一个核心为 100%。重启后 USB SSH、无线默认路由和 MiniCPM Go 服务都正常。系统另报告 DHCPv4/v6 服务端缺少子网声明、networkd-dispatcher 找不到 glib、tee-supplicant 未找到 OP-TEE 设备。这些服务在桌面管理器启动前已失败，未更改其配置。

## 本机维护

查看桌面运行状态可使用以下命令。

```sh
systemctl status pineadesk.service --no-pager
cat /run/pineadesk/state
cd /root/pinea-v012-aq5xf/desk
python3 -B tools/migrate_session.py --check 4fa6f6f9c6a11a854af521cadf8dd6e0c03b361bf06840c35c4bb3a935a25099
```

本次换代前的完整备份在板端 /root/pineadesk-rollback/before-0.12.0.tar.gz 和电脑项目目录（`../backups/before-0.12.0.tar.gz`）。两份 SHA-256 相同。

```text
4fa6f6f9c6a11a854af521cadf8dd6e0c03b361bf06840c35c4bb3a935a25099
```

如需回到 0.11 的引导链，先结束前台操作、语音或后台任务，在该板的 root SSH 终端执行下列命令。恢复会重新部署备份中的原厂组件、旧版服务和松果桌面，保留后来增加的应用登记。它不会恢复系统镜像或固件。板端留存原脚本与压缩包，当前版本的全量回退未在切换成功后实际执行。

```sh
cd /root/pinea-v012-aq5xf/desk
systemctl stop pineadesk.service
python3 -B tools/migrate_session.py --recover-011 4fa6f6f9c6a11a854af521cadf8dd6e0c03b361bf06840c35c4bb3a935a25099
```

如需继续切换至原厂界面，应在恢复到 0.11 后按旧版说明操作。不得直接在 0.12 上使用旧的 launcher.py restore。系统升级后先重新核对应用摘要、SDK 版本及服务文件。
