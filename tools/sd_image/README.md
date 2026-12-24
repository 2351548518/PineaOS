# PineaOS 松果 CAM 离线 SD 镜像工具

用一份你有权使用的松果 CAM 系统备份，在本机生成能写入空白卡的 `.img`。首次开机由板子离线安装 PineaOS 0.3.0。**工具包不含原厂镜像、模型、账号或密钥。没有匹配的系统备份时，请先向设备提供方索取。**

## 适用范围

- 仅适配松果 CAM 的 **SD 启动版 1.1.12**，MBR、FAT32 启动分区和 ext4 根分区。未适配 eMMC，也不能使用通用 MaixCAM2 镜像替代。
- 工具核对启动代码、分区边界、原厂应用、库、模型和系统配置。即使版本号相同，内容有差异也可能被拒绝。当前清单来自一块保留原厂组件的备用卡，尚未覆盖所有出厂批次。请保留校验，不要自行把报错的分组改成通过。
- 如果只想给正在使用的原厂系统装桌面，或希望保留设备绑定、网络与历史数据，请使用[原厂系统安装方法](https://github.com/2351548518/PineaOS#安装-pineaos)。新卡不会继承这些信息。
- 准备一张可清空的 16 GB 或更大 SD 卡。工具只接受 512 字节逻辑扇区，容量上限为 2 TiB。镜像固定为 **11,142,168,576 字节**。SD Kit 0.3.0-2 生成的镜像会在首次开机时自动扩容，无需在电脑上修改分区。
- 如果你已经在用旧镜像，升级 `.pyz` 不会改变现有分区。新版工具用于合成新卡，请勿为了扩容直接覆盖正在使用的卡。
- 电脑建议用 64 位 Windows、本地 NTFS 目录、Python 3.13、7-Zip 和至少 4 GiB 可用内存。源文件以外请再留出「源文件大小 + 约 14 GB」的空闲空间。首次准备依赖需要联网。

## 1. 先保留可恢复的原卡

正常关机、断开供电后取卡。用读卡器把原卡读成完整的原始磁盘文件。Windows 若提示修复或格式化，请取消。使用 Win32 Disk Imager 时，核对读卡器盘符和容量，指定**新的**文件名如 `D:\PineaSD\factory.img`，选择 **Read**，完成后用 **Verify Only** 核对。请勿误点 **Write**。安全弹出并妥善收好原卡。建议把另一份校验过的备份放在不同存储设备上。

备份包含私人内容。请在只有自己能访问的本地目录操作，不要放进网盘、Git 或共享目录。请使用来自可信设备且已正常关机的镜像。`--replay-copy` 只在临时副本中回放文件系统日志，无法修复损坏的源卡。

## 2. 下载并自检

下载[合成工具 ZIP 及校验文件](https://github.com/2351548518/PineaOS/releases/tag/sd-kit-0.3.0-2)，以及 [PineaOS 0.3.0 安装包](https://github.com/2351548518/PineaOS/releases/download/v0.3.0/PineaOS-0.3.0-pineacam-arm64.pyz)。放在 `D:\PineaSD` 下。以下为 Windows PowerShell 示例，按你的实际路径调整。普通用户权限即可。

~~~powershell
Set-Location D:\PineaSD
$zip = 'PineaOS-SD-Kit-0.3.0-2.zip'
if ((Get-FileHash $zip).Hash -ne ((Get-Content "$zip.sha256" -Raw) -split '\s+')[0]) { throw 'ZIP 校验失败' }
Expand-Archive -LiteralPath $zip -DestinationPath .
Set-Location .\PineaOS-SD-Kit-0.3.0-2
py -3.13 -m pip install zstandard
py -3.13 -IBu make_image.py --fetch --sevenzip "C:\Program Files\7-Zip\7z.exe" --self-test
~~~

看到 `PINEA policy self-test passed` 和 `PINEA FINISH=0` 再继续。依赖保存在工具的 `build/cache` 下。`--fetch` 用来获取并核对固定版本的 Ubuntu 构建组件及 Windows QEMU。自检不读取系统镜像。若已启用 Windows Hypervisor Platform，可在自检和合成命令后添加 `--accel "whpx,kernel-irqchip=off"`。默认使用较慢的软件模拟。

## 3. 在本地合成

~~~powershell
py -3.13 -IBu make_image.py --source D:\PineaSD\factory.img --replay-copy --package D:\PineaSD\PineaOS-0.3.0-pineacam-arm64.pyz --out D:\PineaSD\PineaOS.img
if ($LASTEXITCODE -ne 0) { throw '合成失败，请勿烧录' }
$img = 'D:\PineaSD\PineaOS.img'
if ((Get-Item $img).Length -ne 11142168576 -or (Get-FileHash $img).Hash -ne ((Get-Content "$img.sha256" -Raw) -split '\s+')[0]) { throw '镜像校验失败' }
~~~

请使用新的输出名，工具拒绝覆盖现有文件。程序只处理本地普通文件，合成虚拟机关闭网络。它在新文件中创建两个文件系统，按清单提取并校验原厂组件，放入已核对长度和 SHA-256 的安装包。源卡空闲区、照片、语音、聊天、网络配置、登录密码、设备身份、个人模型密钥和 SSH 主机密钥不随卡复制。每次生成的磁盘标识及文件系统元数据不同，请使用本次输出对应的校验文件。合成失败不会产出可用镜像。若电脑意外关机，工作目录中可能残留含个人数据的 `pinea-sd-*` 临时目录，确认程序退出后请核实路径再清理。

默认没有 SSH 登录入口。若需要以后通过 SSH 管理自己的新卡，请在合成时追加 `--ssh-public-key "C:\你的目录\id_ed25519.pub"`，传入自己的 Ed25519 **公钥**。此选项会为 root 添加对应密钥登录权限，首次启动在板上生成主机密钥。不要提供私钥，也不要分享定制后的镜像。

## 4. 烧录和首次开机

1. 拔下原卡和其他移动硬盘，只插入可清空的目标卡。再次核对读卡器型号、容量和盘符。**烧录会覆盖目标卡上的分区与数据**。写短镜像不会擦净卡尾，交付他人应使用空白卡。
2. 在 [balenaEtcher](https://etcher.balena.io/) 用 `Flash from file` 选生成的 `PineaOS.img`，用 `Select target` 选整张目标卡，再点 `Flash`。等待写入和验证全部通过，安全弹出。请勿把 ZIP、安装包或镜像当普通文件拷到卡里。
3. 板子断电时插好目标卡，正常上电，无需按 BOOT。**首次启动先扩展第二分区和 ext4 文件系统，校验通过后再安装桌面。** 期间可能先出现原厂桌面或短暂黑屏，请保持供电，等待 PineaDesk 就绪。不要拔卡或手动运行分区命令。
4. 打开「设置」，向左翻到第二页，在「设备信息 → 剩余存储」查看容量。打开 MiniCPM Go 并退出，再用「设置 → 电源」正常重启。第二次开机会跳过已完成的扩容。联网、官方服务激活和个人 MAP Key 需分别配置，离线安装无需密钥。

### 怎样确认扩容成功

启动分区和根分区起点保持不变。根分区从约 10.25 GiB 扩展到卡尾，按 4 KiB 向下对齐。设置里的总容量扣除了文件系统开销，剩余存储还会扣除已用和预留空间。扩容不会擦除卡尾的旧数据。

在 61,848,158,208 字节的备用卡上，我们用同一服务扩容已有系统并正常重启两次。根分区达到 57.47 GiB，设置显示总容量 56.4 GiB、剩余存储 46.7 GiB。实际可用空间随卡和数据变化。新版完整镜像另在虚拟磁盘副本上验证了分区、文件系统和重复执行。

如果启用了 SSH，可在板上运行以下只读检查。`lsblk` 显示分区大小，`df` 显示文件系统容量，最后一项检查当前大小与目标大小是否相同。

~~~sh
lsblk -o NAME,SIZE,FSTYPE,MOUNTPOINT /dev/mmcblk1
df -h /
/usr/local/bin/python3 -IB /opt/pinea-sd/grow_root.py --check
~~~

## 5. 故障和恢复

- `incompatible firmware groups` 表示指定分组与已核对的清单不一致。确认使用了适配的原厂组件。无法匹配时保留原卡，改用原厂系统上的安装包。反馈时只需提供版本、分组名和错误步骤，不要上传备份或密钥。
- 正常关机并断电后，才能把卡接入读卡器检查启动分区。`GROW.OK` 表示根分区与 ext4 容量均已核验，`PINEA.OK` 表示桌面安装成功。两个标记分别记录各自的结果。Windows 提示格式化时取消。
- **扩容未完成**时，检查 `GROW.ERR`。如果内核还没识别新分区大小，可正常重启一次，服务将核对原来的扩容计划并继续。若仍失败，停用这张卡，检查卡容量、分区布局和文件系统。配置了 SSH 时可看 `journalctl -u pinea-grow-root`。不要手动删除标记、单独还原旧分区表或缩短已扩容的分区，避免截断文件系统。
- **桌面安装失败**时，查看 `PINEA.ERR` 和只记录阶段名的 `PINEA.LOG`。配置了 SSH 时也可在板上检查 `journalctl -u pinea-first-boot`。不要公开原始日志。恢复原厂桌面不会缩小根分区。
- 首次安装尝试只执行一次。临时启动、启用或状态检查失败时会尝试回退。修复源文件后应重新合成、重写空白卡。若已允许公钥登录，可在板上运行 `/usr/local/bin/python3 -IB /opt/pinea-sd/PineaOS-0.3.0-pineacam-arm64.pyz restore` 恢复这张卡的原厂桌面。此操作无法找回原卡的绑定和数据。
- **恢复个人原状**时，先正常关机断电，换回保留的原卡。若测试时复用了备用卡，用经核对的完整原始备份写回原来的卡并读回验证。确认能重新启动且设置、会话均正常后，再清理临时备份。

## 从源码构建工具包

仓库根目录运行 `python -IB tools/sd_image/package.py --dest output/sd-kit`。打包程序只读取列出的源文件、说明和清单。原厂镜像、模型、个人配置、构建缓存及写卡工具均不进入 ZIP。
