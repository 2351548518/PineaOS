# 用 Windows 读卡器恢复松果 CAM 的内核

本工具只把已备份的原内核恢复到 SD 卡引导分区根目录的 kernel.img。适用于该板测试新内核后无法启动、原引导文件仍然完整的情况。不会刷整盘、格式化、修改分区表、恢复根文件系统或覆盖设备配置。工具不支持选择任意镜像。

## 先检查电脑备份

使用 Windows 自带的 Windows PowerShell 和 Python 3.11 或更新版本。在仓库的 system/recovery 目录或独立恢复包根目录执行以下命令即可校验电脑上的备份，不需要插卡。第二条命令使用临时目录模拟恢复。

    python -IB tools/restore_kernel27.py
    python -IB tests/test_restore_kernel27.py

源码树从 system/kernel 读取私有构建数据，独立包从解压根目录读取。脚本先核对 build/system27/firmware/SHA256SUMS 本身的固定摘要，再核对清单中的 38 个文件。原 kernel.img 的 SHA-256 为 18125ec4f7a71df52920fe7373dd8d9779b6a9899b20465aa703a70877df6b20。保管好整个私有备份，避免将配置、备份目录或完整清单发到公开渠道。

## 识别引导分区

1. 关闭板子并断电，再拔出 SD 卡。用读卡器连接电脑，确认卡上的第 1 个 FAT 分区盘符。Windows 如果提示格式化其他分区，选择取消。
2. 下文 E: 只是示例，请按读卡器实际盘符填写。不要传入目录、网络路径或物理磁盘编号。
3. 先只读比对卡上的 boot.bin、uboot.bin、atf.img、dtb.img 四个固定指纹和现有 kernel.img。

    python -IB tools/restore_kernel27.py --drive E:

如果显示 Kernel already matches，卡上的内核已与备份相同，无需写入。若显示 Card verified. Kernel differs. Read-only mode.，文件内容存在差异，差异本身不能证明内核损坏。

脚本要求该盘为 Windows 识别的可移动 USB、SD 或 MMC 介质，第 1 分区使用 FAT 或 FAT32，同盘存在第 2 分区。系统盘、固定盘、映射盘、符号链接、重解析点和多链接文件均会被拒绝。硬件若被报告为固定盘，请更换可识别的读卡器。工具不支持缺失 kernel.img、引导标记已损坏或分区布局变化的卡。相同固件的克隆卡可能通过指纹校验，写入前仍需核对实物和盘符。

## 需要回退时再写入

确认目标卡无误且确实需要退回本次备份后，才运行以下命令。全程保持供电和读卡器连接。

    python -IB tools/restore_kernel27.py --drive E: --restore-kernel

工具会在卡根目录以独占创建方式保存原文件 kernel-随机编号.bak 和待恢复的临时副本。刷写前校验两份副本、再次核对卷身份与原内核内容，然后通过同目录 os.replace 替换，重新打开目标文件并核对 SHA-256。显示 Restored kernel verified 后保留备份，安全弹出读卡器，再把卡插回断电的板子。

FAT 上的同目录替换不能保证意外断电后数据完好。发生错误时脚本停止，不自动删除备份或残留的 .tmp 文件。保留现场，重新运行只读比对。若读回失败或校验不符，不要直接开机或反复写入。工具不恢复与其他内核搭配的外部模块。

## 验证范围

已离线校验实际电脑备份，并以临时目录模拟卡上已有不同内核、重复运行、指纹错误、硬链接、换卡和写入故障等情况。未接触真实 SD 卡，尚未验证具体读卡器的设备识别、真实卡写入和恢复后启动。
