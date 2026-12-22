# 系统内核

[内核配置](config/linux-4.19.125)保留已审查的 cgroup 片段。[校验器](tools/kernel_audit.py)可从仓库根输出这些片段，也可用 --check-config 校验指定的配置副本。

```sh
python -IB system/kernel/tools/kernel_audit.py --fragment
python -IB system/kernel/tools/kernel_audit.py --fragment --cpu
python -IB -X utf8 -m unittest discover -s system/kernel/tests
```

[配置审计](docs/resource_controllers.md)、[原始内核与驱动核验](docs/driver_compatibility.md)、[离线构建及 ABI 比对](docs/cross_compilation.md)各自标明了设备与工具链条件。文档中的构建命令以本目录为工作目录。原有私有输入沿用 build/kernel27、build/kernel29 和 build/system27 相对布局。公开仓库不提供这些输入，默认测试不下载它们。

工程构建结果仅供检查。驱动和启动镜像匹配后，才可在独立测试介质上验证引导。原始介质的恢复边界见[离线恢复](../recovery/README.md)。
