# NPU 适配

[pinea_npu.py](pinea_npu.py)校验 Rust 页面传入的方法、模型 ID 和三个阈值，按[模型索引](../../models/pinea_models.py)解析路径，并选择对应 Maix 驱动。使用 npu.compute() 的非相机推理任务在退出时归还资源，异常时也会释放。

[通用视觉桥](../../frameworks/PineaSDK/app/pinea_vision.py)同时申请相机及 NPU。独立视觉应用可以各自实现推理和标注。跑分工具保留固件校验过的独立适配器。模型权重、固件库均不由该模块下载或发布。

~~~sh
python -IB -X utf8 frameworks/PineaSDK/tests/test_hal.py
~~~
