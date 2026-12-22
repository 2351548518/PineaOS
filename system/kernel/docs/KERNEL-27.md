# AX630C 内核控制器与驱动兼容性核验

本报告区分来源核验、Kconfig 展开、目标文件试编译、完整内核构建及板上验证。前三项均不能单独证明已能替换启动卡上的内核。项目内的脚本不连接开发板、不刷写启动介质、不安装系统软件。

## 与实机匹配的公开源码

| 核验项 | 结果 |
| --- | --- |
| SDK | [Sipeed 56359e1](https://github.com/sipeed/maix_ax620e_sdk/commit/56359e1b1c8462b38937dafbf668cb759f9a7f85)，该次提交涉及 SD 启动 |
| kernel | [140716b](https://github.com/sipeed/maix_ax620e_sdk_kernel/tree/140716baac208402ec33bc51b1cf6493949d16d5)，Linux 4.19.125 |
| 原始配置 | 实机备份与 [MaixCAM2 ARM64 defconfig](https://github.com/sipeed/maix_ax620e_sdk_kernel/blob/140716baac208402ec33bc51b1cf6493949d16d5/linux/linux-4.19.125/arch/arm64/configs/axera_AX630C_emmc_arm64_k419_sipeed_maixcam2_defconfig) 逐字节一致，共 3,532 个配置条目 |
| 模块 | 实机 28 个均为 ARM64 小端，版本标记均为 `4.19.125 SMP preempt mod_unload aarch64`。均无 `__versions` |
| AX 预编译驱动 | [厂商 ARM64 目录](https://github.com/sipeed/maix_ax620e_sdk_kernel/tree/140716baac208402ec33bc51b1cf6493949d16d5/osdrv/out/arm64_glibc_linux-4.19.125/ko) 22 个文件与板上同名文件 SHA-256 全部一致。其余 6 个模块不在该目录，包括无线、蓝牙、触摸、电量和时钟 |
| 私有部分 | [private_drv2kernel](https://github.com/sipeed/maix_ax620e_sdk_kernel/tree/140716baac208402ec33bc51b1cf6493949d16d5/osdrv/private_drv2kernel) 内只找到 23 个 Makefile。无法仅凭此目录重编这组闭源驱动 |

另对比了 [f0c18b6](https://github.com/sipeed/maix_ax620e_sdk_kernel/tree/f0c18b62e4c4aca3638ca55bc0f359f9e724254f) 的 defconfig 和上述 22 个文件，结果也一致。因此能确认配置和模块的来源匹配，不能从中唯一确定现有内核的 Git 提交。

## 三档配置

使用固定版本的 [原厂 merge_config.sh](https://github.com/sipeed/maix_ax620e_sdk_kernel/blob/140716baac208402ec33bc51b1cf6493949d16d5/linux/linux-4.19.125/scripts/kconfig/merge_config.sh) 的 `-m` 选项合并，随后用 Kconfiglib 从 [init/Kconfig](https://github.com/sipeed/maix_ax620e_sdk_kernel/blob/140716baac208402ec33bc51b1cf6493949d16d5/linux/linux-4.19.125/init/Kconfig#L692-L833) 展开。Windows 本地没有厂商指定的 Linux 主机交叉工具链。工具对 18 次主机探测回放 GCC 9.2.1 的能力假设，不执行 Kconfig 内的命令。共加载 13,290 个符号，基线 3,456 个布尔和三态值与备份无偏差。使用纯 Python 合并时结果相同。

| 片段 | 生效的变化 | 数量 |
| --- | --- | --- |
| `pids.fragment` | CGROUP_PIDS | 1 |
| `memory-pids.fragment` | 上述选项及 MEMCG、MEMCG_KMEM、PAGE_COUNTER | 4 |
| `memory-pids-cpu.fragment` | 上述选项及 CGROUP_SCHED、FAIR_GROUP_SCHED、CFS_BANDWIDTH | 7 |

原配置已有 CGROUPS、EVENTFD、KERNFS 和 SLUB。MEMCG 会选入 PAGE_COUNTER，SLUB 下还会打开 MEMCG_KMEM。CPU 配额方案保留原来的非实时调度组配置。未启用 SWAP、MEMCG_SWAP、用户命名空间或实时调度组。每个 `.merged` 都只代表合并后的输入，`.flags` 只含审计用标志。两者均不能充当构建完成的配置或启动镜像。

## 离线复核

在仓库的 system/kernel 目录使用 Python 3.11 以上运行。第一次抓取的文件来自固定 GitHub 提交和两个校验过 SHA-256 的 PyPI wheel，均保存在 `build/kernel27`。源码索引脚本只提取指定文本，不解包驱动。核验工具只读取指定的配置备份、ELF 元数据和文件校验值。生成文件以独占模式创建，已存在且内容不符时停止。

```powershell
python -IB tools/kernel27_fetch.py
python -IB tools/kernel27_sources.py
python -IB tools/kernel27_probe.py --bash (Get-Command bash.exe).Source
python -IB tools/kernel27_probe.py
```

运行时需已有 `build/system27/firmware/kernel.config` 及 `build/system27/firmware/soc/ko/`。未传入 `--bash` 时完全使用 Kconfiglib 合并。两种结果分别记录在 `build/kernel27/compatibility.json` 和 `compatibility-pure.json`。其中 `kernel_compiled` 与 `board_abi_confirmed` 描述该 Windows 离线工具的验证范围。

## Ubuntu ARM64 构建依赖

[Ubuntu 归档签名指纹](https://wiki.ubuntu.com/SecurityTeam/FAQ) 与 [Ubuntu Ports](https://ports.ubuntu.com/ubuntu-ports/dists/) 的 jammy 和 jammy-updates 已用 gpgv 校验。脚本先验证 InRelease 的签名及签名者指纹，再从签名内容取索引 SHA-256，根据已验证的索引核对每个 ARM64 deb 的长度和 SHA-256。索引和签名保存在 `build/kernel27/hostdeps-index`，实际使用的 6 个包和校验清单在 `build/kernel27/hostdeps`。重跑使用本次缓存，避免重现时不经意切换到新版包。

```powershell
python -IB tools/kernel27_jammy.py --gpgv (Get-Command gpgv.exe).Source flex m4 libsigsegv2
python -IB tools/kernel27_jammy.py --gpgv (Get-Command gpgv.exe).Source --suite jammy-updates bison libelf-dev libelf1
```

Bison 需要 m4，m4 需要 libsigsegv2。此版本的 libelf-dev 必须与 libelf1 0.186-1ubuntu0.2 配对，板上系统库是 0.186-1ubuntu0.1。因此两者都只解包在独立构建前缀内。解包前在目标机运行 `sha256sum -c SHA256SUMS-*`。通过后使用 `dpkg-deb -x`，不运行安装脚本。给构建子进程单独设置 PATH、BISON_PKGDATADIR、M4、CPATH、LIBRARY_PATH 和 LD_LIBRARY_PATH，避免替换系统库。

## 核验实际的 olddefconfig

用同一编译器的原始配置展开结果作为各候选配置的基线。以下路径指各个 Kbuild 输出目录，检测脚本使用 Python 3.10 及以上，无额外依赖。

```sh
python3 -IB tools/kernel27_effective.py stock kernel.config stock/.config
python3 -IB tools/kernel27_effective.py pids stock/.config pids/.config
python3 -IB tools/kernel27_effective.py memory-pids stock/.config memory-pids/.config
python3 -IB tools/kernel27_effective.py memory-pids-cpu stock/.config memory-pids-cpu/.config
```

返回 0 表示通过，1 表示有额外变化，2 表示文件缺失、损坏或明显不完整。stock 模式单独列出编译器版本等非布尔变化。候选与同期基线之间不允许任何非布尔变化。对照测试中，直接传入尚未展开的 CPU 合并输入会因缺少 MEMCG_KMEM 与 PAGE_COUNTER 被拒绝。工具无法单凭文件证明它已运行过 olddefconfig，需保留构建日志。

[厂商说明](https://github.com/sipeed/maix_ax620e_sdk/blob/56359e1b1c8462b38937dafbf668cb759f9a7f85/README_ZH.md) 推荐 Ubuntu 22.04 和 Arm GNU 9.2-2019.12 x86_64 至 AArch64 交叉工具链。板端 GCC 11 适合编译对照，不足以复现原始二进制。[Makefile.kernel](https://github.com/sipeed/maix_ax620e_sdk_kernel/blob/140716baac208402ec33bc51b1cf6493949d16d5/linux/Makefile.kernel#L132-L167) 在 prepare 中会应用配置补丁并恢复源 defconfig。完整构建后仍需用上述工具核对最终输出目录的 .config。

## 哪些变化需要真实驱动验收

- [cgroup_subsys.h](https://github.com/sipeed/maix_ax620e_sdk_kernel/blob/140716baac208402ec33bc51b1cf6493949d16d5/linux/linux-4.19.125/include/linux/cgroup_subsys.h) 和 [cgroup-defs.h](https://github.com/sipeed/maix_ax620e_sdk_kernel/blob/140716baac208402ec33bc51b1cf6493949d16d5/linux/linux-4.19.125/include/linux/cgroup-defs.h#L177-L224) 表明，即使只启用 pids，也会改变子系统数量及若干结构体内嵌数组的大小。
- [mm_types.h](https://github.com/sipeed/maix_ax620e_sdk_kernel/blob/140716baac208402ec33bc51b1cf6493949d16d5/linux/linux-4.19.125/include/linux/mm_types.h#L182-L187) 在 MEMCG 下添加页面归属指针。[ARM64 启动代码](https://github.com/sipeed/maix_ax620e_sdk_kernel/blob/140716baac208402ec33bc51b1cf6493949d16d5/linux/linux-4.19.125/arch/arm64/mm/init.c#L620-L625) 在编译时检查页面描述符大小。
- [sched.h](https://github.com/sipeed/maix_ax620e_sdk_kernel/blob/140716baac208402ec33bc51b1cf6493949d16d5/linux/linux-4.19.125/include/linux/sched.h#L642-L651) 在 CGROUP_SCHED 下添加调度组指针。内存控制器还会改变任务和内存管理结构体的字段。
- [Linux 内核驱动接口说明](https://www.kernel.org/doc/html/latest/process/stable-api-nonsense.html) 解释了内部 ABI 随配置和编译器改变的原因。相同的版本标记不能证明驱动与新内核兼容，关闭符号版本校验时尤其要避免作此推断。字段变化本身也不能证明每一个驱动必然故障。

完整候选需要按厂商流程生成内核、匹配驱动和启动包。应先在可离线复原的备用介质验证原始系统可启动，再逐档检查已加载模块、内核日志、内存与 PIDs 限制、CPU 配额、USB SSH、无线、触摸、显示、相机和 NPU。任何一档出现故障，都应恢复此前验证过的整套内核与模块。
