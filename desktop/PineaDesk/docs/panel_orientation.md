# 控制中心方向修复

本次在 1 GB MaixCAM2、PineaDesk 29 上仅更新 `/maixapp/apps/pinea_desk/libdisplay24.so`。主画面由 MaixCDK 设置纵向翻转并旋转 90°，独立 AR24 叠加层绕过了主画面的方向处理。旧版对图层只做了旋转，标题上下镜像，下拉时屏幕底边先被覆盖。原测试与实现使用同一错误假设。

[C++ 实现](../window/window_surface.cpp)在首次申请图层时核验 `/boot/board` 的机型、`disp_flip=1` 与 `disp_mirror=0`。方向未经校准时，控制中心走已有的主层合成路径。已校准时，物理页内的字索引为 `x * 480 + y`。只在内容变化时转置一次。拖动时从面板最后 N 行连续拷贝到屏幕最上方 N 行，剩余区域由硬件混合半透明遮罩。触屏坐标、输入分派和应用生命周期逻辑未改动。

## 板端结果

| 检查 | 修复前 | 修复后 |
| --- | --- | --- |
| 标题 144 × 48 区域，按正常方向比对 | 6,912 像素不符 | 0 像素不符 |
| 同一区域，按上下翻转比对 | 0 像素不符 | 6,912 像素不符 |
| 展开 19 行时顶边、底边的透明通道 | 3、255 | 255、3 |
| 27 个展开和收起中间样本 | 面板在下方 | 面板在上方 |

修复前预期失败记录（`system30/before.log`） · 修复后通过记录（`system30/after.log`） · 桌面与设置返回测试（`system30/return.log`） · 图层与窗口测试（`system30/build.log`） · 安装记录（`system30/install.log`） · 回退检查（`system30/restore.log`）

[测试程序](../tests/qa_orientation.py)只在空闲桌面操作，读取活动叠加页的固定标题和上下边缘透明通道，比较正常、上下、左右、双轴四种方向，只输出差异计数和透明度。没有抓取用户应用画面。测试覆盖硬件缓冲区，液晶面板肉眼效果需在实机观察。主视频层的 NV12 多平面读取接口在此内核返回 EINVAL，方向依据为设备配置、SDK 和用户观察。

桌面和设置子页面回归通过 633 次显示检查，硬件图层翻页 261 次，收起后仍处在原页面，结束时回到桌面。ARM 端的窗口集成 5 项和面板逻辑 14 项均通过。发现的两个开机前损坏占用文件已隔离在板端项目的 `qa30/stale-before-boot/`，没有改动用户选择的本地陪伴模式。测试结束后已检查新的镜头占用记录与当前进程匹配。

## 复测和回退

下列命令在板端项目目录执行。复测会在空闲时模拟手势。回退检查只读。实际回退会重启桌面服务。

```sh
cd /root/pinea-v022-session/desk
python3 -IBu tools/publish_overlay.py --check
python3 -IBu tests/qa_orientation.py --idle
python3 -IBu tests/qa_resume.py --idle home settings
python3 -IBu tools/publish_overlay.py --check-restore shade30-1trwq05_
```

仅需撤销此次修复时，在同一目录运行 `python3 -IBu tools/publish_overlay.py --idle-restore shade30-1trwq05_`。恢复后旧版方向问题也会回归。电脑侧原库和快照清单位于 `build/system30/before/`，新库及配对源码位于 `build/system30/current/`。板上 29 版构建目录保持原状，30 版使用 `qa30/native/` 内的独立构建，复用 `native/build_display.sh`、`tests/window_manager_flow.py` 和 `tools/planes.c`。
