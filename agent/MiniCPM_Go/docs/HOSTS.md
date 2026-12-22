# 在电脑上管理远程主机

双击项目根目录的 [open_remote_host.cmd](../open_remote_host.cmd)。选中「松果 CAM」，点「新建终端」，在新开的 OpenSSH 窗口里登录。密码输入时屏幕不会回显字符。输入 `exit` 退出当前终端。

需要 Windows、包含 Tk 的 Python 3.10 或更高版本，以及 Windows 自带的 OpenSSH 客户端。也可在项目目录的 PowerShell 窗口运行以下命令。

```powershell
python -I -B -X utf8 tools\hosts.py
```

## 选择主机

- 内置松果 CAM 使用[本地 SSH 配置](../README.md#电脑工作台与部署)。更换网络时可点「编辑」调整地址，主机身份依然依据已核验的指纹。
- 「添加」可保存其他主机的显示名、地址、用户名、端口，以及可选的 `SHA256:…` 公钥指纹。填写直连地址时跳过 SSH 配置文件。没有预先固定指纹的主机由 OpenSSH 在首次连接时询问，请从可信渠道核对后再接受。
- 已有 SSH 配置可勾选「使用我信任的 OpenSSH 配置别名」，只填显示名和具体的 `Host` 别名。由 [Windows OpenSSH](https://learn.microsoft.com/en-us/windows-server/administration/openssh/openssh-server-configuration) 读取 `%USERPROFILE%\.ssh\config` 等配置。请选择自己信任的配置，里面的 `ProxyCommand` 或 `Match exec` 等规则可能运行本地程序。使用别名时，工具要求目标主机公钥已受信任。普通终端、状态及传输连接会关闭附加端口转发、代理转发及 X11 转发。
- 切换左侧主机会改变新窗口的目标。已有窗口保持原有连接。每个操作独立登录，可使用 Alt+Tab 在多个终端间切换。「移除」只删除主机列表中的记录。

## 用 SSH 跳板访问内网主机

如果电脑能连接跳板，且跳板获准连接目标主机的 SSH 端口，可使用现有 [ProxyJump](https://man.openbsd.org/ssh_config#ProxyJump) 别名。以下示例展示两端分别配置的写法，示例地址和用户名需替换。工具不会修改你的 OpenSSH 配置。

```text
Host team-jump
    HostName jump.example.org
    User alice
    StrictHostKeyChecking yes
    ForwardAgent no

Host team-target
    HostName device.internal
    User operator
    ProxyJump team-jump
    StrictHostKeyChecking yes
    ForwardAgent no
```

1. 先向管理员核对两端的主机公钥，确保 OpenSSH 已信任两端。主机工具在最终目标上指定 `StrictHostKeyChecking=yes`。跳板由独立的 SSH 子进程读取其自身配置，因此跳板也应显式启用严格校验。
2. 在「添加」里勾选别名选项，输入目标别名 `team-target`。选中它并点「系统状态」。如果两端都需要认证，按窗口中的主机名分别登录。状态信息来自最终目标。关闭窗口或按回车结束。
3. 在同一目标上可再打开终端或 SFTP。遇到指纹不符时先停止连接，检查目标地址与管理员公布的变更。若跳板拒绝转发，请联系管理员确认是否允许访问该目标。

跳板访问要求已有可达的 SSH 通路。它不会主动打洞，也无需在开发板额外开放公网端口。「远端社区」和「板端社区」两个专用转发按钮仅接受已固定指纹的直连主机。团队社区经跳板访问时，参见[社区跨网说明](NETWORK.md)。

## 窗口与文件

| 按钮 | 用法 |
| --- | --- |
| 新建终端 | 申请交互式 TTY，支持补全、方向键、中断和全屏编辑器。每次打开都是独立 Shell。 |
| 文件管理 | 打开 [SFTP](https://man.openbsd.org/sftp) 控制台，用 `pwd`、`ls -la`、`cd`、`mkdir`、`rename` 等命令管理远程文件，`help` 查看帮助，`bye` 结束。 |
| 上传 | 选择电脑上的单个文件，填写含文件名的 Linux 绝对路径，核对主机和路径后确认。远程同名文件可能被覆盖。 |
| 下载 | 填写远程文件路径并选择本地新文件名。先将内容下载到临时目录，成功后移到目标位置，保留已有文件。 |
| 系统状态 | 点击后在独立窗口运行固定的 `uname -sr`、`uptime`、`free -h`、`df -h /`。按回车关闭。 |
| 远端社区 | 通过 SSH 本地转发，在电脑的 `127.0.0.1:18789` 访问远端主机的社区。 |
| 板端社区 | 通过 SSH 反向转发，让可信设备访问电脑 `127.0.0.1:18789` 的社区。须先检查目标服务端不会强制公开监听端口。 |
| 断开所选 | 关闭这条记录关联的本机客户端进程。建议先保存工作并正常退出。强制断开可能中断命令和传输，远程上传文件可能不完整。 |

「窗口已打开」表示本机 OpenSSH 进程还在运行。是否通过认证可从对应窗口确认。若显示退出码 255，检查目标 IP、网络、账号及主机公钥。

单文件传输使用系统 `scp.exe`，远程路径支持中文、英文字母、数字、点号、短横线和下划线。含空格的路径、目录以及需要续传的文件可在「文件管理」中处理。以下命令演示查看应用目录和传输自己指定的文件，请先确认路径及是否会覆盖文件。

```text
ls -la /maixapp/apps
lpwd
lcd ".."
put README.md /tmp/minicpm-go-readme.md
get /tmp/minicpm-go-readme.md "readme from board.md"
bye
```

普通 SSH 会话断开后不保证命令继续运行。若远程 Linux 已安装 tmux，可在终端中手动运行 `tmux new-session -A -s go`。按 Ctrl+B 再按 D 分离，下次使用相同命令接回。工具不会安装 tmux、自动重连或自动重放命令。

## 权限与隐私

终端具有登录账号的真实权限。内置板子使用 root，执行前请自行核对命令。这是独立的电脑端入口，未向模型或网页提供 Shell，也不在开发板上新增网络服务。它不会保存登录密码、私钥、命令输出或模型 API Key。系统 SSH 客户端和远端 Shell 有各自的认证及历史记录策略。

主机资料和上次选中项保存在 `%LOCALAPPDATA%\MiniCPM_Go\hosts.json`。启动管理窗口本身不发起网络连接。选择使用固定指纹的主机并点击操作后，客户端取回目标公钥，与预存指纹匹配后再交给 OpenSSH 严格校验。若 Windows [公钥握手兼容问题](https://github.com/PowerShell/Win32-OpenSSH/issues/2140) 触发，可用已安装的 Paramiko 仅获取并核验公钥，登录仍由 OpenSSH 完成。无法核验时停止操作。请勿用关闭身份校验的方式处理指纹变化。

## 离线测试

```powershell
python -I -B -X utf8 tests\test_hosts.py -v
python -I -B -X utf8 tests\test_proxyjump.py -v
```

第一组测试使用虚构主机、合成公钥和模拟进程。Windows 上还会启动隐藏的管理窗口，并用 `ssh.exe -G -F none` 检查参数解析。

第二组要求 Windows 自带的 OpenSSH 和 Python Paramiko。实际运行 `ssh.exe`，指定临时配置、临时公钥表、禁用身份文件、代理与口令。临时跳板只接受一条本机回环转发，目标在该通道内执行第二次 SSH 握手。两端的密钥都由测试随机生成。测试检查申请终端与固定状态查询的完整流程，目标只返回模拟结果，不执行 Shell 命令。另两项分别将跳板、目标的可信公钥换成错误的公钥，确认对应主机在认证前被拒绝。没有连接实际设备或公网，也未验证真实网络质量及账号授权。
