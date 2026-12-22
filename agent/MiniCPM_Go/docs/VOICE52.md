# v52 前台语音、任务交接和可选界面编译

## 生效范围

v52 的 [C++17 语音库](../native/voice52/bridge.cpp) 通过 ABI 5202 提供无状态函数。它不持有会话、麦克风、摄像头、网络连接或执行任务的权限。

| 环节 | 实现 |
| --- | --- |
| 采集 | 旧固件四槽声卡校验两个保留槽，前两个槽混成单声道。已有 Duplex 回声消除路径保持原样 |
| 音频 | C++ 在有界缓冲区内转换 S16 和 float32，拒绝截断、非有限值和错误的采样布局 |
| 拾音提示 | 每帧用 64 位整数累积平方和，扣除直流分量后比较方差，避免创建 NumPy 数组。连续两帧越过阈值才更新最近发声时间 |
| 工具调用 | 原生函数检查静音、最近送达的语音帧、语句结束间隔和同一帧重复提交，复核否定、风险动作、追问时效和任务占用 |
| 前台 | [harness.py](../app/runtime/harness.py) 复核会话和任务，保留授权、任务回执和屏幕交接。[live.py](../app/voice/live.py) 与 [protocol.py](../app/voice/protocol.py) 共享音频转换库 |

参考 dsh-Go 的 app/lib/ui/chat/voice/voice_controller.dart 中 _onEvent 和 _completeSystem，区分音量、临时文本、最终文本。参考 deepseek-harness 的 packages/core/tools/src/pipeline.ts 中 capturedDefinition，提交前再次核对原始调用条件。这里使用板上已有的 O5 工具帧和任务队列，未引入 Flutter、Node 进程，也没有引入额外的语音识别服务。

**拾音提示仅代表本机测到声音。** 它无法证明模型已听清。若 O5 没有独立的用户转写，仍会标明工具转述。即使会话处于完全执行模式，涉及 MCP 的语音任务也要核对原文后才能转交。追问、旧工具和后台语音不能代替这次核对。面板批准只提交目标，远程服务名、参数和访问范围仍由原生运行时检查。

## 推荐安装

从 MiniCPM_Go 项目根目录在电脑上执行。构建器默认复用同级 PineaDesk/native/.cross21 内的 Zig。

    python -B tools/build_voice52.py --host
    python -B tools/layout.py test -q tests/test_voice52_native.py tests/test_voice51_agent.py tests/test_duplex44.py tests/test_execution44.py tests/test_native48_ui.py tests/test_sequence45.py

先备份板上已有文件，在应用退出后将下表文件安装至 /maixapp/apps/minicpm_go/。沿用现有扁平目录，文件由 root 持有，权限 0644。主程序与桌面签名无需变更。Windows 测试 DLL 不上板。

| 电脑路径 | 板端文件 |
| --- | --- |
| build/voice52/libgo_voice52.so | libgo_voice52.so |
| app/runtime/harness.py | harness.py |
| app/voice/live.py | live.py |
| app/voice/protocol.py | protocol.py |

程序只从当前模块所在目录加载库。拒绝软链接、非 root 持有、组或其他用户可写的库。库缺失、ABI 不一致和加载失败时，自动改用兼容代码。若出现异常，退出应用，移走此库，重新启动即可启用 Python 与 NumPy 路径。完整回退需一起恢复原本三个 Python 文件。

## 验证

电脑测试覆盖 65,536 个 S16 值、异常输入、直流偏置、阈值边界、448 组语音帧判定和 5,888 组任务判定。测试在普通模式和预加载同源 Windows C++ 库模式各通过 71 项，各有 1 项 Linux 套接字测试需在板上执行。对比只针对上述输入，极接近阈值的任意信号仍可能因浮点舍入产生差异。

安装后另行同步测试脚本，在板端工程根目录执行以下命令。

    python3 -IBu tests/test_voice52_native.py --probe

它在两个独立进程中各模拟 96 秒的活动语音计算，输出首次调用耗时、每秒流的 CPU 毫秒、进程峰值内存及其增量，然后执行七项功能测试。只在内存中生成音频。计算不含真实设备、回声消除、网络、模型推理和外放，因此不能用该数字推算完整通话延迟。

## 可选的界面与协议扩展

    python -IBu tools/build_extensions52.py

该工具从 layout.py 的源文件清单定位模块。默认编译 harness、live、protocol、panel、chat_ui。可显式指定其他已登记模块名，不支持替换 main.py。构建仅在临时目录中对一个长度不同的整型元组成员测试作等价列表转换，以兼容 Cython 3.2 的类型检查。输出目录 build/voice52/extensions 包含 ARM64 扩展与 manifest.json。清单记录各模块源文件和产物的 SHA-256，仅使用清单列出的文件。

先将扩展与清单放在工程暂存目录，保持生产目录不变，然后运行隔离验证。若待测版本尚未上线，可追加 --app 指向另一份完整的扁平应用目录。

    python3 -IBu tests/qa52_extensions.py build/voice52/extensions

脚本检查 Python 3.13 ABI、源码及二进制摘要，再在临时目录分别加载源码和扩展。它对比固定输入下的中文键盘、MCP 核对页和 PCM 结果。模拟服务拦截所有提交，不向设备、模型或 MCP 服务发请求。

真板隔离验证中五个扩展均成功导入。单次测试中源码导入耗时 755.07 毫秒，扩展导入耗时 447.24 毫秒。该时间只覆盖导入模块，不能代表整个应用的启动时间。扩展仍依赖 CPython 3.13 和相应的 Python 模块，也保留 Pillow 绘图。

## 单独激活已验证的界面扩展

在板端工程根目录用 root 执行 [activate_extensions52.py](../tools/activate_extensions52.py)。脚本限定本次真板验证过的清单、五个扩展、配套源码和 C++ 语音库的摘要。若重建了不同版本，需重新测试并更新脚本中的摘要。

    python3 -IBu tools/activate_extensions52.py --check
    python3 -IBu tools/activate_extensions52.py --install
    python3 -IBu tools/activate_extensions52.py --verify

第一条只检查版本和待装文件。第二条在桌面空闲且无触控、语音、待启动应用和活动任务时，分文件以不覆盖现有目标的原子重命名发布，保留全部同名源码。安装或卸载失败时尝试恢复操作前状态。第三条只校验板上源码、语音库与全部已启用扩展。全过程不要求重启桌面或任务服务。

扩展优先于同名源码导入。**回退 v52、覆盖这五个 Python 模块或全量升级前，先移走扩展。** 确认应用已退出且无任务执行，再运行以下命令。

    python3 -IBu tools/activate_extensions52.py --remove

卸载命令不依赖工程内的其他文件，支持断电后移走已知的部分扩展。目标已不存在时可以重复执行。遇到未知内容、软链接或异常权限会停止，不会清除来源不明的程序。全量安装器可以在修改旧应用或停止服务前用 run(sys.executable, "-IB", str(ROOT/"tools/activate_extensions52.py"), "--remove") 调用，失败时中止升级。
