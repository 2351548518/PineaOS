# PineaDesk 原生前端和画面合成

当前版本见[系统桌面与应用导航](../docs/system_navigation.md)。[shell_gestures.rs](../gestures/shell_gestures.rs) 管理触摸与传感器的等待时间及手势方向。[layers.rs](../compositor/layers.rs) 一次合成应用、顶栏、宠物和状态条，保留降级路径。

见[构建、验证与回滚说明](../docs/control_center_integration.md)。当前默认入口为 [session_manager.cpp](../launcher/session_manager.cpp) 和 [frontend.c](frontend.c)。[shade.rs](../control_center/shade.rs) 管理系统面板的手势归属和合成。完整仓库和旧版暂存工具的用法见[桌面源码分层](../README.md)。

`libpineadesk_blit.so` 处理启动时图标向卡片展开、回桌面时的缩放与渐隐，以及左右翻页时的图标移动与底栏渐变。合成函数读入两张 640×480 同通道顺序的图像，输出一张同规格图。启动动画支持 RGB888，另两种动画也可输出 BGR888。Rust 部分没有文件或网络操作，不保存指针，不在堆上分配内存。前端链接的系统 libc 提供 `memcpy` 和 `memset`。

0.14 增加了 `prepare_paging(...,header=...)`。可选的 640×122 RGB888 顶栏由桌面合成一次，Rust 在每帧直接写入该块，再平移图标，底栏仅对发生变化的分段做混色。传入头图时起止帧也走同一条路径。没有新导出符号的旧库会在准备阶段拼接顶部。原始页面始终保持无覆盖层，供桌面导航、触控和页面缓存使用。

0.15 增加固定壁纸翻页。图标和文字层保留透明边缘，横向滑动只移动图标采样位置。壁纸始终按显示坐标取色。ARM64 用 NEON 每次合成 16 个像素，以整数乘加和两次带舍入移位完成混色。图标区内的输出与 Pillow 直通透明度贴图一致。顶栏和底栏仍按原位置绘制。

## MiniCPM Go 的前台校验

[session.py](../app/session.py) 核验启动脚本的摘要、目录和文件权限，以及 Rust 前台的摘要。原板端、固定源码前缀 /pinea 和拆出共享界面与输入模块后的构建分别采用固定的 SHA-256。其他二进制文件均被拒绝。修改前台后需重新核对产物、更新对应摘要并执行以下命令。桌面内置 session 模块，部署时必须保持该模块与前端一致。

```
python -B tests/test_managed_python.py
python -IB native/compile_frontend.py
python -B tests/test_frontend.py
```

第二条需要本地交叉编译缓存 native/.cross21，包括 Cython、Zig 和目标 Python 3.13 的开发文件。缓存和编译产物不随仓库分发。

## 构建与验证

从 PineaDesk 根目录运行下列命令。

```powershell
python -B native/build.py
python -B tests/test_native_blit.py -v
```

构建脚本优先使用`PINEA_TOOLCHAIN` 指向的 Rust 工具链，默认路径为仓库根目录下的 `frameworks/PineaSDK/build/toolchain`。也可通过 `--toolchain` 指定包含 `bin/rustc` 和 `lib/rustlib` 的目录。若使用 PATH 上的 rustc，请预先安装 `aarch64-unknown-linux-gnu` 编译目标。脚本调用 rustc 自带的 rust-lld，全程离线，不依赖 Cargo 包或板端编译器。

使用同一套 Windows 交叉工具链和 SDK 的 `build/sysroot` 后，运行 `python -IB native/test_native_frontend.py` 可编译 AArch64 手势测试程序到 `build/test_window21`。可用 `PINEA_SYSROOT` 覆盖链接库目录。此命令仅编译，不运行板端测试。

ARM64 产物固定写入 `native/libpineadesk_blit.so`。Windows 默认运行 Python 桥和文件检查，跳过依赖原生库的内核测试。有宿主 Rust 标准库和系统链接器时可先运行 `python -B native/build.py --host`，生成独立的宿主测试库。此选项优先使用 PATH 中的 Rust。部署到板上时只需把 `native_blit.py` 和 ARM64 的 `.so` 放在一起。

在有项目源码的 ARM64 板或已构建宿主测试库的电脑上，可重复运行下列命令。

```sh
python3 -B tests/test_native_blit.py -v
python3 -B tests/timing_blit.py
python3 -B tests/timing_blit.py --motion all --rounds 9 --packed
python3 -B native/timing_layers.py --rounds 5
```

测试只生成内存中的彩色图案。对照测试覆盖边界坐标、动画首尾、两个翻页方向、色序、输出帧生命周期、非法尺寸、重叠的读写指针和空指针。允许不同平台的浮点混色产生至多一级通道误差。`timing_blit.py` 默认比较 Pillow 和 Rust 各自绘制五帧启动动画的用时。它单列准备时间、单帧中位数和第 95 百分位，还比较包括准备和生成 RGB 字节在内的整段耗时，排除实际屏幕刷新、触摸和应用启动时间。`--packed` 表示传给 Rust 桥的两张输入已打包为 RGB 字节。比较 BGR 和 RGB 的实际显示速度时，应在板端分别使用匹配的显示格式并计入显示函数耗时。

`timing_layers.py` 执行固定壁纸像素核验和三组计时。旧版整块平移会移动壁纸，只作为耗时基准。新版 Rust 和 Pillow 都将透明图标叠到固定壁纸上。输入已预先生成，测试不包括生成图块的开销。

## 调用方式

```python
import native_blit

if native_blit.available():
    draw = native_blit.prepare_returning(last, home, center)
    for progress in (.15, .37, .60, .82, .99):
        display_rgb(draw(progress))
    del draw
```

- `prepare_opening(home, loading, center=None)` 将桌面图标展开成加载卡片。传入点击的图标中心，函数会在展开前擦除原图标和标题。省略坐标时从屏幕中心展开。Python 计算一次当前帧的几何参数，Rust 合成背景、时钟、圆角阴影、图标、文字与加载点。
- `prepare_returning(last, home, center)` 的中心为坐标对或 `None`。
- `prepare_paging(old, new, direction)` 在方向为正数时向左滑。
- 固定壁纸时传入 `prepare_paging(old, new, direction, header=header, layers=(old_rgba, new_rgba, wall_rgb))`。三块图层都是覆盖第 122 至 386 行的 640×265 不可变字节串，前两块为非预乘 RGBA，最后一块为 RGB。完整页面提供首尾帧和底栏。可选顶栏为 640×122 RGB。标准 RGB 输出直接复用三块输入，单帧只分配输出缓冲区。库缺少 `pinea_paging_layers` 时抛出 `RuntimeError`，由调用方切换到保留固定壁纸的 Pillow 分支。
- 两个输入均可为 PIL RGB 图像或恰好 921600 字节的不可变 RGB 数据。RGBA 输入请先用 `.convert("RGB")` 转换。
- 每次动画创建一个绘制函数，顺序调用并在结束时释放，勿跨线程共享同一绘制函数。它持有两份输入，默认 RGB 模式可复用已打包的 bytes。每帧返回不可变的 bytes。若使用 `copy=False`，调用方应保留画面引用，直到显示后端完成读取。
- `returning(last, home, center, progress)` 和 `paging(old, new, direction, progress)` 返回单张 PIL 图，适合单帧校验。循环绘制时应使用 `prepare_*`。
- 加载失败时 `available()` 返回 False，原因可从 `load_error` 查看。调用方应继续使用原有的 `motion` 实现。

## 选择 BGR 输出

```python
if native_blit.available():
    draw = native_blit.prepare_paging(old, new, 1, output="BGR")
    for progress in (.11, .28, .45, .62, .79, .95):
        display_bgr(draw(progress))
    del draw
```

`prepare_returning` 和 `prepare_paging` 都支持 `output="BGR"`。输入始终是 RGB，默认输出也为 RGB。缩放、裁切和混色对每个颜色通道使用同样的算法，因此准备阶段对两张输入各交换一次红蓝分量即可。后续每帧直接按 BGR 合成，包括动画起止帧。不要再对这批帧调用 `rgb_to_bgr`，否则红蓝会再次互换。

单帧转换可调用 `native_blit.rgb_to_bgr(src)`。PIL 图像直接打包成 BGR。对 RGB bytes，ARM64 内核使用 NEON 的 `ld3` 与 `st3` 每轮处理 32 像素。其他架构使用通用 Rust 循环，旧版本库缺少该符号时仅此转换回退到 Pillow。

CPython 上，桥接脚本用 `PyBytes_FromStringAndSize(NULL, 921600)` 分配一帧未发布的缓冲区。内核写满整帧且成功返回后，脚本才把它作为 bytes 交给调用者，省去一次 900 KiB 的整帧复制。失败时会释放缓冲区。其他解释器使用可复用的 900 KiB 临时区，每帧复制为独立的 bytes。

若调整了 `app/motion.py` 的动画曲线、图标区域或底栏位置，请同步修改桥接脚本与 Rust 常量，并重新运行对照测试。
