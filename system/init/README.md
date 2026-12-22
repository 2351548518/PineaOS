# 启动修复

[boot_checks.py](boot_checks.py) 校验特定版本 USB gadget 脚本的摘要、所有权和权限，保留配对系统的备份及回退流程。[boot_repairs.py](boot_repairs.py) 检查 USB DHCP、网络管理服务和 TEE 的实际条件，并按需调整专用启动项。撤回时先核对全部目标文件，有一份已被修改就停止。

这两份脚本供配对环境使用。桌面构建和离线测试不执行真实系统修改。仓库布局下安装助手来自[桌面工具](../../desktop/PineaDesk/tools/install.py)，历史板端安装包仍可在 tools 内并列提供助手。原有恢复命令分别见[启动项说明](../../desktop/PineaDesk/docs/architecture_review.md)与[服务修复记录](../../desktop/PineaDesk/docs/desktop_repairs.md)。

在仓库根目录使用临时文件和模拟服务验证防护。

```sh
python -IB -X utf8 -m unittest discover -s system/init/tests
```
