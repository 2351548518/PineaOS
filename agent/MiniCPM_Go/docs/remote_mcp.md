# MiniCPM Go 52 · 远程 MCP 与离线 npm 工具

**远程 MCP 默认停用。** 现有 [本机 Cordis 插件](local_mcp.md) 仍在原隔离进程内执行，不能联网。新增加的远程传输进程单独按需启动，只能读取管理员配置的目标和凭证，不加载第三方 JS。模型没有指定网址、修改授权参数或添加请求头的接口。

## 与参考源码的关系

| 参考位置 | 板端实现与取舍 |
|---|---|
| dsh-Go [服务器草稿](../../../../reference/dsh-Go/packages/dsh_client/lib/src/mcp_server_draft.dart#L48) 和 [配置导入](../../../../reference/dsh-Go/packages/dsh_client/lib/src/mcp_import.dart#L74) | 区分本机 stdio 与远程 Streamable HTTP。服务器、可用会话和工具清单由管理员定义。没有照搬任意命令行启动、配置导入或完整 OAuth 界面。 |
| 上游 [transport.ts](../../../../reference/deepseek-harness/packages/mcp/mcp-client/src/transport.ts#L33)、[credentials.ts](../../../../reference/deepseek-harness/packages/mcp/mcp-client/src/credentials.ts#L59) | 不继承聊天环境的凭证。可选 Bearer 来自该服务自己的文件。没有自动续期。 |
| 上游 [工具同步](../../../../reference/deepseek-harness/packages/mcp/mcp-client/src/tools.ts#L1)、[服务代次](../../../../reference/deepseek-harness/packages/mcp/mcp-client/src/connection.ts#L372)、[目录刷新](../../../../reference/deepseek-harness/packages/mcp/mcp-client/src/connection.ts#L415) | 原始工具名独立保存。每次授权时发现工具，再次执行前重新握手和校验目录。结构变化或授权撤销即中止。使用短连接，省去常驻客户端和心跳的开销。 |
| dsh-Go [锁定的 npm 运行时](../../../../reference/dsh-Go/runtime/lib/rtbuild.py#L245) | 在电脑按审核过的完整性值离线解包。现有 Node、Cordis 及 DSH 工具注册表继续复用。没有在板端运行 npm 安装过程。 |

## 两层授权

管理员先允许一个具体服务及只读工具。普通聊天中，本轮原话还要明确授权。例如使用已配置的 `depot` 别名。

```text
授权远程 MCP depot 列出工具
授权远程 MCP depot {"sku":"A12"} 查询这件商品的库存，并根据数量判断是否缺货。
```

第一种只读目录，第二种允许模型从能接受已给字段的工具里选择一个。授权对象采用单行 JSON，最多 10 个顶层字段，类型限字符串、数字、布尔值。不要输入密钥或个人资料。传给远端工具的参数仅有该对象。服务别名、sid、对话、其他工具结果、屏幕和文件不拼进参数。普通 Agent 仍可能将问题和返回的工具文本发给个人 MAP 账号完成推理。没有匹配的许可就不调用远程工具。

授权关键词需位于本条消息开头。仅提到「远程 MCP」不会启动连接。列目录、执行工具各会建立新的 HTTP 会话，重新验证协议和目录，再尽力释放远端会话。对方服务会看见请求方网络地址、协议版本、客户名称、所调用的原始工具名及明确授权的参数。管理员应只选择可验证为只读的服务，远端的只读标注不能证明服务端内部行为。

[原生客户端](../native/agent/tools/mcp.hpp)用 `mcp_remote_` 前缀注册工具。工具在模型侧无参数，模型不能把之前看见的内容替换进参数。目录和参数通过本机私有套接字交给 [HTTP 传输进程](../native/agent/mcp/remote.mjs)。对端的自由描述不会写进模型的工具说明。页面改动、会话策略、服务密钥、字段或输入参数变化都会导致工具调用前的校验失败。工具失败或超时不会自动重试。

## 配置和恢复

[安装脚本](../tools/install_mcp.py)的 `--sync` 首次创建根目录 `/opt/pineacam/mcp52`、传输程序、[停用策略](../native/agent/mcp/remote-policy.json)及 systemd 单元。以后的同步保留管理员设置，脚本内容改变前复制上一版。同步不会启用服务、创建运行账户或对外发送请求。

下面是配置结构示例。域名和 IP 仅供说明，没有真实服务，不会随版本启用。实际使用须由管理员审核供应商、数据处理范围、域名证书、固定 IPv4、具体会话编号和工具名。策略文件为 `/opt/pineacam/mcp52/remote-policy.json`。

```json
{
  "enabled": true,
  "servers": {
    "depot": {
      "enabled": true,
      "sessions": ["3"],
      "url": "https://depot.example.invalid/mcp",
      "ip": "192.0.2.20",
      "bearer": false,
      "tools": {
        "inventory": {
          "name": "stock.check",
          "readOnly": true,
          "description": "查询指定商品的库存",
          "fields": {"sku": "string"}
        }
      }
    }
  }
}
```

- 只接受 HTTPS 与证书主机名校验，连接到配置中的固定 IPv4。禁止重定向、URL 查询参数、URL 内凭证、额外头部、模型指定端点和继承代理。单元测试专用例外只接受显式 `loopback:true` 且地址与主机均为 `127.0.0.1` 的无凭证明文服务。
- 独立 Bearer 可选。配置 `bearer:true` 时，由管理员预置同目录 `secret.depot`，属主为 root，权限 0600。密钥不放在 URL、聊天记录、命令参数或项目仓库中。不要复用 MAP 密钥。打开后的运行账户为 `minicpm-remote`，读取许可文件仅限 root 和这个专用组。
- 配置完成且决定启用时在部署目录使用 `python3 -IB tools/install_mcp.py --enable`。停用使用 `--disable`，如需要回退传输程序用 `--restore`，恢复会先停止套接字。立即撤销许可时应同时从策略移除相应服务或会话，已经送出的请求无法撤回。
- MCP 支持版本 2025-11-25、2025-06-18、2025-03-26，支持初始化、通知、JSON 与 SSE、分页、会话头和主动结束会话。每个服务最多 8 个授权工具，最多取 4 页，每页 128 项。接收最多 128 KiB，回执文本最多 4,600 字节。一次本地传输有约 9 秒总时限。暂不支持 OAuth、反向请求、长期订阅、资源、图片、服务器提示词和写操作。
- C++ 端会把同一任务内的工具结果交给原生循环。只有实际回执能证明完成，连通性、模拟测试或列目录成功都不能证明实际调用成功。

## 离线 npm 兼容

[电脑端打包器](../tools/mcp_bundle.py)支持经审核的 npm `.tgz`、作用域包、条件 `exports`、ESM、CommonJS、模块入口及包锁 2/3。完整性值需来自已审核的发布记录。工具不会执行生命周期脚本或访问网络，依赖必须已存在于本地缓存。对缺少固定摘要、未知原生扩展、符号链接、目录穿越、无效入口等情况直接拒绝。插件需要实际注册 Cordis/DSH 工具，普通 npm 库不会自动获得可调用接口。

```powershell
python -IB tools/mcp_bundle.py demo.tgz examples/demo.node.json --name "@example/demo" --version 1.0.0 --integrity "sha512-从已核验来源填写" --lock package-lock.json --cache build/npm
```

新包会给出摘要和待填写的工具许可。核准后依照 [本地安装与回退](local_mcp.md) 更新注册表。小包兼容原来 v1、v2 存档。大包专用 `pineacam.mcp.v3` 最多压缩 256 KiB，展开 1 MiB，依赖另限 512 KiB。v3 仅用于管理员审核的工具目录，界面内导入限制保持不变。

## 验证

[回环测试](../tests/test_mcp_remote.py)使用一台只绑定电脑 `127.0.0.1` 的本机模拟服务。6 组测试验证 JSON、SSE、分页、会话头和清理、禁用或会话不符时不发请求、参数变化、撤权、目录漂移、重复游标、异常 ID、禁止跳转和失败不重试。[打包测试](../tests/test_mcp_bundle.py)覆盖 4 组离线包和实际 Cordis 执行。样例为程序生成的测试插件和项目内已核验的 duration 包，未下载或执行未知来源代码。另运行 [51 版协议和部署回归](../tests/test_mcp_local.py)。

```powershell
python -IB tests/test_mcp_remote.py
python -IB tests/test_mcp_bundle.py
python -IB tests/test_mcp_local.py
```

测试不使用用户凭据或外部服务。真实远程 HTTPS、证书运维、授权凭证与第三方服务器仍需部署者在具体环境中核验。
