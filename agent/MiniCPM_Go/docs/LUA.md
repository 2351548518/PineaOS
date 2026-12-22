# 本机 Lua 代码插件

从「扩展中心 → 进阶工具 → 代码插件」进入。内置「文本统计」「采样统计」「清理清单」可以直接输入文字。每次运行前都要在板上点「确认执行」。计算在设备上完成，不消耗 MAP 积分。

## 试用清单编号

1. 在电脑工作台选择板上同一会话，进入「文件 → 新文件」。把下面的内容粘贴到编辑区，文件名填 `format.plugin.json`，点「保存」。项目中也有一份[相同的示例文件](../examples/format.plugin.json)。
2. 在板上点「代码插件 → 导入 Lua 包」，选中该文件。翻页核对名称、说明、SHA-256 和源码，点「安装并保持关闭」。
3. 在「插件管理」点「启用 → 输入内容」。试着输入 `参考温度计#万用表#数据线`。切换键盘左下角到「123」可输入 `#`。点「继续」核对本次输入，再点「确认执行」。
4. 查看结果。点「保存到工作区」才会写出一份新的文本文件。「导出插件」另存插件包，文件名以 `.plugin.json` 结尾。移除插件会保留已导出的文件。

```json
{
  "format": "pineacam.lua.v1",
  "name": "清单编号",
  "description": "按 # 或换行拆分清单并逐项编号",
  "code": "local rows = {}\nfor line in input:gmatch('[^#\\r\\n]+') do\n  local item = line:match('^%s*(.-)%s*$')\n  if item ~= '' then\n    rows[#rows + 1] = string.format('%02d. %s', #rows + 1, item)\n  end\nend\nif #rows == 0 then return '没有条目' end\nreturn table.concat(rows, '\\n')"
}
```

预期结果为三行。

```text
01. 参考温度计
02. 万用表
03. 数据线
```

## v1 格式和兼容范围

包是 UTF-8 JSON 对象，文件不超过 11,000 字节，只允许以下四个字符串字段。字段名不可重复，值不能全是空白。名称和说明只接受可打印字符。

| 字段 | 要求 |
| --- | --- |
| `format` | 固定为 `pineacam.lua.v1` |
| `name` | 1 至 18 个字符 |
| `description` | 1 至 110 个字符 |
| `code` | Lua 5.3 文本源码，UTF-8 编码后最多 7,168 字节，允许换行和制表符 |

当前会话最多安装 32 个自定义插件。安装时保存预览中的源码副本，修改工作区文件不会更改已装版本。SHA-256 按四个字段排序后紧凑编码的 UTF-8 JSON 计算，字段顺序和外部缩进不影响结果。摘要用于核对内容，不能证明作者身份。分享包不带启用状态，每次导入都要手动启用。

v1 支持单个文本处理脚本。dsh-Go 的 Node 插件、npm 依赖、Lua 字节码与原生扩展无法直接导入。要交换提示词、团队配置或对话回放，请使用[导入与分享](EXTENSIONS.md)。社区模板和普通模型回复没有调用代码插件的入口。

## 输入、权限与资源

- Lua 通过全局字符串 `input` 接收本次输入。用 `return` 返回一个字符串。输入与输出分别限制为 1 到 8,192 个 UTF-8 字节，允许换行和制表符，拒绝空白结果、非法编码与其他不可显示的控制字符。Lua 的 `#input` 按字节计数，`utf8.len(input)` 按码点计数。
- 可使用精简的基础函数和 `math`、`table`、`string`、`utf8` 库。没有 `io`、`os`、`package`、`debug`、`coroutine`、`require`、`load`、`loadfile`、`dofile`、`string.dump` 或 `print`。运行器还移除了元表访问、`pcall`、`xpcall` 等接口。
- 每次确认后新建低权限进程，清空环境变量。进程只接收源码和输入文本，不能自行读取工作区、聊天历史、凭证、网络或硬件。运行期间启用 Linux seccomp 系统调用白名单，输出只允许写到标准输出。隔离初始化失败时会中止。
- Lua 分配器上限 3 MiB，进程地址空间上限 24 MiB。每 1,000 条 Lua 指令检查一次，约 150 万条触发停止。CPU 时间上限 1 秒，前台等待上限 1.6 秒。大文本处理超限时请缩短输入，或减少嵌套循环和中间字符串。

## 实现和测试

[界面与包校验](../tests/fixtures/legacy_ui/plugins.py)调用板上 `/opt/pineacam/minicpm-go/go-plugin`。运行器需 AArch64 Linux、Lua 5.3 动态库和 seccomp 支持。实现见[原生运行器](../native/plugin.c)和[构建规则](../native/Makefile)。

在项目根目录运行 `python -I -B tests/test_plugins.py -v` 验证文件格式、会话隔离和触控流程。[测试脚本](../tests/test_plugins.py)仅在 AArch64 Linux 上检测到可执行的 `native/go-plugin` 时运行原生隔离用例。其他环境跳过这些用例，不使用系统 Lua 代替运行器。
