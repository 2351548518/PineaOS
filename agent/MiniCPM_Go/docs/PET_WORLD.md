# 宠物的探索乐园

在「宠物 → 探索乐园」选择一张卡片。带「切换型号」的卡片可在启动前选择本机已安装的模型。点击「开启镜头，一起玩」后才读取图像。点结束、返回或离开页面即可关闭。一轮 90 秒，最多增加 12 点亲密度。结算保留亲密度和图鉴进度，下一轮重新开始。

先试「颜色接龙」。用红、黄、绿、蓝、紫、橙色物品依次对准中央方框，每种颜色至少保持三帧。再试「物品记忆」，将杯子放到中心，保持相机和物品不动，看到“我记住啦”后移出杯子。等提示物品不见，再把同一只杯子放回原处。

## 17 种探索玩法

下表只列 [pet_world.py](../app/companions/pet_world.py) 提供的玩法。手势、表情、笑脸和人体姿势见 [pet_vision.py](../app/companions/pet_vision.py)。相机画面由 [pet_local.py](../app/companions/pet_local.py) 的短时进程提供，每轮只启用一套识别流程。界面由 [pet_lab.py](../tests/fixtures/legacy_ui/pet_lab.py) 负责。

| 分组 | 玩法 | 怎么玩和适用范围 |
| --- | --- | --- |
| 一起玩 | 同伴点数 `world` | 分别凑出 1、2、3 人，稳定三帧得分。YOLO-World 四类表只统计 person 总数，不显示框、不关联身份。 |
| 魔镜 | 颜色接龙 `color` | 按顺序凑六色。用中心九个像素的通道中位数判断，阴影、反光与白平衡都会影响结果。 |
| 寻宝 | 物品寻宝 `hunt` | 依次或同时找饮品容器、文具、电器三类。杯子、书和鼠标各算一类。 |
| 寻宝 | 物品猜谜 `guess` | 对准一件物品，稳定三帧揭晓 MobileNetV2 第一候选。常见物品有中文别名，其他类别显示原模型的英文短名。 |
| 寻宝 | 物品点数 `count` | 摆出同类物品，显示最高置信度类别的数量与本帧物品总数。每类凑对得一次分，连续画面不会累计成多件。 |
| 寻宝 | 追踪挑战 `track` | 将物品放入中心框两秒，MixFormerV2 锁定后分别移向画面左右。连续六帧跟丢会回到中心重新锁定。 |
| 寻宝 | 物品记忆 `memory` | MobileNetV2 无分类头版本只记一个物品区域的特征，先测稳定时的距离，再测移开后的距离。相机移动、背景变化和相似物品可能误触发。成功或退出时清空特征。请只对准物品。 |
| 寻宝 | 找猫挑战 `cat` | 实验版。把猫咪照片放进镜头，保持三帧，等宠物提醒你核实结果。 |
| 魔镜 | 远近热图 `depth` | 红近蓝远，每帧自行调整范围。默认 YOLO26Depth，可切换到 Depth Anything V2。显示中心区域相对位置，不输出米数，不能用作避障或测距依据。 |
| 魔镜 | 彩色剪影 `segment` | 让宠物给常见物品描轮廓。YOLO11n-seg 每帧最多直接画六个实例掩膜，计数包括其他识别到的物品。 |
| 魔镜 | 超分放大 `super` | 取中央 256 × 192 亮度区域，用 SR 2.5 倍网络输出 640 × 480 黑白图。细节由模型推断。 |
| 魔镜 | 航拍找角 `obb` | 将镜头对准俯视图上的飞机、船、球场或车辆。YOLO11n-OBB 输出旋转框和角度，不适合普通桌面小物。 |
| 识读 | 文字拾取 `ocr` | 只展示命中本地词卡的整行词，例如“松果”“你好”“苹果”“HELLO”“CAT”。其他文字仅显示检测到的行数。可切换中英模型。 |
| 识读 | 扫码侦探 `qr` | 先缩为 320 × 240，再用 MaixPy 图像算法识别二维码类型。 |
| 识读 | 二维码定位 `qr_npu` | YOLOv8 先定位，再裁剪含留白的区域交给解码器。只在解码成功后计分。 |
| 识读 | 条码侦探 `barcode` | 对准中间横框，支持的条码只报告内容类别。 |
| 识读 | 寻找方块码 `tag` | 对准 AprilTag TAG36H11 标记。显示编号和角点，换编号继续得分。 |

**画面与隐私。** 这些玩法从本机加载模型，不联网、不录音，不把画面或识别内容写入文件。图像和物品特征只用于当前轮。相机预览仍包含镜头内原始画面，请避开证件、个人资料和私密二维码。OCR 回传词卡或行数，二维码和条码回传类别，均不会执行指令、连接 Wi-Fi 或打开网页。用于计分的文字只有内置词卡，二维码同一类型一轮只计一次。物品寻宝、点数和分割主动忽略 person 类。

## 本地验证

在项目根目录运行以下命令。测试使用模拟帧和模型替身，覆盖模式及型号白名单、稳定判定、奖励去重、隐私过滤、区域映射、远近方向、超分输出缓冲和退出清理。未安装 NumPy 时两项张量测试会跳过。测试不会加载 MaixPy 或读取传感器。

```powershell
python -I -B -X utf8 tests/test_pet_world.py -v
```

在开发板验证时，可先把 640 × 480 RGB888 合成图传入 `Engine(mode, model).step(img)`，逐组验证 `MODELS` 中的 27 个组合，包括四个无需模型的模式。每次结束在 `finally` 中执行 `close()`，更换模式时重开独立进程。空白图可检查模型装载和无目标返回，无法验证识别准确性。正例可用印刷词卡、合成的普通文本二维码和不同颜色的卡纸。物品记忆应验证“在场 → 移走 → 回到原位”全过程。

### YOLO-World 图片验证

这台板上两种 YOLO-World 模型首次推理出现过异常计数或漏检。现版本在这两个模式第一次收到画面时各多做一次预跑，丢弃结果。后续每帧只推理一次。单元测试模拟首次错误结果，验证错误检测不会传给用户或计入得分。

用电脑上 scikit-image 自带的公开图片做板端复核，猫咪样本 `chelsea.png` 后续帧能检出猫，`astronaut.png`、`coffee.png` 和摩托车样本未触发猫咪检测。修复后对 1、2、3 张航天员照片组成的拼图分别计数 1、2、3，均触发奖励。以上少量样本只用于核对模型与标签对应关系，无法推论真实环境的识别率。

## 机型和模型取舍

参考板为 MaixCAM2、MaixPy 4.12.6，开启 AI ISP。清单取自这台板上的 `/root/models` 和 `/maixapp/apps`。切换模式不会修改 AI ISP、开启模型下载或访问个人凭据。装有同名文件的其他固件仍需核对标签和接口。以下容量为板上目录占用，不能用来估算运行内存。

| 模型或能力 | 本机依据和本次取舍 |
| --- | --- |
| YOLO11、YOLO26、YOLOv5 | `hunt` 和 `count` 可选择四个 COCO 检测模型。分割和旋转框分别参照官方 `yolo11_seg/main.py`、`yolo_obb/main.py`。旋转角换算遵循 [MaixCDK Object](https://github.com/sipeed/MaixCDK/blob/main/components/nn/include/maix_nn_object.hpp)。 |
| 深度和超分 | [YOLO26Depth 官方示例](https://github.com/sipeed/MaixPy/blob/main/examples/vision/ai_vision/nn_yolo26_depth.py)与板上 `mono_depth_estimation/main.py` 分别提供两条深度路线。超分只开放本机 AI ISP 开启时验证过的 `sr2.5_ir32_npu1` 和 `sr2.5_ir48_npu1`。未启用普通 SR 2.5、SR3、ESPCN x2/x3。 |
| YOLO-World | 参照 [MaixPy 类别向量说明](https://github.com/sipeed/MaixPy/blob/main/docs/doc/zh/vision/yolo_world.md)。本机 `yolo-world_4_class_person.txt` 依次为 person、bicycle、car、motorcycle。`yolo-world_1_class_person.txt` 实际只写了 cat。程序核对标签后才运行，沿用原有向量文件，不训练或生成新向量。 |
| 物品特征 | [SelfLearnClassifier](https://github.com/sipeed/MaixCDK/blob/main/components/nn/include/maix_nn_self_learn_classifier.hpp) 输出特征距离，数值越小越相似。只调用 add_class、classify、clear，没有特征文件读写。 |
| MeloTTS | `melotts/melotts-zh.mud` 指向 ONNX 编码器、AX 解码器、词表及混合音色，采样率 44,100 Hz。目录约 82 MiB。视觉模式无需语音播报，没有加载，也未验证当前 AI ISP 配置下的声音输出。 |
| SenseVoice 和传统语音模型 | `speech/main.py` 和 `local_chat/main.py` 通过 `maix.sensevoice` 使用 `sensevoice-maixcam2/model.mud`。目录约 484 MiB，包含独立服务和流式模型。官方语音程序有 4 GB 机型检查。另一个 `am_3332_192_int8.mud` 标为 speech，引用 CNN-CTC 声学模型。均未在探索模块中加载。 |
| Qwen2.5 | 预装 `Qwen2.5-0.5B-Instruct` 约 772 MiB。官方 `local_chat/README.md` 要求 4 GB 机型并关闭 AI ISP，代码使用 `nn.Qwen`。本玩法只做固定反馈，未启动该模型和本地分词服务。 |
| SmolVLM | 预装 `smolvlm-256m-instruct-maixcam2` 约 330 MiB。官方 `local_vlm/README.md` 将 SmolVLM 标为英文输出，`main.py` 会改动 AI ISP 并加载 `nn.SmolVLM`。本玩法没有加载。菜单中另见 Qwen3-VL、InternVL，但这次未在本机模型目录看到对应权重。 |
| 车牌 | 本机目录有 PP-OCR 文字模型，未发现可核实的专用车牌检测和车牌识别权重。没有把通用文字识别或上述 CNN-CTC 声学模型当成车牌识别。 |
| 人脸特征 | 官方 `face_recognizer/main.py` 使用 `insghtface_webface_r50.mud`，文件名沿用本机拼写，清单标注 `face_feature`。本表 17 种玩法均不用该模型。另有「躲猫猫」，在本轮单独同意后短时使用。多人入镜时暂停，退出会清除临时特征，不读写人脸库。 |
