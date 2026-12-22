# 传感器适配

[pinea_sensors.py](pinea_sensors.py)包含两类复用逻辑。

- GuardedPreview 管理四个跟踪和控制应用的读帧、暂停、超时停机与关闭。每个应用自行实现模型建立、识别结果处理与受控输出。
- SensorScope 管理热成像和 ToF 共五个应用的色板、取样、可见光叠加、超分和保存。各传感器的引脚和协议保留在对应应用中。关闭时按逆序恢复实际修改的引脚。演示模式不申请真机资源。

下面的主机测试使用合成数据与假驱动。真实总线、传感器和外设联动要在适配的板端单独验收。

~~~sh
python -IB -X utf8 frameworks/PineaSDK/tools/check_apps.py thermal_camera thermal160_camera thermal256_camera thermal256_night_vision tof_camera face_tracking face_recognizer usb_hand_ctrl usb_pose_mario
~~~
