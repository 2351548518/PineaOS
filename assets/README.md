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

[私有输入](local.txt) 仍由使用者在本机准备。通过 `tools/pinea.py assets` 可检查缺项，公开构建不要求复制录音或原始素材。
