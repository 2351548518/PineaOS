# 外部组件与资源

[manifest.toml](manifest.toml) 记录公开源码直接使用的 Python 包、编译工具、板端库和服务。每项附有来源地址、用途以及对应的代码位置和关键字。第三方软件、模型、字体和素材的授权范围需分别确认。这里不分发厂商工具链、系统库或第三方安装包。

## 如何核对

从仓库根执行以下命令。需要 Python 3.11 或更新版本的标准库，无需联网、设备、个人凭据或本地模型。

~~~sh
python -IB -X utf8 third_party/check.py
python -IB -X utf8 third_party/test_manifest.py
~~~

- [校验脚本](check.py) 核对组件引用、[CI 依赖的精确版本](../tools/requirements-ci.txt)、已提交的三份生成数据和[仅本机输入](../assets/local.txt)的路径清单。它不读取本机私有资源，也不检查设备上的动态库版本。
- 三份 Cargo 锁文件分别覆盖[共享框架及应用](../Cargo.lock)、[Agent](../agent/MiniCPM_Go/Cargo.lock) 和[设备服务](../services/Cargo.lock)。引入带来源的第三方 crate 会使检查失败，需要一起更新清单和校验策略。
- 新增外部依赖时在清单里写明来源、使用场景和直接消费它的公开源码。CI 固定版本只适用于主机验证，设备端按对应固件准备。检查范围限于本项目直接引用的组件，系统包的传递依赖和实际固件版本需要另外审计。

## 资源如何产生

| 资源 | 来源、使用方式和分发边界 |
| --- | --- |
| 基础拼音表与九键索引 | [ICU 生成器](../agent/MiniCPM_Go/tools/pinyin.py) 使用 Windows ICU 和 GB2312 字符集。[索引生成器](../frameworks/PineaSDK/tools/pinyin_index.py) 处理词序。清单固定两份结果的原始字节摘要。 |
| 设置菜单字形 | [menu_masks.py](../apps/settings/tools/menu_masks.py) 在板端把固定文字转换为掩码。清单固定掩码摘要，设备字体文件留在板端。 |
| 手势模型与样例 | 按[导出步骤](../apps/gesture_classifier/README.md)从本地备份生成，未提供权重时只能验证通用页面和接口。 |
| 视觉模型和驱动 | [模型目录](../models/pinea_models.py) 提供路径，MaixPy、MaixCDK、AX 系列 SDK 及实际模型由配套固件或本地安装提供。 |
| 插件与云端 | 设备版提供固定的 Node 运行时、插件包和经许可的参考音色。用户帐号、录音、远程授权和测试媒体仅留本机。 |
| 桌面与宠物 | 共享素材由本地生成流程准备，工作副本按 [assets/local.txt](../assets/local.txt) 排除。发布只接受指定的 PET2 和 PCA1 图集。 |

## 设备安装包

Git 源码、开发机工作副本和设备安装包分别管理。v0.3.0 的离线包增加[发布输入清单](../tools/packaging/runtime_inputs.json)和[组装步骤](../tools/packaging/README.md)。蓝牙音频、Lua 和 SpeexDSP 使用 Ubuntu Jammy ARM64 软件包中的指定文件。包内 `payload/opt/pineacam/minicpm-go/notices.zip` 提供这些组件对应的源码、Debian 打包资料和许可文件。Node 的许可在同目录的 `NODE-LICENSE`，插件许可随插件包提供。官方固件、云端密钥、原厂模型及个人数据不进入安装包。

重新生成拼音表或菜单掩码后，先比较内容并复测应用，再由维护者在清单更新对应 SHA-256。校验命令不会自动重写摘要。
