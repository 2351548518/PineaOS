# 模型目录和推理调度

[manifest.toml](manifest.toml) 列出六类配置、可选项、宠物模型候选顺序和调度间隔。每个本地标识只对应一个相对路径。模型文件保存在板上，仓库只保存元数据。

- [视觉](configs/vision.toml)、[检测](configs/detection.toml)、[分类](configs/classification.toml) 和 [手势](configs/gesture.toml) 提供本地推理入口。SDK 通过 [NPU 适配器](../hardware/npu/pinea_npu.py) 核对请求、阈值与文件。
- [语音](configs/speech.toml) 和 [多模态](configs/multimodal.toml) 分开登记本地文件与远程模型 ID。登记远程模型不代表设备拥有访问权限。
- [宠物识别](../agent/MiniCPM_Go/app/ambient/ambient_sensor.py) 以手势为优先。人脸和物体检测按截止时间错开，在空闲时降低检测频率。进程间相机和 NPU 的互斥由 [本机服务](../services/README.md) 协调。

修改 TOML 后运行 `python -IB tools/build/models.py`。该命令生成 SDK 目录、Agent 平铺模块和 C++ [模型头文件](../agent/MiniCPM_Go/native/agent/models/registry.hpp)，同时同步设备客户端。运行 `python -IB tools/build/models.py --check` 可以只读检查内容。现有模型的加载方式及兼容约束仍由各适配器负责。

可在有模型目录的受信任机器上运行 `python -IB tools/build/models.py --inventory /root/models`。只检查已登记路径是否有文件。缺少必需项返回非零，缺少可选项单独报告。不检查权重完整性、授权、内存余量或模型能否加载。
