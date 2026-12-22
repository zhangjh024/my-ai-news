# 用 Grok Bot 和 Grok Build 搜索 X 英文社区

Codex、Claude Code 和终端在项目根目录用同一条命令。**同一轮只让一个调用方执行一次**，命令会同时让 Bot 通过 Webhook 搜一次、Build 通过本机 CLI 搜一次。另一个调用方用同名任务查看结果。两个入口独立选词，彼此看不到对方的候选。

## 发起一轮搜索

只有明确要开始搜索时才用 `--once`，它会消耗两端的 Grok 额度。例子中的 `x-20261220-01` 是两端共用的任务名。每轮用一个新名字，限 1 到 64 个小写字母、数字、短横线或下划线，以字母或数字开头。

```sh
./news x-discover --once x-20261220-01
```

命令自动做本机检查。只想看提示词或检查配置时，下面两行都不联网、不运行 Grok、不创建任务。

```sh
./news x-discover --preview
./news x-discover --check
```

可以把下面这段话交给 Codex 或 Claude Code。

> 按 docs/sources/x/x-discover.md，用任务名 x-20261220-01 做一轮英文 X 搜索。只调用一次统一命令，不另写提示词，不单独再调 Bot 或 Build。同名任务、断线或超时只用 --verify 查看，不换名重发。给我看两端各自找到多少、重合多少、各自独有和名单外的候选、值得看的原帖、实际检索式和待核对的地方。失败时保留文件，说明哪一边没完成。

## 两边搜什么

- [例程正文](grok-webhook-routine.txt)第 3 段是共用的搜索提示词，沿用[第一轮的原文](../../research/grok-bot-webhook-queries-2026-12-19.md#第一轮发送的提示词)。程序只计算一次 UTC 时间窗，两边都搜提交时刻之前 48 小时的英文原帖，含起点、不含截止点。任务名里的日期不影响时间窗。
- 关键词、作者、查询次数和追踪线索由两边各自选择。没有最低赞数、指定账号或候选条数。除模型、公司、编程工具、Agent、Skills、插件、MCP、提示词、应用与开源外，特别关注独立开发者、低赞新项目、实测教程和新玩法。中文整理，只读公开 X。
- 两边共用第 4 段的 JSON 字段。Bot 使用已保存的例程，POST 只带 `mode=x-discover-v1`、编号和随机码。Bot 先核对本机 `request.json` 和 `window.json`，再把结果写到 `outbox/`。Build 在空的临时目录中使用项目现有的 `grok-4.7-build-fast`，关闭记忆和子代理，从同一份模板取搜索段落，带入相同参数，由命令接收标准输出。
- 不写日常库，不自动补搜，不触发定时任务。[固定名单采集](how-to-collect-x.md)仍由 Bot 按日分批采集，Build 按需抽查和补读。

## 查看结果和恢复

命令先显示任务目录，两端共用 25 分钟的默认等待时间。`--once` 的超时秒数需大于 0。出现同名、断线、超时或文件迟到时，用原任务名离线复核。`--verify` 省略 `--timeout` 会立即检查。不要删文件、改回执、换名重发或重跑旧试验脚本。

```sh
./news x-discover --verify x-20261220-01 --timeout 600
```

`--verify` 不读密钥、不启动 Grok，可以反复执行。它可以等迟到的文件，无法恢复已停止的 Build 进程。旧 Bot 单独搜索的任务仍可用 `./news x-discover --verify claude-first` 核对，不会追加 Build。

| 状态 | 含义 |
|---|---|
| `READY` | 本机配置、上次核对的例程版本和 CLI 路径通过检查。未在线检查登录、权限、额度或云端变更 |
| `PENDING_BOT_RULE` | 缺少当前 Webhook 与模板的核对记录，两个入口都未提交 |
| HTTP 200 / `outbox/started.json` | Bot 请求被接受 / Bot 启动了本次任务。仍需等待最终文件 |
| `PARTIAL` | 仅一边通过校验，保留该边的候选，未完成合并 |
| `REVIEW` | 检索记录中出现最低赞数条件。已保留候选，需要核对覆盖范围 |
| `VERIFIED` | 新任务两边均已通过文件与字段校验且已合并。旧任务只校验原有 Bot 文件 |

`PARTIAL`、`REVIEW` 和其他异常退出码均非零。每个任务名在调用前独占登记，失败也不会重新提交。只看本机 `~/.local/share/my-ai-news/x-discover/<请求编号>/` 中的文件。

| 需要查看的内容 | 文件 |
|---|---|
| 中文结果、来源、每边排名和待核对项 | `results.md`，各自结果见 `bot-results.md`、`build-results.md` |
| 去重的候选、正文来源、合并的链接 | `merged.json` |
| 两端数量、共同和独有、名单外、缺口及校验值 | `validation.json`，名单按提交时保存的 `accounts.json` 统计，不用于限制搜索 |
| 两边的英文原文、各自报告的检索式、推荐账号和缺口 | `outbox/reply.json`、`build/reply.json` |
| Build 的实际 X 工具调用参数 | `build/tools.json`，与回复中自报的 `queries` 分开记录。Bot 仅有自报检索式 |
| 当次指令、回执和提交状态 | `bot-rule.txt`、`build/prompt.txt`、`outbox/manifest.json`、`build/receipt.json`、`status.jsonl` |

**按主帖 ID 去重。** 同一条帖保留双方排名和原件，合并去重后的外链。若一段原文是另一段的开头，采用较长的一份。其他差异优先用标为完整的那份，不拼接正文。正文、续帖或链接有差异，以及任一来源标记不完整时，都会列入待核对项。同一 ID 的作者冲突时停止合并。报告按两边较靠前的名次排列。不同 ID 说的是同一件事时，留给[统一处理](../../processing.md)判断。

校验包含编号、随机码、末字段、条数、原帖 URL 与作者格式、ID 推算时间及窗口。Bot 文件与云端清单核对字节数和 SHA-256，Build 文件与本机回执核对结果、提示词和工具记录。命令不逐条联网核实原文、语言、互动数或完整召回。`full=true` 仍可能缺续帖和外链，见[两轮真实搜索对照](../../research/grok-bot-webhook-x-2026-12-19.md#两次搜索的重合和差异)。

## 一次性配置

同一台 Mac、同一用户换 agent 不用重新配置。保持 Mac 在线，私有 Grok Bot 已登录并连接本机，Grok Build CLI 已单独登录。调用方需要本机文件、启动 CLI 和联网权限。无需操作聊天窗口、辅助功能或剪贴板。

1. 私有 Bot 仅用 Webhook 触发，保存[例程正文](grok-webhook-routine.txt)。复用旧例程时保留原单字段回声附录及目录，单字段请求只回写编号。没有回声功能的新例程应拒绝单字段请求。
2. 地址和密钥仅保存在仓库外的 `~/.local/share/my-ai-news/bot-webhook-private-<本机标识>/endpoint.json`，为含 `url`、`key` 的 JSON 对象。私有目录权限 700，配置文件 600。不把值发给 agent 或放进命令参数。
3. 在同级建立权限 700 的 `x-discover/`，在权限 600 的 `x-discover/profile` 里只写上一步的目录名。Build 使用 PATH 中的 `grok` 或 `~/.grok/bin/grok`。
4. 首次配置或变更时，从保存后的 Bot 例程读回正文，单独存为仓库外的 UTF-8 纯文本文件，不含地址、密钥及私有附录。执行 `./news x-discover --record-bot-rule /本机路径/例程回读.txt`。内容与模板一致才会在本机登记 Webhook 地址与规则的联合摘要。此命令仅离线核对，不会更新云端。最后用 `--check` 核对本机配置。若在应用里另行编辑过例程，须重新读回核对。
