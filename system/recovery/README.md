# 离线恢复

[恢复工具](tools/restore_kernel.py) 默认只核验本地备份。源码树将私有固件保存在 system/kernel/build/system27/firmware，独立包以自己的 SHA256.json 和 build/system27/firmware 为准。两种布局核验相同的清单、内核和引导文件摘要。公开仓库不包含这些备份。

[打包器](tools/package_recovery.py) 从内核、桌面和恢复模块收集清单内的源码，在私有构建目录生成历史布局的工具包。只有所有原始输入齐全并通过解包后的离线检查才能交付。不要将生成的压缩包推到公共仓库。

从仓库根目录运行以下测试会创建模拟卡目录，所有设备探测都被替代。只有在本地存在私有归档时才额外核验原始文件。

```sh
python -IB -X utf8 -m unittest discover -s system/recovery/tests
```

详见[离线包说明](docs/offline_kit.md)、[原始内核恢复](docs/card_recovery.md)及[兼容性分析](../kernel/docs/driver_compatibility.md)。
