# MiniCPM Go 源码目录与板端发布

电脑端按功能维护一份源码。板端应用、后台服务和 PineaDesk 继续使用原文件名与原路径，旧版哈希校验仍针对文件本身。目录迁移无需重启或连接开发板。

## 电脑端目录

| 目录 | 内容 |
| --- | --- |
| `app/` | `main.py` 仅供注册。包含 `app.yaml`、图标、资源与无界面业务适配 |
| `skills/<name>/` | 真实技能包。每包一份 `SKILL.md`，示例和补充文档放 `references/` |
| `app/skills/` | 目录发现、导入、手动调用、启用快照、指令分页和本地参考资料 |
| `app/memory/` | 当前会话的本地偏好、文档导入和显式共享 |
| `native/ui/` | 唯一的 Rust 前台。含路由、绘制、输入、语音控件、终端和本地游戏 |
| `app/ui/` | 编译时拼音字典和历史 PTY 后端库。无窗口或页面 |
| `tests/fixtures/legacy_ui/` | 旧测试专用样本，仅在开发机回归，不发布 |
| `app/runtime/` | 工具路由、权限、上下文调度与存储。`agents/` 负责团队调度，`tools/` 定义接口和工作区操作 |
| `app/voice/` | 实时会话、音频处理、参考音频和诊断 |
| `app/automation/` | 连续操作与回执。`screen/` 管理屏幕观察、手势与操作范围，`background/` 管理后台进程 |
| `app/companions/` | 宠物、素材、预览与本地视觉模型 |
| `app/ambient/` | 桌面陪伴的感知、人设、云端回复与语音 |
| `app/addons/` | 扩展与社区目录。`node/` 管理 Node.js 主机与插件包 |
| `native/crates/harness-core/` | Rust 状态机、协议校验和 ARM64 绑定测试 |
| `native/crates/dispatch/` | Rust 任务调度，包括工作进程、队列与超时策略 |
| `native/crates/agent-runtime/` | Rust 事件循环、本地 IPC 和 C++ 服务绑定，直接调用调度库 |
| `native/agent/runtime/` | C++ 会话、轮次执行、任务队列和重启恢复 |
| `native/agent/models/` 与 `native/agent/tools/` | 模型协议、传输和媒体处理。工具层负责前台应用、MCP、终端和窗口操作 |
| `native/agent/context/` | 板卡环境、应用目录、会话快照和检索词处理 |
| `native/agent/memory/` 与 `native/agent/skills/` | 记忆记录与相关性排序、技能包发现和分页加载 |
| `native/agent/planning/` 与 `native/agent/verification/` | 规划层提取约束与子目标，验证层核对工具回执、窗口变化和结果 |
| `native/agent/sandbox/` | 受限工作区、命令和脚本执行 |
| `worker.py`、`terminal_worker.py` | 系统服务启动的模型任务与终端工作进程入口 |

本模块的 [Cargo 工作区](../Cargo.toml) 包含前台、执行核心、调度和服务运行时。`go-runtime` 以静态库链接 `native/main.cpp`，`native/agent/main.cpp` 为独立工作进程入口。目录分层未变更板端协议。[离线验收说明](../tools/offline/README.md) 包含交叉编译和无网络虚拟机的命令。

仓库根目录的 `tools/build/models.py` 生成 `app/runtime/pinea_models.py` 和 `pinea_device.py`。完整安装会核验它们与共享来源一致，部署到板上应用目录及服务的 `app/` 目录。源码自检和导入测试可以在没有语音、宠物等私有资源的环境执行。完整发布、`check` 和 `flatten` 仍要求所有资源到位。

参照 dsh-Go 安卓侧的 `phone/skills`、`phone/background`、`phone/a11y`、`runtime` 和 `voice` 分工，板上手势适配使用 PineaSDK 和 Linux 输入设备。项目根目录的 `skills/` 单独发布到 `/opt/pineacam/minicpm-go/skills/`，界面与后台共用。`flatten` 只导出 `app`，完整部署由 `tools/deploy.py` 另行包含内置技能包。

`tools/layout.py` 内的 `GROUPS` 是文件清单。目录按功能分组，模块继续使用 `import harness` 等原有顶层名称。请勿在同一进程内混用 `import harness` 和 `import app.runtime.harness`，否则 Python 会加载两份模块状态。

## 一次性迁移与回退

在项目根目录运行。迁移前先留好工作区快照，并暂停正在生成资源的脚本。

```powershell
python -B tools/layout.py check
python -IBu tests/test_layout.py
python -B tools/layout.py migrate
python -B tools/layout.py check
```

`check` 检查登记文件、重复文件和 Python 语法。迁移只移动登记文件，移动前后逐项对比 SHA-256，不改文件内容。重复迁移无需复制。操作失败时尝试按原次序逆向恢复。需要恢复旧目录时使用 `python -B tools/layout.py migrate --undo`。回退会保留迁移后的代码修改、缓存和空目录。

如果断电造成两种目录混存，工具会拒绝继续。请用迁移前的快照核对每一份内容，将文件恢复到同一布局再运行检查。不要直接覆盖同名副本。

## 开发机运行与测试

```powershell
python -B tools/layout.py run tests/test_action_sequence.py -v
python -B tools/layout.py test -q tests/test_layout.py tests/test_action_sequence.py
python -B tools/layout.py test -q tests
```

`run` 接收相对项目根目录的脚本名。运行 `app` 中的脚本时，传入板端兼容名，如 `app/media_diag.py`。MiniCPM Go 的 `app/main.py` 仅用于桌面注册。启动应用时由 PineaDesk 直接执行校验过的 ARM64 程序。`test` 将其余参数传给当前 Python 环境的 pytest。路径注册只对当前进程有效，独立进程和 `python -I` 子进程不会继承。

电脑端其他脚本可在导入应用模块前显式注册路径。在 `tools/` 的脚本中使用以下写法。

```python
from pathlib import Path
from layout import activate, source_path

ROOT = Path(__file__).resolve().parents[1]
activate(ROOT)
import harness

schema = source_path(ROOT, "app/schema.py")
```

跨项目的脚本可将 MiniCPM Go 的 `tools` 目录加到导入路径后调用 `activate(GO_ROOT)`。依赖 `Path(...)/"app"/"xxx.py"` 的文件校验请调用 `source_path(GO_ROOT, "app/xxx.py")`。路径注册仅影响 Python 导入。

## 发布前验证

```powershell
python -B tools/layout.py flatten build/release-check/app
```

目标目录必须尚未创建，且位于源码 `app/` 之外。工具把清单内的源文件和资源导出到新建的暂存目录，全部校验通过后才发布。Windows 若持续拒绝重命名目录，会在全新的目标目录逐文件复制并重新校验，校验结束后才移除 .incomplete 标记。只使用命令成功返回且没有该标记的导出结果。导出目录可供需要平铺文件的旧工具和隔离子进程使用。修改源码后重新导出到新目录。不要编辑导出文件作为源码。

部署脚本应继续用原白名单限制上传文件。解析电脑端上传源文件时使用 `source_path(ROOT, file)`，远端路径仍用原始的 `stage + "/" + file`。部署前可先运行 `inventory(ROOT)` 检查整个源码树。板端 `tools/install.py` 从平铺暂存目录读取文件，分别安装到 `/maixapp/apps/minicpm_go` 和 `/opt/pineacam/minicpm-go/app`。本工具不会上传、安装、写密钥或重启服务。

新增模块时同步核对 `GROUPS`、`tools/deploy.py`、`tools/install.py`、`app/app.yaml` 和 `tools/remove.py` 各自的清单。后台独用模块可以只分发至服务目录。新资源应检查 Git 忽略规则，例如 `app/voice/voice.wav`。更新 PineaDesk 校验的脚本内容后，另按对应发布流程核对哈希。

## 同目录依赖与旧工具

| 使用点 | 电脑端资源位置或处理方式 |
| --- | --- |
| 旧版首帧资源 | `app/startup.png`，位置不变 |
| `native/ui/keys.rs`、`tools/pinyin.py` | `app/ui/chat/pinyin.txt` |
| `protocol.py` | `app/voice/voice.wav` |
| `extensions.py` | `app/addons/community.json` |
| `node_plugins.py`、`tools/node_pack.py` | `app/addons/node/node_bundle.zip` 与 `app/addons/node/node_host.mjs` |
| `buddy_cat.py`、`tools/bake_cat.py`、PineaDesk 的 `tools/pet_assets/bake.py` | `app/companions/buddy_cat.py` 与 `app/companions/buddy_cat.rgbz`，两者需一起更新 |
| `background.py` | 子进程依赖同目录的 `gesture_runner.py` 和 `background.py` |
| `duplex.py`、`observe.py`、`pet_local.py` | 运行时分别从模块旁加载 `libgoaudio.so`、`libobserve.so`、`libpreview.so`，在板端构建、安装 |
| `ambient_voice.py`、旧版感知发布脚本 | 依赖板端绝对路径或平铺的 `app/`，应在对应的板端暂存目录运行 |

生成脚本若仍写向旧路径，先将其输出改为上表所列的唯一来源。PineaDesk 的 `test_exclusive_pet.py` 使用分组清单核对手势模块的哈希和目标列表。板端生成的本机库、缓存和未登记的临时文件不会被 `flatten` 导出。
