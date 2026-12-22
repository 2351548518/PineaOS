# 松果 CAM 内核离线测试与恢复包

这是配对开发板的私有测试包，包含原内核、引导文件、设备配置、28 个模块、厂商源码归档、离线依赖和本次真板编译证据。请留在本地。本包没有新的可启动 kernel.img，不能作为整卡镜像写入。唯一的 kernel.img 是原厂恢复文件。原卡与备用卡均不需要参与下面的验证。

## 无卡验证

将压缩包完整解压到普通目录，例如 D 盘下的短路径。使用 Python 3.11 或更新版本，在解压目录执行下列命令。第一项检查全部打包文件的 SHA-256、38 份恢复文件、驱动来源、实际配置、结构布局、5 个 ARM64 目标文件，并用临时目录模拟恢复。第二项可选，会在解压目录下展开部分源码并重新计算三档内核配置，无需联网。

```powershell
python -IB tools/check_recovery.py
python -IB tools/check_recovery.py --kconfig
```

## 板端编译证据

原始配置与厂商提交 140716b 中 MaixCAM2 的配置逐字节相同。28 个真机驱动中 22 个 AX 驱动与源码包中对应文件哈希相同，另有 6 个外围驱动。Windows 离线核验回放 GCC 9.2 的配置条件。真板在独立工作目录用 GCC 11.4 原生执行 Kbuild，基线仅编译器版本号改变，布尔开关没有漂移。下表数值为字节，以本包 build/system27/kbuild 下的配置和汇编日志为准。

| 配置 | 开关变化 | task_struct | mm_struct | cgroup | task_struct.comm 偏移 |
|---|---:|---:|---:|---:|---:|
| stock | 0 | 3072 | 856 | 664 | 1408 |
| pids | 1 | 3072 | 856 | 688 | 1408 |
| memory-pids | 4 | 3072 | 864 | 712 | 1408 |
| memory-pids-cpu | 7 | 3200 | 864 | 736 | 1480 |

四档 struct page 都是 64 字节。全部控制器的配置已编译 cgroup.o、pids.o、memcontrol.o、调度器 core.o 和 ARM64 内存初始化 init.o。它们用于核验，不是可加载模块。未链接整套内核、生成厂商签名启动包或在新内核加载闭源驱动。桌面与服务的已安装优化不依赖新内核。

## 可选的 ARM64 原生复编

如需复现编译，在 ARM64 Ubuntu 22.04 对应环境中用普通用户运行以下命令。使用 GCC 11、GNU Make、binutils、libssl-dev、zlib1g-dev、bc、dpkg-deb、Python 3.11 及以上版本，另带经 Ubuntu 仓库摘要核验的 6 个本地构建依赖。选择有 2 GiB 以上余量、允许执行且不含空格的工作目录。脚本在新建的 experiment 目录工作，不安装系统软件，不操作引导分区。

```sh
bash tools/offline_recovery.sh
```

## 上卡前的边界

先在另一张卡上验证原系统能独立引导，保持原卡可随时换回。优先试验仅 pids 的配置，它改变的结构最少。内存与 CPU 档分别验证。替换启动文件前，必须先有匹配的成套内核及驱动，并走[厂商启动包构建流程](https://github.com/sipeed/maix_ax620e_sdk_kernel/blob/140716baac208402ec33bc51b1cf6493949d16d5/linux/Makefile.kernel)。不要把裸 Image 或目标文件改名写成 kernel.img。

包内的兼容性分析（docs/driver_compatibility.md）列出了厂商版本、配置和驱动核验方法。离线恢复说明（docs/card_recovery.md）只恢复匹配卡的原内核。Windows 未识别真实读卡器时不会写入。整卡、根文件系统、个人文件和设备凭证不在本恢复工具的恢复范围内。
