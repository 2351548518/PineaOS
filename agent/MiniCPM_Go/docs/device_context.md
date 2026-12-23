# MiniCPM Go 设备上下文和任务验收

## 当前实现怎样发现应用

MiniCPM Go 以桌面登记表 `/maixapp/apps/app.info` 和实际入口为准。启动任务、恢复任务、生成模型请求、打开应用前都会重新读取。服务的 `apps` 列表和前台确认也使用相同的读取器。首次提问就能取得当前目录，空闲时不扫描，没有常驻监听线程。

- [注册表读取器](../native/agent/context/app_registry.hpp) 按桌面的规则选择 `name[zh]`、`name[zh-cn]`、`name` 和 ID。入口须为本目录的普通文件，遵循登记的 `exec`。应用自己的符号链接不会被跟随。系统 SDK 的版本切换只接受受保护目录下由 root 管理的同级链接。
- [内置别名](../native/agent/context/app_profiles.hpp) 兼容包名与页名不同的应用。[板型资料](../native/agent/context/board_catalog.hpp) 提供这个型号的硬件规格和已核对的应用用途。它们不决定安装数量。会话中会重新检查可见的驱动节点。当前窗口来自本次任务的窗口回执，不读取其他应用的屏幕。
- [环境投影](../native/agent/context/environment.hpp) 将新增或改名应用的 ID、经过筛选的公开名称以及新应用的简短简介作为不可信数据放在临时模型请求中。补充条目总预算为 4 KiB，优先展开用户明确点名的应用。不会附加安装路径、作者、图标、密钥和执行命令。发到 MAP 的环境信息不写回对话历史。设备登记表无法读取时不沿用旧清单。
- [窗口绑定](../native/agent/tools/screen.hpp) 对同名目标要求使用唯一 ID。解析前置操作和条件分支时共用同一份清单。开窗前复核入口文件、SDK 库和当前名称。窗口断点和应用确认记录绑定原目标，安装变更会使相应的旧授权失效。受控窗口候选要求支持的协议 ID 和未禁用的 SDK 库。最终能否启动由 PineaDesk 校验应用身份和窗口授权。仅登记的应用可被介绍，不能凭程序自报的能力自动操作。对于符合条件的自装应用，也可在「AI 操作」中单独审阅目标和上传范围。
- 参考 dsh-Go 的 `phone/SystemActions.kt` 中的 `apps()` 以及 `phone_operator_bridge.dart` 和 `phone_operator_prelaunch.dart`。Android 从 Launcher 查询可启动项并短时缓存。板端在实际请求边界读取，交接前再查一次，避免安装变更后继续使用旧目标。

### 离线复测

在本模块按 [ARM64 测试环境](../tools/offline/README.md) 配置工具链，设置 `APPS70=1` 后编译和运行 `environment discovery window_handoff`。模拟目录含 SDK 版本链接，覆盖安装变更、异常入口、同名歧义、确认失效、断点恢复和窗口交接。独立的 `environment --live` 仅输出汇总，`environment --timing` 测量 40 次完整读取与模型上下文拼接，不发送请求。

## 两个版本的边界

- 70 已在松果 CAM 上运行。更新范围是按任务启动的原生 go-agent，安装时用旧二进制备份、哈希和空闲检查保护，未更新桌面、数据库结构或开机配置。发布前后由实际恢复代码校验等待回答的断点，并逐项比对任务与历史步骤摘要。没有替用户回复或取消任务。
- 70b 是开发板断开后在电脑改进的 ARM64 候选版。离线运行的是同架构代码和合成注册表。下文真机成绩只代表 70。没有用离线结果改写在线成绩。

## 为什么会答错

旧版主要把应用名用于筛选工具。早期意图判定可以直接回复，此时模型没有统一的本机目录。切换到问答、窗口操作和单独总结等角色时，替换系统消息又可能丢失上下文。首页的已选值还会被误当作列表内容。旧模型曾在无关的临时终端和技能中寻找应用，对界面中的列表题也出现过答对目标却没检查条件的情况。

## 参考与实现

- [dsh-Go 应用预选](../../../../reference/dsh-Go/app/lib/phone/operator/phone_operator_prelaunch.dart) 使用完整的应用清单，再判定用户是否授权启动。[操作循环](../../../../reference/dsh-Go/app/lib/phone/operator/phone_operator_loop.dart) 区分执行回执和未确认的操作。这里抽出 [应用与硬件资料](../native/agent/context/board_catalog.hpp)、[环境读取](../native/agent/context/environment.hpp)、[功能描述选择](../native/agent/context/discovery.hpp) 和 [目标识别](../native/agent/planning/operands.hpp)。
- [DeepSeek Harness 环境装配](../../../../reference/deepseek-harness/packages/context/working-directory-context/src/index.ts) 在其他监听器之后校验必要上下文。[Codex 上下文管理](https://github.com/openai/codex/blob/main/codex-rs/core/src/context_manager/history.rs) 也将模型输入和留存记录分开处理。这里在 [规划](../native/agent/planning/objective.hpp)、[直接对话](../native/agent/models/model.hpp)、[任务循环](../native/agent/runtime/session.hpp) 的临时请求中加入本机信息。70b 将最后一次投影放在角色替换之后，覆盖结果核验和空回答重试。操作时只携带设备规格和目标应用，避免重复发送整份目录。
- 历史版本 70 和 70b 每个工作进程读取一次桌面注册表和入口。测试机当时有 52 个已知应用，含 MiniCPM Go 本身。旧版对未知条目只计数。当前行为见本文开头。
- 只有描述用途的明确单应用浏览请求，才由模型从当次实际可用的 10 个低风险首页中选择。首次选择后缩到一个目标。相机、相册、串流、USB 等不靠推断启动。点名访问仍受应用权限和前台协议约束。70b 记录原授权范围，恢复与当前可用目录求交集。旧任务不自动获得新增的浏览或菜单权限。
- [工具回执](../native/agent/verification/receipts.hpp) 和 [窗口记录](../native/agent/verification/window_report.hpp) 分开记录访问次序、点击前后、实际按下的标签、出现的控件和正倒序选项。缺失回执不能靠措辞填补。70b 的 [条件判断](../native/agent/verification/list_condition.hpp) 对单一前置菜单的顺序、名称、否定和数量进行核验。只有后继版本的完整、无重复且单选状态明确的列表才能用于判断。存在复合条件、指代歧义、标签缺失或序数越界时保留未核实状态，不擅自走另一条路径。没有为应用或测试题指定下一步动作。

## 同一批题的真机对照

测试前冻结 [14 题验收器](../tests/holdout_environment.py)，SHA-256 为 `8e042a7e76418753cbda37e8fed7c8c422c57ae50678a0b2c3139c120449043a`。各版每题计一次。旧版第 8 题意外使用非预期工具而被监督器中止，保留失败记录，从下一题继续。使用独立会话、合成要求和公开控件。不开镜头和麦克风，未上传私人内容或页面截图。只有前台、顺序、控件变化、要求的返回和答案格式均满足对应题目才通过。

| 项目 | 更新前 | 真机 70 |
|---|---:|---:|
| 本机资料问答 | 0/7 | 7/7 |
| 需要操作或追问 | 3/7 | 5/7 |
| 严格通过 | 3/14 | 12/14 |
| 标为完成却未通过 | 9 | 1 |
| MAP 请求数 | 51 | 44 |
| 单题耗时中位数 | 19.99 秒 | 9.14 秒 |

改善的题号为 1 至 8 和 13。10、12、14 均保持通过。耗时含模型、网络、工具执行和失败等待，单次结果不能作为 CPU 优化或一般成功率的结论。

- 第 9 题通过用途间接要求进入应用，原路由没有提供合适的应用工具。70b 将功能描述和肯定导航语句分开识别，离线核对了候选范围、绑定与恢复。模型在真机上能否最终选对尚未测量。
- 第 11 题取首页默认值猜分支，未打开列表。70b 离线重放了没有列表、过期列表、变换顺序与选中项的情形。这两题已经是回归题，不再作为盲测题。
- 新的 [8 道独立迁移题](../tests/transfer_board.py) 已冻结并自检，尚未在线运行。两套验收器自检覆盖 26 个合成正例和 191 个错误变体。这里只计验收器自身检查。

## 复核与回退

在 `agent/MiniCPM_Go` 中可运行自检。第一条对照命令额外需要本地历史审计记录，公开仓库不含这些记录。原始审计记录只含用例编号、时长、工具计数、公开前台、状态和摘要。

```powershell
python -IB tests/compare_paired_batches.py build/env70/old.jsonl build/env70/new.jsonl
python -IB tests/holdout_environment.py --self-test
python -IB tests/transfer_board.py --self-test
```

[原生测试入口](../tests/run_native.sh) 包含 23 组测试。Windows 交叉编译和断网虚拟机位于 [离线目录](../tools/offline/README.md)。使用合成的 52 项目录、普通用户、内存盘及 ARM64 ELF，无网卡和真实传感器。独立验证候选程序动态装载及无任务时拒绝启动。测试通过不代表所有应用所有业务、重启后的驱动或模型网络链路均已验证。

板端原版备份 `build/env70/before70.zip`（仅原工作区） 只含旧程序和替换计划。SHA-256 为 `5902ed662f99b9e6f144610fb73783ba1e1d89b1150f08731fcf3e64086fce85`。板端原有 QA 目录 `/root/pinea-v022-session/desk/qa48/mgo/build/env70` 保留相同备份。仅当安装版本和备份计划匹配且空闲时，原有发布脚本支持 `python3 -IB release70.py verify` 和 `python3 -IB release70.py restore`。70b 需要单独的版本校验和替换前备份，不能将它当成已安装的 70。
