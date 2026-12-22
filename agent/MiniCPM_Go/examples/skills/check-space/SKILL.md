---
name: check-space
description: 对照用户给出的 MiB 阈值，判断板子还能不能存下指定大小的数据。
argument-hint: "[所需 MiB]"
disable-model-invocation: true
---
调用 go_info，取得 disk_free_mib。用户需要的空间为 $0 MiB。若参数不是正整数，请只报告可用空间并询问目标大小。否则用可用空间减去所需空间，报告剩余或短缺多少 MiB。无法读取时说明原因。不要清理文件。
