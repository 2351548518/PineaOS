# 月薪喵和奶娃

月薪喵和奶娃的待机、互动、休息和挥手动画（`system32/pets.gif`）

## 在板上玩

点桌面宠物旁的气泡。顶部从左到右依次是榛果、白露、薄荷、团子、月薪喵（`system32/picker-4.png`）和奶娃（`system32/picker-5.png`）。选好头像，点右上角「返回」。切换伙伴会保留已有成长进度，也不会打开摄像头或改变云端设置。

- 在离线模式轻点宠物。每次间隔小于 4 秒会依次播放 10 种互动，停一会儿又从头开始。长按约 1 秒后松手可以抱抱。
- 在 MiniCPM Go 进入「宠物 → 伙伴与表情」，点头像后可以直接挑 16 种动作。试试月薪喵扑鱼、举爪、趴平（`system32/reactions4.png`）或奶娃比耶、送花、侧躺（`system32/reactions5.png`）。两个入口共用同一份选择，回到桌面后即可看到。

## 动画和验证

两只宠物按照用户提供的参考图重绘。每只 25 种动作，含待机、休息、任务反馈等，每种 8 帧。电脑上从 PineaDesk 目录运行 `python -IB tools/pet_assets/bake.py` 生成并校验桌面和 MiniCPM Go 的资源，再运行 `python -IB tools/pet_assets/preview.py` 更新预览。需要 Pillow 和 NumPy。两边的 `buddy_cat.py` 和 `buddy_cat.rgbz` 必须同步发布，修改内置模块后还需重新构建桌面前端。

板端按帧解压，桌面使用 95 × 110，伙伴面板大图使用 164 × 190。两只共 800 个大小图帧在板上逐帧解码通过。桌面图帧解码中位数约为 1.09 和 1.17 毫秒，只计解码。MiniCPM Go 使用安装目录里的代码和临时存档验证选择、动作、布局和进度恢复。板上应用测试（`system32/go.log`） · 128 项回归（`system32/units.log`）

在已安装的桌面用触摸事件切换至两只新宠物，分别轻点三次并长按一次，每次检测到 9 次显示帧更新。最后选回团子。测试前后成长记录、陪伴积分和云端用量一致，视频输入未启动。真机记录（`system32/physical.log`） · [测试程序](../tests/qa_pets.py)

## 核验和恢复

电脑备份在 `build/system32/before/`。板上已验证安装和回退快照，未执行实际回退。在板上用以下命令只读核验本次发布。

```sh
cd /root/pinea-v022-session/desk
python3 -IBu tools/publish_pets.py --check
python3 -IBu tools/publish_pets.py --check-restore pets32-dtrdmh72
```

如需撤销，先选回原来的四只之一，退出 MiniCPM Go，待桌面空闲后在上述目录执行 `python3 -IBu tools/publish_pets.py --idle-restore pets32-dtrdmh72`。这会重启桌面并恢复上一版应用文件，旧版不支持月薪喵和奶娃。

安装记录（`system32/install.log`） · 版本核验（`system32/check.log`） · 回退快照核验（`system32/restore.log`）
