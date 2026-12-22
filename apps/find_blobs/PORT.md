# 色块识别

独立应用 `find_blobs`，使用 PineaSDK 画布和 MaixPy 图像算子。Rust 管理触控、LAB 区间、取色、结果筛选与绘制。`app/color_adapter.py` 继承共享的 `VisionAdapter`，调用 [MaixPy 图像接口](https://wiki.sipeed.com/maixpy/api/maix/image.html)。

## 操作

- 打开后使用 320 × 240 本地 RGB 镜头预览。右上角暂停或继续。暂停时可在同一帧反复选择目标、修改阈值、查看二值图。
- 点画面采集该像素的 RGB 和 LAB 值。点「用取色」将阈值设为 L 上下各 12、A 和 B 上下各 18，并截到有效范围。二值图模式也从原始彩色帧采样。
- 点右侧对应的上限或下限，再点按或拖动底部滑条调整。减号和加号每次调整 1，长按调整 10。上下限不得交叉。
- 「重置」恢复默认阈值。「保存」仅写入六个阈值到 `/root/.pineadesk/find_blobs/lab.txt`。未点保存时不改变磁盘配置。启动时忽略损坏、不安全或超大的配置。
- 顶部返回或边缘返回结束预览。应用默认关闭串口上报，不联网、不保存画面。

## 识别逻辑

原版 README 指向 [寻找色块](https://wiki.sipeed.com/maixpy/doc/zh/vision/find_blobs.html)。本版默认筛选红色区域，LAB 阈值为 `0, 100, 25, 127, 10, 127`。`find_blobs` 使用双向步长 2、面积下限 60、像素下限 40，合并相距不超过 2 像素的邻近区域。对前 32 个候选按像素数排序，最多标示 12 个边框和中心点。大色块优先高亮。

坐标对应 320 × 240 采集画面，显示区域为 384 × 288。右侧二值图显示匹配范围。长按顶部可启用 UART 坐标上报，暂停或离开时停发。未接外部控制器实测，协议与操作详见 [README](README.md)。

## 验收

- `python -B tests/test_find_blobs.py` 使用模拟图像和临时配置，验证暂停、重新识别、取样、配置边界、失败恢复与资源释放。
- `python3 -B tests/native_color.py` 用板端 MaixPy 和内存中的红色矩形验证图像算子、阈值取样与二值化，无需打开摄像头。
- ARM64 测试程序包含界面交互和越界校验。运行原生验收需要可导入 `pinea_vision.py`。
