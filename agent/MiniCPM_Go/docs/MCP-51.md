# MiniCPM Go 的本机 MCP 与 Cordis 工具

本文记录 51 版本机通道。52 版另有[默认停用的远程 MCP 和离线 npm 打包器](MCP-52.md)，独立于本机 Cordis 的无网络隔离进程。

在普通聊天页输入「列出可用的 MCP 插件工具」，或直接发「请使用 MCP 插件把 3723000 毫秒换算为可读时长，再使用测量摘要插件统计 12、16、20 的平均值」。模型可根据其他工具的回执选择参数。验收时检查任务详情中的实际工具名和输出，不能只看模型总结。

| 工具 | 输入 | 本地输出 |
|---|---|---|
| `mcp_list` | 空对象 | 当前可用工具和说明 |
| `mcp_duration` | `{"milliseconds":3723000}` | 1h 2m 3s |
| `mcp_measure` | `{"text":"12#16#20"}` | 三条读数，最小值 12、最大值 20、平均值 16.00 |

## 代码路径

[原生客户端](../native/agent/tools/mcp.hpp)按当前会话和[许可表](../native/agent/mcp51/registry.json)筛选工具。明确提到 MCP、Cordis 或插件时可以发现本会话已授权的工具。一般目标只匹配许可表的相关词。例如「毫秒」可以提供时长换算。匹配只决定提供哪些工具，实际调用和入参由模型选择。工具名称前加 `mcp_`，避免与本机操作重名。列目录的 `mcp_list` 在客户端发起真实的 `tools/list`。调用前复读授权和工具定义，二者发生变化即停止。

[服务端](../native/agent/mcp51/server.mjs)运行于已有的[原生隔离器](../native/node_guard.c)。每个连接用独立进程启动 Node 和 Cordis。真实 `ToolsService` 收集已许可插件通过 `ctx.tools.register` 注册的工具，验证参数、执行授权与输出结构。时长换算调用 [Cordis 依赖注入示例](../examples/duration/lib/index.js)，使用随包的 pretty-ms 和 parse-ms。测量统计来自[另一份插件包](../examples/measure.node.json)。Node 空闲时不常驻。

协议对照 MCP 2025-11-25 的[初始化](https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle)、[工具列表和调用](https://modelcontextprotocol.io/specification/2025-11-25/server/tools)及[标准输入输出传输](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports)。服务端从 stdin 读取 UTF-8 JSON-RPC 行，回执写入 stdout。板上 systemd 将二者接到私有 Unix 套接字 `/run/minicpm-mcp.sock`。客户端发起 `initialize`，核对协议版本、服务名和工具能力，接着发 `notifications/initialized`、`tools/list` 及必要的 `tools/call`。无效请求返回协议错误，插件参数或运行错误由 `isError` 返回。客户端不把这类结果计成成功。

## 权限与限制

- 仅开放经管理员核对、无副作用的本机计算工具。插件不读取当前会话、密钥、工作区、麦克风、相机或外网。工具参数和结果可能作为普通 Agent 上下文发给 MAP，请勿输入隐私内容。
- `sessions` 为会话编号字符串数组，`["*"]` 表示所有会话均可使用这两个公共计算工具。该筛选由原生客户端执行。套接字访问限制在 root 和 minicpm-go 组。插件进程在专用隔离根中降权到 UID/GID 65534，无额外用户组，禁用 JIT 和原生扩展。没有新的常驻 Python 服务。
- 一次连接最多 24 帧，输入单帧 12 KiB，总量 64 KiB，单条文本结果最多 5,500 字节。插件进程由 3 秒 CPU、6 秒闹钟和系统服务超时共同限制。最多 16 个工具，工具目录只有一页。服务退出后下次请求重新初始化。
- 仅实现受限的本机文本工具子集。未加入任意远程 MCP URL、HTTP、OAuth、采样、资源与提示库、自由启动命令、任意 npm 安装脚本或第三方插件的自动授权。原有 [Node 插件界面](NODE.md)的用户导入、手动启用与模型调用许可分别管理。界面导入包不会自动进入模型工具目录。

## 安装、更新与恢复

[完整部署](../tools/deploy.py)包含服务端、白名单、安装器、测量示例与测试。已安装的 Node、node-guard 和应用内 node_bundle.zip 必须可用。安装器会检查固定版本的依赖包摘要、授权包摘要、文件路径、包名和入口，仅展开离线文件。热路径只有 C++、Node 与现成的系统服务。以下命令在板端上传后的项目根目录运行。仅部署和离线测试使用 Python。

```sh
python3 -IB native/agent/mcp51/setup.py --sync
systemctl is-active minicpm-mcp.socket
runuser -u minicpm-go -- python3 -IB - < tests/test_mcp_local.py
```

首次同步会创建 `/opt/pineacam/mcp51`、`minicpm-mcp.socket` 和 `minicpm-mcp@.service`。已有安装与配置一致时保留。管理员已经修改许可或停用服务后，常规同步不会静默覆盖许可或重新启用。

增加只读 Cordis 工具时，先在电脑审核 `pineacam.node.v1` 或 `pineacam.node.v2` 包和全部依赖，将包放入 `examples/`。在许可表的 `packages` 加入包名、`archive` 文件名、`sha256` 及每个已注册工具的 `name`、`description` 和 `keywords`。核对后同步开发树中的包与设置文件，再执行 `--upgrade`。仅默认的 duration 包来自原应用的固定归档。自定义包另需加入完整部署清单。不可把需要相机、网络、用户文件、系统命令或隐式副作用的插件列入许可。

[安装器](../native/agent/mcp51/setup.py)通过目录交换保留上一版。更新和回退需要文件系统支持 `renameat2`。已有旧备份会另存，不自动清理。建议在任务空闲时执行并重新检查工具列表。

```sh
# 安装已审核的新版本
python3 -IB native/agent/mcp51/setup.py --upgrade
# 需要回退时交换当前版本和最近备份
python3 -IB native/agent/mcp51/setup.py --restore
# 停用或重新启用
python3 -IB native/agent/mcp51/setup.py --disable
python3 -IB native/agent/mcp51/setup.py --enable
```

## 回归

- [协议测试](../tests/test_mcp_local.py)在 Windows 使用本机 Node 运行固定的两个插件，覆盖能力协商、有效调用、类型拒绝、初始化顺序、未知工具、无效帧、大小限制和错误后恢复。电脑执行 `python -IB tests/test_mcp_local.py`。ARM64 Linux 上同一测试由 minicpm-go 服务账户访问真实套接字。
- [原生客户端测试](../tests/mcp.cpp)在板端执行以下命令，使用服务账户检查发现、拒绝未知工具、输出核验和多插件任务是否已得到回执。无需调用模型。

```sh
g++ -std=c++17 tests/mcp.cpp -lcjson -lsqlite3 -o /tmp/test-mcp51
runuser -u minicpm-go -- /tmp/test-mcp51
```

电脑上的四组协议测试和三组部署测试已通过。部署测试使用临时目录，分别检查包摘要和路径约束、管理员策略保留、升级失败与回退。目录交换由测试替身模拟，尚未在真机上切换已部署的插件目录。ARM64 跳过这三组电脑测试。

这些检查不能替代自然语言模型任务、第三方服务器兼容性、重启和整机长期负载测试。
