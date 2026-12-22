# Linux 资源控制与可恢复启动核查

## 当前结论

这块松果 CAM 可以在现有内核上继续做低权限运行、系统调用过滤和挂载隔离。要把服务级内存和任务数上限交给内核强制执行，需要增加两个内核控制器。可先独立验证内存和任务数，再决定是否启用 CPU 带宽调度。

本轮未修改启动分区、内核、设备树、模块或系统时钟。已找到可供差异分析的公开 BSP，尚未确认它与松果 CAM 1.1.12 的完整出厂构建一致。本地项目树没有配套完整源码、确认为本板定制的救援系统镜像或可直接使用的同版模块构建树。

### 真板基线

| 证据 | 结果与含义 |
|---|---|
| 主机 | AX630C，AArch64，Linux 4.19.125，systemd 249.11 |
| 系统分区 | /boot 在 SD 卡第 1 分区，vfat。根目录在同一张卡第 2 分区，ext4。两个分区共用同一介质 |
| 启动文件 | 只核对已知文件的字节数。boot.bin 262144，atf.img 19864，uboot.bin 576584，dtb.img 24968，kernel.img 8556368。文件存在不能证明其启动顺序、可恢复性或所属槽位 |
| 模块 | 已加载 26 个模块，其中 21 个属于 AX 系列。在已查目录找到 22 个 AX 模块名。缺少对应版本的 /lib/modules 构建树和 Module.symvers。数量相近无法证明 ABI 匹配 |
| cgroup | CONFIG_CGROUPS=y。CONFIG_MEMCG、CONFIG_CGROUP_PIDS、CONFIG_CGROUP_SCHED 未设置。根控制器列表为空，服务目录缺少 memory.max 和 pids.max。配置的 80 MiB 和 10 个任务当前无内核保证 |
| 进程隔离 | 升级前 MiniCPM Go 的一个进程已观察到 NoNewPrivs、Seccomp 过滤模式和不同于 PID 1 的挂载命名空间。状态服务仅观察到 NoNewPrivs。桌面组四个进程在该次快照中上述计数均为 0。升级后请使用本轮新采样数据 |

[板端只读检查](../tools/kernel_audit26.py)只依赖 Python 标准库。在本板执行时不带参数，使用以下命令。

```sh
python3 -IB tools/kernel_audit26.py
```

输出不含文件内容、命令行、内核地址、磁盘序列号或进程名。对 /boot 仅检查表中五个已知路径的文件属性。空数组表示可读取且没有已知控制器，null 表示节点、值或权限不足以判断。模块计数来自 sysfs 的 initstate 文件，磁盘检查限定在 /soc/ko、/opt/ko、/opt/lib/modules、/usr/local/ko 和对应版本的 /lib/modules。服务统计取自服务组直接成员的进程主线程，无法证明每个线程、后代进程或每条过滤规则都符合预期。

[Linux cgroup v2 文档](https://docs.kernel.org/admin-guide/cgroup-v2.html)说明控制器的提供与启用分属于不同层级。核对服务配额时需要同时检查根组、system.slice、服务组的控制文件以及实际值。配置文件中的请求值仅作对照。

挂载隔离需要单独核对。本分支 [fs/namespace.c](https://github.com/sipeed/maix_ax620e_sdk_kernel/blob/f0c18b62e4c4aca3638ca55bc0f359f9e724254f/linux/linux-4.19.125/fs/namespace.c#L2873-L2907) 处理 CLONE_NEWNS。[CONFIG_NAMESPACES](https://github.com/sipeed/maix_ax620e_sdk_kernel/blob/f0c18b62e4c4aca3638ca55bc0f359f9e724254f/linux/linux-4.19.125/init/Kconfig#L938-L991) 还控制其他命名空间。即便本板没有打开这个总选项，仍可观察到服务的挂载命名空间不同于 PID 1。独立挂载只证明视图不同，不能代替对每个可写目录的实际验证。参见 [systemd 249 进程执行环境](https://www.freedesktop.org/software/systemd/man/249/systemd.exec.html) 和 [proc 状态字段说明](https://man7.org/linux/man-pages/man5/proc_pid_status.5.html)。

## 已核对的公开源码

| 组件 | 参考版本 |
|---|---|
| [Sipeed AX620E BSP](https://github.com/sipeed/maix_ax620e_sdk/blob/d781b0bc65f268080a18cdb957aa8df8ca5ae86d/README_ZH.md#L8-L108) | `d781b0bc65f268080a18cdb957aa8df8ca5ae86d` |
| [Linux 与驱动子模块](https://github.com/sipeed/maix_ax620e_sdk_kernel/blob/f0c18b62e4c4aca3638ca55bc0f359f9e724254f/linux/linux-4.19.125/Makefile#L1-L6) | `f0c18b62e4c4aca3638ca55bc0f359f9e724254f` |
| [MSP 子模块](https://github.com/sipeed/maix_ax620e_sdk_msp/tree/71ca5afe0b7db721c1c95a7488db6d9223060365) | `71ca5afe0b7db721c1c95a7488db6d9223060365` |
| [目标工程](https://github.com/sipeed/maix_ax620e_sdk/blob/d781b0bc65f268080a18cdb957aa8df8ca5ae86d/build/projects/AX630C_emmc_arm64_k419_sipeed_maixcam2/project.mak#L4-L60) | `AX630C_emmc_arm64_k419_sipeed_maixcam2` |
| [内核配置](https://github.com/sipeed/maix_ax620e_sdk_kernel/blob/f0c18b62e4c4aca3638ca55bc0f359f9e724254f/linux/linux-4.19.125/arch/arm64/configs/axera_AX630C_emmc_arm64_k419_sipeed_maixcam2_defconfig#L100-L126) | 公开默认值与本机缺失的三个控制器一致 |
| [工具链](https://github.com/sipeed/maix_ax620e_sdk/blob/d781b0bc65f268080a18cdb957aa8df8ca5ae86d/README_ZH.md#L21-L39) | 厂商测试过 Ubuntu 22.04。AX630C 使用 Arm GNU 9.2-2019.12，前缀 aarch64-none-linux-gnu- |

[厂商构建规则](https://github.com/sipeed/maix_ax620e_sdk_kernel/blob/f0c18b62e4c4aca3638ca55bc0f359f9e724254f/linux/Makefile.kernel#L107-L165) 会对项目配置打补丁和重新生成有效 .config。验证时应以匹配 BSP 的产物为基线。相同内核版本号不足以确认模块兼容。重建要核对 AX 显示、媒体池、ISP、NPU、触摸等模块的来源与编译选项。参考 [Linux 外部模块构建说明](https://docs.kernel.org/kbuild/modules.html)。

## 资源控制的离线配置

[本分支 init/Kconfig](https://github.com/sipeed/maix_ax620e_sdk_kernel/blob/f0c18b62e4c4aca3638ca55bc0f359f9e724254f/linux/linux-4.19.125/init/Kconfig#L692-L821) 的依赖如下。

| 档位 | 显式开启 | 必须检查的派生值和原因 |
|---|---|---|
| 基线 | CGROUPS、MEMCG、CGROUP_PIDS | CGROUPS 选择 KERNFS。MEMCG 选择 PAGE_COUNTER 和 EVENTFD。当前 SLUB 配置下 SLOB 关闭，MEMCG_KMEM 应自动启用。验证 [memory.max](https://github.com/sipeed/maix_ax620e_sdk_kernel/blob/f0c18b62e4c4aca3638ca55bc0f359f9e724254f/linux/linux-4.19.125/mm/memcontrol.c#L5756-L5798) 和 [pids.max](https://github.com/sipeed/maix_ax620e_sdk_kernel/blob/f0c18b62e4c4aca3638ca55bc0f359f9e724254f/linux/linux-4.19.125/kernel/cgroup/pids.c#L317-L349) |
| 可选 CPU | 基线上增加 CGROUP_SCHED、FAIR_GROUP_SCHED、CFS_BANDWIDTH | FAIR_GROUP_SCHED 依赖 CGROUP_SCHED，CPU 带宽限制依赖 FAIR_GROUP_SCHED。[cpu.max](https://github.com/sipeed/maix_ax620e_sdk_kernel/blob/f0c18b62e4c4aca3638ca55bc0f359f9e724254f/linux/linux-4.19.125/kernel/sched/core.c#L7032-L7054) 受 CFS_BANDWIDTH 控制。保留 RT_GROUP_SCHED 关闭，避免引入额外实时调度分组 |

两个配置档均保留现有交换空间、命名空间和安全功能的基线。校验器仅适用于这块板和此参考系列。匹配 BSP 与固件后，在隔离的 Linux 构建机上设置三个绝对路径变量。SDK 指向含内核、MSP 和已准备好原始构建结果的厂商源码树。KERNEL_ROOT 指向仓库的 system/kernel 目录。BASE_CONFIG 指向该板项目经厂商补丁处理后的完整有效 .config 的副本。工具链须已在 PATH 中。使用无空格路径，按以下方式在新临时目录内生成和检查候选配置。

```bash
set -euo pipefail
: "${SDK:?}" "${KERNEL_ROOT:?}" "${BASE_CONFIG:?}"
K="$SDK/kernel/linux/linux-4.19.125"
AUDIT="$KERNEL_ROOT/tools/kernel_audit26.py"
test -r "$BASE_CONFIG" && test -r "$K/init/Kconfig" && test -r "$AUDIT" || exit 2
command -v aarch64-none-linux-gnu-gcc >/dev/null
umask 077
WORK=$(mktemp -d)
cd "$WORK"
unset KCONFIG_CONFIG KBUILD_OUTPUT KCONFIG_ALLCONFIG
for profile in base cpu; do
  flags=()
  if [ "$profile" = cpu ]; then flags=(--cpu); fi
  out="$WORK/$profile"
  mkdir "$out"
  python3 -IB "$AUDIT" --fragment "${flags[@]}" >"$out/profile.config"
  bash "$K/scripts/kconfig/merge_config.sh" -m -O "$out" \
      "$BASE_CONFIG" "$out/profile.config" >"$out/merge.log" 2>&1
  make -C "$K" O="$out" ARCH=arm64 CROSS_COMPILE=aarch64-none-linux-gnu- \
      HOME_PATH="$SDK" PROJECT=AX630C_emmc_arm64_k419_sipeed_maixcam2 \
      LIBC=glibc olddefconfig >"$out/kconfig.log" 2>&1
  python3 -IB "$AUDIT" --check-config "$out/.config" "${flags[@]}"
done
printf '%s\n' "$WORK"
```

上述步骤为后续离线操作说明，未在本机执行。厂商 [merge_config.sh](https://github.com/sipeed/maix_ax620e_sdk_kernel/blob/f0c18b62e4c4aca3638ca55bc0f359f9e724254f/linux/linux-4.19.125/scripts/kconfig/merge_config.sh#L85-L145) 的 -m 只执行文本合并，olddefconfig 负责展开依赖，可能生成 Kconfig 主机工具。脚本未包含镜像编译、安装或写盘命令。需要逐项核对最终 SDK 再生成的 .config，检查原始配置与候选配置的其他差异。校验状态 0 仅说明核对过的配置通过，1 表示缺失或偏移，2 表示配置不可读或重复。配置、合并日志及完整差异保留在构建机私有目录。

已在本机验证配置输出、10 组模拟有效配置以及空目录、缺失节点、内核功能未启用、控制器可用和输出脱敏情形。尚未完成正式 BSP 的 Kconfig 展开、成套模块编译及新内核真板验证。

## 内核更换和恢复条件

1. 松果 CAM 本地指南（`docs/pineacam-docs/docs/01-上手.md`）提示专用镜像需向主办方获取。应先核实匹配本板的松果 CAM 恢复介质和唯一设备配置的私有备份。Sipeed 通用系统不能单独承担松果应用恢复。
2. [厂商 SD 启动说明](https://github.com/sipeed/maix_ax620e_sdk/blob/d781b0bc65f268080a18cdb957aa8df8ca5ae86d/README_ZH.md#L204-L213)列出的引导文件与本机文件名吻合。现有工作介质应保持可用，在另一张匹配的卡上验证候选。先证明未修改的副本能独立引导和回到原卡。确认本板实际启动介质、引导链和外部恢复路径，不能凭 [eMMC 项目的 A/B 定义](https://github.com/sipeed/maix_ax620e_sdk/blob/d781b0bc65f268080a18cdb957aa8df8ca5ae86d/build/projects/AX630C_emmc_arm64_k419_sipeed_maixcam2/partition_ab.mak#L80-L95)推断 SD 有可用双槽回退。厂商 [MaixCAM2 烧录文档](https://wiki.sipeed.com/hardware/zh/maixcam/maixcam2_os.html)区分最小引导镜像和完整系统。
3. 原基线通过后，在独立介质上先验证仅 MEMCG 与 PIDS 的版本。保留 [320 MiB 媒体池划分](../../../desktop/PineaDesk/docs/MEMORY-320.md)、设备树和厂商启动设置。复测 USB、SSH、存储、相机、触摸、NPU、语音、模型与手势延迟。记录可用内存、温度、桌面帧间隔和整个服务进程树峰值。内存控制器会带来额外计账开销。
4. 启用控制器后，现有服务单元的 80 MiB 和 10 项限制可能立即生效。先在测试系统为建模负载保留足够空间，检查 memory.current、memory.events、pids.current、pids.events，再按真实峰值确定配额。使用无用户数据的临时服务验证限制与退出状态。最后独立对照 CPU 档的帧延迟和音频连续性，不要直接限制厂商显示与 ISP 线程。
