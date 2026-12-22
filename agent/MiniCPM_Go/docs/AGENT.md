# MiniCPM Go 的记忆、技能和工具

从聊天页向左滑，或者点击顶栏工具按钮。**记忆**、**Agent 技能** 和旧版的 **任务模板** 有各自的入口。前两个也能从文字输入框打开。

| [记忆](../../../desktop/PineaDesk/docs/system47/memory.png) | [Agent 技能](../../../desktop/PineaDesk/docs/system47/skills.png) |
| --- | --- |
| ![本地记忆管理](../../../desktop/PineaDesk/docs/system47/memory.png) | ![技能管理](../../../desktop/PineaDesk/docs/system47/skills.png) |

## 记忆

`记住：回答请先说结论` 在本机新增一条偏好。用 `查看记忆` 获取编号，再输入 `允许模型使用第 1 条记忆`。共享后，后续文字任务和新建语音会话可以使用。`取消共享第 1 条记忆`、`忘记第 1 条记忆` 和 `关闭记忆` 分别用于收回共享、删除一条和关闭该会话的记忆。已发出的请求无法撤回，结束已建立的语音会话后重开才能更新其上下文。

- `/memory` 打开本地管理页。语音普通笔记和聊天历史另行保存，不自动当作偏好。管理本地记忆请用文字输入栏，实时语音本身会发送给语音服务。
- 从当前会话工作区显式导入 `CLAUDE.md`、`AGENTS.md` 或 `MEMORY.md`。例如 `导入 CLAUDE.md`。只取正文，拆段去重，每段最多 160 字，每会话最多 32 条。文件上限 200 行和 24000 字节，容量不足时整次拒绝。不会自动展开 `@文件`，不会递归扫电脑目录。原文件仍在工作区。
- UI 在 `/var/lib/minicpm-go-ui/` 下按会话分别维护 `memory-<sid>.sqlite` 与 `skills-<sid>.sqlite`。当前已共享的内容以只读快照提供给服务，位于 `/var/lib/minicpm-go/`，私有数据库不由后台进程打开。最近 8 条已共享偏好随文本或语音上下文提供，`go_memory` 支持列出和按编号读取。服务不能用此工具新增、修改或删除记忆。
- 参考 [Claude Code 记忆说明](https://code.claude.com/docs/en/memory)。这里提供显式导入和会话偏好，不包含原项目的全套层级合并、自动写回与规则作用域。

## 技能目录和调用

每个技能使用一个目录，名称与元数据里的 `name` 一致。电脑端开发的内置包放在项目根目录 [skills](../skills/)。板端内置包由安装器发布到 `/opt/pineacam/minicpm-go/skills/`。加载代码放在 [app/skills](../app/skills/)。三个内置名称受保护。

```text
skills/
  board-status/
    SKILL.md
    references/readings.md
  workspace/
    SKILL.md
    references/files.md
  screen/
    SKILL.md
    references/navigation.md
```

- 打开 `/skills`，输入 `列出技能` 或 `查看技能 screen`。`查看参考 screen` 先列出文档，再用 `查看参考 screen references/navigation.md` 阅读内容。参考文件只供本机查看，不自动交给模型。
- `/board-status` 可查设备状态，`/workspace 查找周报` 可以请求查找资料，`/screen 怎么查看亮度` 可以查询操作说明。手动调用经一次性文件传给 MiniCPM5-2B，最多等待 180 秒。任务中只允许状态、已授权的记忆与技能、工作区只读工具。正文不写入用户提问记录，命令、参数与模型回答仍可出现在历史里。
- 普通会话中模型可以调用 `go_skill`，先 `list` 读取描述，再 `load` 指定名称，返回 `next_offset` 时继续分页。手动调用与自动读取独立控制。`disable-model-invocation: true` 只允许手动，`user-invocable: false` 隐藏手动调用，两者同时限制则不启用。
- 开启、禁用、删除、查看这些管理命令走本地 UI。普通模型工具不可在后台自行安装、启用技能或给技能增加权限。`启用技能 review` 会冻结当前正文和调用限制。外部文件编辑后需要重新启用才更新。`删除技能 review` 删除目录技能的会话快照，保留包源文件。`关闭技能` 暂停包括内置技能在内的读取。
- 光有技能说明不能给模型新增 Android、桌面浏览器、Node 或 shell 能力。工具由 [schema.py](../app/runtime/tools/schema.py) 声明，[harness.py](../app/runtime/harness.py) 核对会话、权限和本轮请求。自定义操作需接入对应的板端适配器。

## 导入第三方技能

1. 单文档可将带 `name` 的 `SKILL.md` 放到当前工作区，输入 `导入 SKILL.md`。完整目录则可用 MobaXterm 把包放到 `/var/lib/minicpm-go-ui/skills/<name>/`。在同一根目录下还会发现 `.claude/skills/`、`.agents/skills/`。仅限特定会话时，在这些相对路径前加 `projects/<sid>/`。同名时会话优先，其次按 `skills`、`.claude/skills`、`.agents/skills` 的顺序。
2. 也可以将 ZIP 放到 `/var/lib/minicpm-go-ui/inbox/`，输入 `导入技能 check-space.zip`。若目录尚不存在，请用仅 root 可访问的权限创建。ZIP 只包含一个包，支持 `SKILL.md` 和 `references/` 下最多 24 份文本，单文件不超过 64 KiB，压缩前后总量均不超过 512 KiB。拒绝符号链接、路径穿越、脚本和二进制附件。
3. 导入不会自动启用。可用 `查看技能 check-space` 审阅，再用 `启用技能 check-space` 和 `/check-space 512`。每会话可保存 10 个自定义技能。默认情况下，启用即可允许模型按需读取。只有信任的内容才应启用。凭据检测仅为辅助，不保证发现全部敏感信息。
4. 在 Windows 项目根目录执行下列命令可打包[只允许手动使用的示例](../examples/skills/check-space/SKILL.md)。输出文件需使用未占用的名称。打包器会在临时目录演练导入和启用。

```powershell
python -B tools/pack_skill.py examples/skills/check-space build/my-check-space.zip
python -B tools/layout.py run tests/qa46_compat.py
```

解析器支持 UTF-8、常见 YAML 标量、折行描述、`argument-hint`、`$ARGUMENTS`、`$ARGUMENTS[N]` 和 `$N`。不会执行内嵌命令、hooks、动态脚本或 `allowed-tools` 授权声明。兼容范围对照 [Agent Skills 格式](https://agentskills.io/specification) 与 [Claude Code 技能说明](https://code.claude.com/docs/en/skills)。本地实测的统计数据见[兼容报告](compatibility47.json)。

