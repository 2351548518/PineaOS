# 松果 CAM Linux 4.19.125 离线交叉编译

**所有产物仅用于验证编译与 ABI，不能写入启动卡。** 本次没有访问物理磁盘设备、挂载主机文件系统到虚拟机、传入开发板凭证、安装系统组件、替换板上内核或调整板端服务。保留 [SYSTEM-27](../../../desktop/PineaDesk/docs/upgrade_and_rollback.md) 的原卡备份和恢复约束。下一次开机验证只能另行准备备用卡。

## 离线环境

Windows 上使用已启用的 WHPX 和[便携 QEMU](https://qemu.weilnetz.de/w64/)，按官网提供的 SHA-512 固定下载文件，并对实际使用的 158 个程序、DLL 和固件文件整体复核。7-Zip 只解包，不运行安装器。一次性虚拟机只暴露串口和一个新建的 128 MiB 结果文件，无网卡、共享目录或主机磁盘直通。正式编译使用 8 个虚拟 CPU、8 GiB 内存和低于普通的进程优先级。临时文件在本项目 build/kernel29 内。

来宾系统使用 [Ubuntu 22.04 发布仓库](https://archive.ubuntu.com/ubuntu/dists/jammy/) 的 x86-64 Linux 5.15、GCC 11.2 和 66 个固定软件包。首次用 Ubuntu 归档公钥 F6ECB3762474EDA9D21B7022871920D1991BC93C 验证 InRelease，后续按该文件的固定 SHA-256 校验索引和所有软件包。来宾系统只承担构建，未在 QEMU 里模拟 AX630C 的 ISP、NPU、显示控制器或验证驱动行为。

本次按 [Sipeed SDK 56359e1](https://github.com/sipeed/maix_ax620e_sdk/tree/56359e1b1c8462b38937dafbf668cb759f9a7f85) 锁定的两个子模块组织源码。保留 [内核 140716b](https://github.com/sipeed/maix_ax620e_sdk_kernel/tree/140716baac208402ec33bc51b1cf6493949d16d5) 根下的 osal 和 osdrv 目录，同时从 [MSP 4ac69f9](https://github.com/sipeed/maix_ax620e_sdk_msp/tree/4ac69f9b79cb26f7f5db03106d8165fadfcd5411/out/arm64_glibc/include) 获取 ax_base_type.h、ax_global_type.h、ax_gzipd_api.h。三份头文件均按 SDK 指定 Git 对象复核，脚本另固定 SHA-256。缺少这一步时官方 gzipd 驱动会编译失败。另从同一 SDK 的 [MaixCAM2 板级目录](https://github.com/sipeed/maix_ax620e_sdk/tree/56359e1b1c8462b38937dafbf668cb759f9a7f85/build/projects/AX630C_emmc_arm64_k419_sipeed_maixcam2/pinmux) 固定 4 个引脚复用头文件。已将 drivers/soc/axera 的编译提前，以便在整机链接之前检查这些依赖。目标内核的私有 initramfs 未取得，故提供只包含结束标记的空归档，用于检验链接。没有替换签名或绕过启动保护。

## 验证结果

**PIDs 档已完成 ARM64 Image 和 modules 的整轮编译、链接及静态核验。** 构建记录（`../build/kernel29/pids.log`） 显示串口报告 K29 linked 和 K29 DONE=0，构建来宾的运行时长约 266 秒。Image 为 12,490,760 字节，SHA-256 为 `6c8d6f8f279efebad7ecdd30d6e3f584ec9d12db6c2a06cf449a456e3bd615eb`。modules.order 有 17 项，与板端已有的 28 个模块是两组不同的核验对象。镜像内的 IKCONFIG 与输出配置逐字节一致，System.map 中存在 pids_cgrp_subsys。共核验 10,117 个内核导出，所有必需符号均可解析，未发现导出冲突。其余三档只执行配置和布局检查，未逐档完整链接。

可读报告（`../build/kernel29/pids.json`）　离线复现包（`../build/kernel29/kernel29-pids-offline-NO-FLASH.zip`）　精简证据包（`../build/kernel29/kernel29-pids-evidence-NO-FLASH.zip`）

编译记录中有 WHPX 寄存器警告、构建工具调用旧版 OpenSSL 接口的弃用警告及部分厂商驱动警告。此次以完成链接和可核验的静态结果为边界，尚未验证这些警告对实际硬件的影响。

每次启动依次运行四档 olddefconfig 和编译期布局探针，同原板 GCC 11.4 留存结果逐一对比。四档共 32 个观测值一致。与板端原始配置相比，基线只变化 GCC_VERSION。所有数值单位均为字节。

| 配置 | 布尔变化数 | task_struct | mm_struct | css_set | cgroup | task_struct.dl 偏移 | task_struct.comm 偏移 |
|---|---:|---:|---:|---:|---:|---:|---:|
| stock | 0 | 3072 | 856 | 240 | 664 | 432 | 1408 |
| pids | 1 | 3072 | 856 | 264 | 688 | 432 | 1408 |
| memory-pids | 4 | 3072 | 864 | 288 | 712 | 432 | 1408 |
| memory-pids-cpu | 7 | 3200 | 864 | 312 | 736 | 504 | 1480 |

第一轮完整链接选择 pids，以最小化配置漂移。它只增加任务数控制能力。启用后仍需要用户态设置上限，单独编译不会降低 CPU 或内存占用。基线保留 PREEMPT、100 Hz 周期时钟、SCHED_HRTICK、SCHED_MC 和 userspace 调频。内存控制会改变 mm_struct，加入 CFS 分组调度和带宽限制还让 task_struct 两处偏移各增加 72 字节。不能用这些默认关闭的选项推断当前固件能直接设置 CPU 分组配额。

28 个板端备份驱动包含 2072 处非弱符号引用，去重后有 565 个来自内核，177 个由同组模块提供。核查逻辑同时要求符号出现在 Module.symvers 的 vmlinux 导出和 System.map 的 __ksymtab_ 条目中，不能用同名未导出函数代替。

**存在一个需保留的人工加载顺序。** ax_mipi_switch 需要 ax_proton 导出的 ax_vin_kernel_ext_handle，前者自身的 .modinfo 未声明依赖。真板只读检查确认原始 /soc/scripts/auto_load_all_drv.sh 第 98、99 行依次加载 ax_proton、ax_mipi_switch，第 114、115 行相反顺序卸载。/proc/modules 也显示前者被后者引用。此项已有原厂脚本保证，不能仅依赖模块内元数据。报告中 resolution_pass 只表示符号解析情况，综合 pass 仍会因上述元数据差异为 false。

## 复现与复核

使用 64 位 Windows、可用的 WHPX、已安装的 7-Zip 和 Python 3.12，Python 需要当前环境内的 zstandard 0.23.0。进入仓库的 system/kernel 目录执行。完整离线包解到新的空目录即可用同样的相对路径。首次在新目录解包 QEMU 时，若 7z.exe 不在 PATH，给第一条命令附加 --sevenzip 和已有 7z.exe 的绝对路径。

~~~powershell
python -IB tools/kernel_inputs.py
python -IB tools/kernel_vm.py test
python -IB tools/kernel_vm.py pids
python -IB tools/kernel_check.py pids
python -IB tests/test_kernel.py -v
python -IB tools/kernel_bundle.py pids --full
~~~

脚本默认禁用下载。仅在明确给 kernel_inputs.py 传入 --fetch 时才请求公开的软件包和 SDK 文件。先前 [KERNEL-27](driver_compatibility.md) 的源码、配置、探针日志、Python wheel 及本机驱动备份仍需保留在原路径。完整包将这些输入一并封装，仅供本地使用。简版不带 --full，保留核查结果、输入摘要和脚本。两种包均在生成后回读并逐文件校验 SHA-256。

结果文件 build/kernel29/pids.raw 的实际格式为带尾部填充的 tar。文件内含编译产物、四档配置、探针、符号表和日志。该文件没有分区表。kernel_check.py 检查白名单、串口确认、数据哈希、ARM64 魔数、内核版本、镜像中嵌入的 IKCONFIG 与控制器符号、ABI 计数和模块依赖。任何额外的元数据差异、导入缺失或导出冲突都会阻止通过复核。生成的 pids.json 始终明确标记 boot_tested 和 flash_approved 为 false。

## 仍缺少的验证

原厂 GCC 9.2.1、实际初始根文件系统、厂商认可的引导打包和备用卡均未投入本次验证。28 个备份模块不含 __versions，符号名和 vermagic 一致也无法证明调用约定、内联代码、结构体访问及外设交互兼容。不可对工作卡执行覆盖测试。必须先在独立备用卡上完成显示、输入、Wi-Fi、摄像头、ISP、NPU、音频、存储的独立启动和负载回归，之后才可讨论替换工作内核。

## 驱动布局的额外实测

用 [kernel_layout.py](../tools/kernel_layout.py) 只读解析备份 .ko 中的 DWARF 类型定义，交叉比较 原始数据（`../build/kernel29/driver-layout.json`）。每种结构选取第一个有完整大小的定义，不把未定义或缺少调试信息当作匹配。共 6 个模块保留了可比信息，余下 22 个 AX 模块没有可比的 .debug_info。无证据证明后者的访问偏移安全。

| 构建配置 | 与原版驱动中已知类型不同的模块数 | 主要差异 |
|---|---:|---|
| stock | 0 / 6 | 可见的 36 个值均匹配 |
| pids | 4 / 6 | 三个 AIC8800 模块和 hynitron_touch 编译时 css_set 为 240，cgroup 为 664，候选变为 264、688 |
| memory-pids | 5 / 6 | 还涉及 rtc-pcf8563，mm_struct 由 856 增至 864 |
| memory-pids-cpu | 6 / 6 | 还涉及 cw2015_battery，task_struct 大小和 dl、comm 偏移均变化 |

这些差异表明编译期布局发生改变。类型被编进调试信息并不说明驱动运行时一定会访问变动字段。无法从现有导出符号和这些类型记录确认安全加载，因此不建议在工作板上加载候选内核。

[内核 Kconfig](https://github.com/sipeed/maix_ax620e_sdk_kernel/blob/140716baac208402ec33bc51b1cf6493949d16d5/linux/linux-4.19.125/init/Kconfig#L711-L833) 将这三项定义为编译期布尔选项。[控制器枚举](https://github.com/sipeed/maix_ax620e_sdk_kernel/blob/140716baac208402ec33bc51b1cf6493949d16d5/linux/linux-4.19.125/include/linux/cgroup_subsys.h#L16-L58) 决定 [css_set 与 cgroup 的数组长度](https://github.com/sipeed/maix_ax620e_sdk_kernel/blob/140716baac208402ec33bc51b1cf6493949d16d5/linux/linux-4.19.125/include/linux/cgroup-defs.h#L182-L411)。每增一个控制器，一个指针加一个双向链表节点分别给这两类结构增加 24 字节。当前内核没有编进三个目标控制器。修改挂载参数、systemd 配置或单独加载模块都无法补齐。

保留现有 ABI 时可继续用应用内并发上限、任务队列、内存水位、进程优先级和按服务分配的普通用户资源限制。进程数限制按真实 UID 聚合，共用 UID 时不能提供独立上限。虚拟地址空间上限也不能代替物理内存分组配额。未改变内核 ABI，未对板端应用上述策略。

附加核验命令使用当前项目目录中的脚本和 27 版备份。

~~~powershell
python -IB tools/kernel_layout.py
~~~

## 从完整离线包独立复现

已在项目下新建空白临时目录，解出完整包、逐个核对清单中的 128 项，独立提取 QEMU、核验软件包并运行 11 项测试，全部通过。另开一次全新的虚拟机构建 PIDs 内核，第二次来宾运行约 286 秒。13 项产物的 SHA-256 与首次完全相同，JSON 验证报告也一致。这里比较的是内核和验证对象，不要求包含时钟信息的串口日志相同。

- 完整复现清单（`../build/kernel29/replay-proof.json`）
- 二次构建串口记录（`../build/kernel29/replay-serial.log`）
- 首轮静态检查（`../build/kernel29/pids.json`）
- 额外 DWARF 核验（`../build/kernel29/driver-layout.json`）

本次独立复现所用完整包的 SHA-256 为 `1bb03d67bb0b2c6b218e7e80015a8922f24351d560dac1ced7ff25587f61acb2`。为保持复现依据不变，发布包以首次构建归档为准，附加的 DWARF 核验和本节记录单独保存在项目目录。完整包包含原板驱动文件，只供本机验证。
