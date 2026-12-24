# 共享资源

[清单](manifest.toml) 给每个公共资源指定一个源和明确的消费路径。桌面和 Agent 独立发布，安装包保留各自原有文件名。运行 `python -IB tools/build/assets.py` 同步，添加 `--check` 只比较，添加 `--local-audio` 仅核对本机可选语音样本的 WAV 头。

| 修改内容 | 编辑位置 |
| --- | --- |
| 桌面和对话图标 | [icons](icons/) |
| 桌面图标渐变和控制中心风景颜色 | [themes](themes/palette.toml)、[wallpapers](wallpapers/palette.toml) |
| 设置文字蒙版生成器 | [fonts/menu_masks.py](fonts/menu_masks.py) |
| 宠物动作与帧格式 | [PineaPet](../frameworks/PineaPet/buddy_cat.py)、[pets](pets/) |
| 本地参考音频格式 | [sounds/voice.toml](sounds/voice.toml) |

在装好 Pillow 和 NumPy 的本地工作树，`python -IB assets/pets/bake.py` 会生成并逐帧回读 PET2，再替换桌面和 Agent 使用的本地帧包。预览脚本在 [pets/preview.py](pets/preview.py)。资源更新后需重新核验消费模块的固定摘要。

[本地输入清单](local.txt) 列出开发树中不纳入 Git 的工作副本。通过 `tools/pinea.py assets` 可检查缺项。v0.3.0 的设备安装包从独立的发布目录获取经过许可的参考音色和两种宠物图集，只允许[固定摘要](../tools/packaging/runtime_inputs.json)匹配的版本。普通安装者无需准备素材，源码检出不包含这些文件。
