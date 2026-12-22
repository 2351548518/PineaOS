# 松果 CAM 语音查询板子状态

在松果 CAM 的 **MiniCPM-O Harness** 中点击「开始」，问「看看板子现在还有多少内存、多少存储，开机多久了？」也可以只问「还能存多少东西？」。刚安装工具时请先退出已打开的 Harness，再从首页进入。

前台 MiniCPM-o 5 通过 `get_board_status` 获取实时数值。状态服务仅使用 Python 标准库，读取系统统计，不占用摄像头、麦克风、扬声器或 NPU，不需要单独的 API Key。语音会话使用 Harness 的 MAP 绑定和网络，调用结果会回传给模型。板上离线时仍可以直接请求本机 HTTP 接口。

## 接口与文件

- `board_status.py` 仅监听板上 `127.0.0.1:18765`，接收 `POST /board-status`，参数为 `{}`。每次重新采样。
- `memory_available_mib` 和 `memory_total_mib` 来自 Linux 的 MemAvailable、MemTotal，包含可回收内存的估计值。系统为摄像头等硬件预留的内存不包含在 MemTotal 内。
- `root_free_gib` 和 `root_total_gib` 是根分区可用和总容量。`uptime_seconds` 是本次开机后的整秒数。`summary` 为可朗读的中文摘要。
- `tool.json` 定义前台 HTTP 工具。`configure.py` 优先使用已有 `/root/o5_config.json`，首次使用完整官方模板。修改已有文件前会在板上保存私有的 `o5_config.before-status.*.bak`，相同工具不重复添加，遇到同名异配置会停止。请勿上传配置或备份。
- `pineacam-board-status.service` 使用 systemd 临时分配的独立低权限账号 `pinea-status`，随系统启动。程序目录为 `/opt/pineacam/o5-board-status`，无需改动官方 OTA 目录。

## 已安装的板子升级隔离策略

这台板子的 Linux 4.19.125 内核未启用内存和任务数量 cgroup 控制器。新版对单进程服务设置 96 MiB 虚拟地址空间上限、32 个文件描述符、独立账号下至多 1 个任务，禁止生成 core 文件和扩展普通文件。地址空间上限包含共享库和映射，不等于常驻内存。启动时跳过 Python site 扩展、字节码写入和主机名反查。

服务通过只读根挂载、私有设备目录和隐藏主目录隔离板端文件，保留对 `/proc/meminfo`、`/proc/uptime` 以及根文件系统容量的查询。动态账号有独立的临时目录。服务不持有 Linux capabilities，只允许 IPv4 套接字，额外通过 seccomp 禁止 connect 和创建子进程。它继续共享本机的回环网络。接口为同机程序提供非敏感统计，不提供身份认证，也没有实施网络防火墙。参见 [systemd 249 的进程隔离与资源限制说明](https://github.com/systemd/systemd/blob/v249/man/systemd.exec.xml)及[系统调用组定义](https://github.com/systemd/systemd/blob/v249/src/shared/seccomp-util.c)。

已运行原版的配对板请使用专用升级流程。先在电脑上运行 `python -BS -m unittest discover -s . -p "test*.py"`。将 `board_status.py`、`pineacam-board-status.service`、`release_status.py` 放入板端 root 独占的暂存目录。不要直接覆盖板上的程序或单元。在该目录以 root 运行以下命令。

```sh
python3 -IBu release_status.py --check
python3 -IBu release_status.py --install
```

安装脚本只支持当前已知版本到本次候选版本的更新。它校验文件摘要，备份到 `/root/pineacam-status-rollback`，重载 systemd 单元并重启状态服务。安装后检查接口、实际进程权限、seccomp、资源上限、根挂载及设备。失败会尝试恢复旧文件和服务。不会写入 Harness 配置或重启系统。保存输出的 `status26-xxxxxxxx` 备份名，在暂存目录内将下方示例值替换成实际备份名。

```sh
name=status26-xxxxxxxx
python3 -IBu release_status.py --verify "$name"
systemctl show pineacam-board-status -p ActiveState -p MainPID -p NRestarts
# 仅需要恢复旧版时执行下一行
# python3 -IBu release_status.py --restore "$name"
```

## 从 Windows 首次安装

已验证环境为 MaixCAM2、Ubuntu 22.04、MaixPy 4.12.6、Python 3.13、松果应用套件 1.1.12。需要已安装支持自定义 HTTP 工具的 Harness。请先从板子屏幕退出该应用。以下命令在仓库内的 `services/o5-board-status` 目录执行。先把环境变量 `PINEA_SSH_HOST` 设为 USB 网卡对应的板端地址。

```powershell
if (-not $env:PINEA_SSH_HOST) { throw "请设置 PINEA_SSH_HOST" }
$board = "root@$env:PINEA_SSH_HOST"
$dest = '/opt/pineacam/o5-board-status'
python -B -m unittest -v
ssh $board "mkdir -p $dest"
scp board_status.py tool.json configure.py pineacam-board-status.service install.sh test_status.py test_status_isolation.py release_status.py "${board}:$dest/"
ssh $board "cd $dest && python3 -B -m unittest -v && sh install.sh"
```

安装脚本重启本项目服务、探测接口、注册工具并启用开机启动。首次启动时 curl 会在端口尚未就绪时重试。以最后的状态数据、`active` 与 `enabled` 为准。仅修改查询逻辑时，更新 `board_status.py` 后执行 `systemctl restart pineacam-board-status` 即可。

## 在板上验证

通过 SSH 登录后执行以下命令。

```sh
systemctl is-enabled pineacam-board-status
systemctl is-active pineacam-board-status
curl -fsS -H 'Content-Type: application/json' -d '{}' http://127.0.0.1:18765/board-status
free -m
df -h /
cat /proc/uptime
```

要确认实际语音调用，可在提问前运行下列命令。每次成功的工具调用会新增一行 `board-status HTTP 200`。请求路径、参数和正文不会进入访问日志。用 Ctrl+C 退出日志查看。

```sh
journalctl -u pineacam-board-status -n 0 -f
```

如果直接请求有结果，语音却没有新记录，先确认 MAP 已绑定、板子可以上网，并重新进入 Harness。检查前台工具是否被跳过时只需查看启动日志中的工具相关行。避免共享包含凭证或对话的完整日志。

## 停用

先退出 Harness。只从 `/root/o5_config.json` 的 `tools.custom.http` 数组中移除名为 `get_board_status` 的条目，保留其他设置。然后在板上执行 `systemctl disable --now pineacam-board-status`，重新进入 Harness。

参考 [松果 CAM 开发文档](https://github.com/TheNight-Watch/pineacam-docs) 与 [CPM Harness 自定义工具](https://github.com/TheNight-Watch/pineacam-docs/blob/main/docs/03-CPM-Harness.md)。
