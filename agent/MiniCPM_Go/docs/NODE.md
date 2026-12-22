# 在松果 CAM 上运行 dsh-Go 的 Node 插件

打开 **MiniCPM Go → 全部功能 → 扩展中心 → 进阶工具 → 代码插件**，点顶部的 **Node.js · dsh-Go**。如果顶部有挂断按钮，先结束通话。下图使用同一套 640 × 480 界面和演示数据，由电脑端 Node 实际运行内置插件后生成。

| 入口 | Node 插件列表 |
| --- | --- |
| ![代码插件](node-entry.png) | ![Node 插件](node-catalog.png) |

## 先试 Cordis 服务和离线 npm 依赖

选择「毫秒换算 → 加载插件并列出操作 → 将毫秒数转换为可读的时长」。输入 `3723000`，点「继续 → 确认执行」。结果中应有 `1h 2m 3s`。选择「选择后续操作 → 保存到工作区」，打开新建的 Markdown 文件即可检查结果。这项计算在本机完成，不需要模型或网络。输入 `1.5` 会由于参数要求整数而被拒绝。

| 加载前 | 换算结果 |
| --- | --- |
| ![服务和两个 npm 包](node-duration-entry.png) | ![时长结果](node-duration.png) |

[示例入口](../examples/duration/lib/index.js)通过真实的 Cordis `ctx.plugin` 创建子插件，用 `ctx.provide` 注册格式化服务，`ctx.inject` 等待格式化服务和工具注册表，之后调用 DSH 的 `defineTool` 和 `ctx.tools.register`。格式化服务使用 npm 的 pretty-ms 9.3.1，它会再加载 parse-ms 4.0.0。两个包的代码和许可证一起打包。可导入[离线包](../examples/duration.node.json)自行检查源码。

## 做一件可以检查结果的事

1. 选择「快捷助手 → 加载插件并列出操作 → 存进笔记」。
2. 输入“周五复查温度计，带备用电池”，点「继续 → 确认执行」。这时会看到生成的 Markdown 内容，磁盘尚未写入笔记。
3. 点「选择后续操作 → 保存到工作区」。系统会新建一个以 `Node-` 开头的 `.md` 文件。回到同一个会话的工作区，打开这个文件检查内容。
4. 要把提示词带回对话，可选「工具箱 → 加载插件并列出操作 → 选模板 → 确认执行 → 选择后续操作 → 代码评审」。确认后，选「选择后续操作 → 放入输入框」。检查文字后自行发送。已有未发送的草稿会保留。

| 工具箱的面板操作 | 快捷助手导出的笔记预览 |
| --- | --- |
| ![面板按钮](node-options.png) | ![笔记结果](node-note.png) |

## 给文件做内容核验

1. 选择「文件摘要 → 加载插件并列出操作 → 文件摘要」。勾选当前工作区内 1 至 4 个文本文件，点「核对」。
2. 检查文件名和字节数，点「确认读取并计算」。此前只列出文件信息，未读取正文。仅内置的 [files 原版示例](../../../../reference/dsh-Go/examples/plugins/dsh-go-example-files/lib/index.js) 接收这批文件的副本。导入同名插件不会获得读文件的权限。
3. 原插件通过一次性句柄读取 UTF-8 字节并返回 SHA-256。宿主用独立实现逐项复核文件名、长度和摘要，校验通过后可以另存为 Markdown。内容变化会导致摘要变化。文件大小相同也可能改变内容，结果以确认后读取的字节为准。
4. 只支持本会话已经存在、每个不超过 48,000 字节的文本文件。没有照片、任意目录或后台读取入口。进程运行期间隔离目录暂存本批输入，正常结束时清理。

| 工作区选择 | 复核结果 |
| --- | --- |
| ![选中文件](node-files.png) | ![摘要结果](node-digest.png) |

## 安装自己的插件

试用项目里的 [测量摘要](../examples/measure.node.json)。用电脑工作台「文件 → 新文件」把完整 JSON 存到目标会话，文件名为 `measure.node.json`。在板子上的「Node.js 插件」点「导入 Node 包」，选文件，检查名称、SHA-256、清单和源码，再点「安装并保持关闭」。手动「启用 → 加载插件并列出操作 → measure」，输入 `12#16#20`，确认后应显示 3 个样本和平均值 16.00。可将摘要保存到工作区。每个会话最多安装 16 个包，其他会话不会自动启用。

已有的 dsh-Go JavaScript 插件可以从项目根目录打包。下面用原项目的工具箱示范。脚本只读取源码和清单，不执行安装脚本，不下载 npm 依赖，输出文件需是新文件名。

```powershell
python -I -B tools/node_pack.py ../../reference/dsh-Go/examples/plugins/dsh-go-example-toolbox toolbox.node.json
```

一个包是 UTF-8 JSON 对象，`format` 为 `pineacam.node.v1`，`files` 将相对文件名映射到文本。必须有 `package.json`、有效包名和已有入口。入口取 `main`，默认 `index.js`。允许 js、mjs、cjs、json、LICENSE 与 cordis.patch.yml，最多 32 个文件，整个包上限 48,000 字节。导出保留包内容，重新导入须重新启用。摘要仅用于核对内容，请另行确认来源。

## 打包依赖 npm 的插件

先在开发机上准备好插件目录和已审核的 `package-lock.json`，支持 lockfileVersion 2 或 3。打包器只处理生产依赖树，支持同一依赖在不同层级的不同版本。下面第一条命令允许按需下载缺失的依赖，第二条命令只用缓存。输出文件名请选未使用的名称。

```powershell
python -I -B tools/node_pack.py --fetch examples/duration demo-online.node.json
python -I -B tools/node_pack.py examples/duration demo-offline.node.json
```

- [离线打包器](../tools/node_npm.py)按名称、版本和锁文件的 SHA-512 校验 npm 归档。默认缓存是 `build/npm`。也可用 `--cache 目录` 指向预先准备的 tgz 归档。带 `--fetch` 才能从 registry.npmjs.org 获取缺失的版本。它不执行 npm、安装脚本、编译器或包内代码。
- 只适用于预编译的纯 JavaScript 源码。自动跟随 `dependencies`。依赖仅声明在 peerDependencies 或 optionalDependencies 时，请先在插件自身明确声明需要的依赖。模块别名、链接、原生扩展、安装时生成文件、WebAssembly 和非 JS/JSON 资源不在支持范围。打包前应审核锁文件并检查再分发条款。归档校验不保证插件可信。
- `pineacam.node.v2` 延用 v1 的主插件文件，npm 依赖作为压缩 JSON 文本单独保存。包含依赖的最终文件仍须小于等于 48,000 字节。依赖解压后上限 512 KiB，最多 24 个包、256 个文件。服务运行时的 `@deepseek-ai`、`@dsh-go` 和 `@standard-schema/spec` 保留给宿主。板端不执行安装脚本，导入前可以翻阅包含依赖的完整源码。
- 使用板上已提供的 Cordis、DSH 工具或 plugin-kit 时，插件可以将它们写在 peerDependencies。上游运行时版本参考 [dsh-Go 0.3.0-rc.2 依赖锁](../../../../reference/dsh-Go/runtime/locks/dsh-0.3.0-rc.2/package-lock.json)。

## 兼容范围

- [宿主](../app/addons/node/node_host.mjs)加载 `@deepseek-ai/cordis` 4.2.1 的真实 Context 和 `@deepseek-ai/dsh-tools` 0.3.0-rc.2 的 ToolsService。插件可以使用 `ctx.plugin`、`ctx.provide`、`ctx.inject`、`ctx.on`、`ctx.effect` 和 `ctx.tools.register`。调用时等待依赖注入、异步消息和插件就绪，结束时触发会话释放和 Fiber 清理。包的 `pineacam.config` 可提供配置值。需要本机没有的宿主服务时，插件可能无法激活。
- 使用 MIT [plugin-kit](../../../../reference/dsh-Go/sdk/plugin-kit/README.md) 的 `createTestHost` 实现 `ctx.dshGo` 的清单、面板、状态条、回合注记、动作、数据快照与延迟效果。参考了 [dsh-Go 桥接层](../../../../reference/dsh-Go/runtime/bridge/dsh-go-bridge/lib/index.js) 和 [插件示例](../../../../reference/dsh-Go/examples/plugins/README.md)。宿主只提供板端需要的本地服务，不提供完整 DSH Agent、RPC 或模型凭据。
- 附带原项目的 toolbox、quick、usage、album、styles、workbench、files 七个 MIT 示例。源码与许可证保存在 [本地运行包](../app/node_bundle.zip)。在本地有 dsh-Go 仓库和 npm 缓存时，运行 `python -I -B tools/node_pack.py --bundle` 可以重建，缺缓存时可在命令后追加 `--fetch`。
- 声明 `output.schema` 的工具走上游 `defineTool`、参数和输出校验。单参数工具可直接输入数值或字符串。多字段工具请填入 JSON 对象。为兼容 0.7，未声明输出结构的旧工具仍可执行，默认输入为 `{text: 输入文字}`，不进行上游类型校验。
- 机身界面将面板的标题、数值和列表转换为分页文字和可选操作。图集、样式和表单只展示可转换的部分，图像、完整表单联动和实时流不在本次实现范围。每次调用重新启动插件，模块全局状态在退出时清空。例如标记示例中的计数只在本次结果中可见。
- 上下文由本次手动输入提供，按清单的 `wants` 和操作位置传入。不会去读电脑剪贴板。只有内置「用量面板」单独获取当前会话最近匹配的用量记录，最多 80 条。板上记录只有总 token 数，兼容层将总量归入输入项，不能据此判断真实输入输出占比。
- translation 动作走原插件的提示词回退，检查后可在主聊天中用 MiniCPM 发送。插件本身不访问模型、网络、个人 Key、真实剪贴板或设备。写笔记动作暂存文本，必须在 UI 明确保存才会生成工作区文件。网络插件、原生二进制、任意 npm 生命周期脚本及 WebView 页面不支持。

### dsh-Go 十个原始示例的兼容表

| 原项目示例 | 已检查的能力 | 使用限制 |
| --- | --- | --- |
| toolbox | 字数统计、面板选模板、插入文字、会话标记 | 标记随进程结束清空 |
| quick | 静态总结提示、Markdown 转换、保存笔记 | 翻译走提示词回退，结果须手动插入或保存 |
| usage | 读取用量事件、数据订阅和状态条 | 仅当前会话的近期记录，非全局统计 |
| files | 选择文本文件、原插件摘要、独立复核 | 不支持选图 |
| styles、album、workbench | 面板数据、文字与部分按钮 | 无完整图集和交互表单 |
| weather | 电脑上用固定的离线响应验证真实工具执行与天气卡结构 | 板端插件无网，不能查询实时天气 |
| readaloud | 缺少音频能力时返回 unsupported | 不启用麦克风、播放、语音打断或字幕 |
| overlay | 原版服务端入口没有原生操作 | 依赖 WebView，不加载浏览器侧脚本 |

项目附带的[市场目录](../../../../reference/dsh-Go/market/plugins)快照含 113 条元数据，分布在工具 26、生产力 19、用量 15、记忆 12、模型 12、通信 9、媒体 8、搜索 6 和娱乐 6。不能从分类推断安装成功率。仅对两份上游市场测试归档做了静态校验，没有执行第三方代码。modlens 归档 3.27.2 对应目录 3.28.1，modsearch 归档 5.10.11 对应目录 5.10.17。两者都声明 Web 客户端、依赖 commander 和 undici、缺少原生 dshGo 贡献。未验证当前市场版能否运行。

在电脑项目根目录运行 `python -I -B -X utf8 tools/node_compat.py` 复查市场清单和三个未内置的上游示例。脚本按摘要限定原项目示例源码，天气使用进程内假数据，不联网、不运行浏览器脚本、不使用音频设备。

## 隔离和验证

[Python 控制器](../app/addons/node/node_plugins.py)按次创建隔离目录。包内文件始终写在 plugin 子目录，固定路径只放必要运行时与只读依赖。每轮结束清理临时目录。[原生启动器](../native/node_guard.c)以 chroot 改变根目录，清空附加组，降到 UID/GID 65534，设置 no_new_privs、ARM64 seccomp 系统调用名单和资源上限。Node 关闭 JIT 与原生扩展。没有挂载真实 /proc、/dev、用户目录或设备凭据。若隔离初始化失败，调用中止。限制包括 3 秒 CPU、6 秒进程闹钟、96 MiB 数据段上限、18 MiB V8 老生代、常规请求 16,384 字节与输出 64,000 字节。手动选文件后的内置摘要回调请求另限 264,000 字节，包含 Base64 编码开销。数据段上限不等于进程总内存。

在项目根目录执行以下离线检查。Windows 使用本机 Node 运行仓库内固定示例和测试代码，跳过 ARM 专用隔离检查。ARM64 上只在本机已安装 node、node-guard 且能创建隔离目录时执行引擎测试。测试中的工作区是临时或内存替身，不写入用户记录。

```powershell
python -I -B tools/node_setup.py --verify-only
python -I -B -X utf8 tests/test_node_plugins.py -v
python -I -B -X utf8 tests/test_node_cordis.py -v
```

[准备运行时](../tools/node_setup.py)默认使用本地缓存，缺失时才从 Node 官方发布目录获取固定 Linux arm64 版本并核对 SHA-256。带 `--verify-only` 时不联网。
