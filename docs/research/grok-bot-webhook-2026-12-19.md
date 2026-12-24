# Grok Bot Webhook 回声测试与 Claude Code 复测记录

2026-12-19 · my-ai-news · 在配置好 Grok Bot 的同一台 Mac 上执行

> 这份记录保留的是两次回声测试。当日稍后，原例程增加了英文 X 搜索分支。新任务请使用[通用命令和试跑说明](../sources/x/x-discover.md)。

**两轮短回执均已通过。** 本机程序通过 Webhook 发送随机编号，Grok Bot 在同一台 Mac 上把编号写入文件。两个编号不同，每个回执都只有 `request` 字段，值与对应请求逐字一致。

| 执行方 | 提交时间（UTC） | 提交次数 | HTTP 状态 | 接口响应 | 文件到达 | 回执大小 |
|---|---|---:|---:|---:|---:|---:|
| Codex | 05:07:51 | 1 | 200 | 0.533 秒 | 19.830 秒 | 47 字节 |
| Claude Code | 05:32:42 | 1 | 200 | 0.526 秒 | 18.124 秒 | 47 字节 |

已核对两轮的 `request.json`、`status.jsonl`、`outbox/reply.json` 及文件时间。复测结果已归档到 `claude-retest/`，首轮原件已恢复。Claude Code 报告复测全程未操作聊天窗口，无需人工干预。

**一次性复测已完成。** 现在核查归档只用下方的 [`--verify` 命令](#离线核对)。`--check` 和 `--once` 遇到已有复测目录会按设计停止。不要移除目录来重发请求。

## 原复测步骤（留档）

保持这台 Mac 在线，Grok Bot 已登录并连接本机。私有 Bot `my-ai-news X` 里已有「my-ai-news Webhook 回声测试」例程，只接受 Webhook 触发，无定时。无需另建例程、连接应用或修改权限。

Claude Code 当时用以下命令离线核对首次记录，显示 `READY` 后才提交一次实际请求。命令的执行时间预算至少为 240 秒。

```sh
trial="$HOME/.local/share/my-ai-news/trials/bot-webhook-2026-12-19-0olJ1HX6"
python3 "$trial/claude_echo.py" --check &&
python3 "$trial/claude_echo.py" --once
```

两个脚本都已放在这台 Mac 的试验目录里。只需把本文交给同机的 Claude Code。若找不到目录，先核对机器和用户。Webhook 地址和密钥由发送程序从仓库外的私有配置读取，不要打印、上传或粘贴到对话里。

## 怎么判定结果

| 观察到的输出 | 含义 |
|---|---|
| `READY` | 首次记录完整，可以开始复测 |
| `submit` | 本机生成本轮独有的 32 位小写十六进制编号，开始提交 |
| `response` 且 `status` 为 200 | 服务端接受请求，仍需等待文件 |
| `repeat_verified` 且 `exact_match` 为 true | 本轮回执只含 `request` 一个字段，值与本轮请求一致，且和首次编号不同 |

成功时，`accepted_s` 是接口响应耗时，`file_s` 是请求文件和回执文件的修改时间之差。两者都从本机提交时算起。若没有收到 HTTP 响应，单独注明状态未知。

## 离线核对

下面的命令只核对本地文件，不会提交请求。发送程序最多等 180 秒，超时后 Bot 可能还在执行，也只用这条命令检查迟到的回执。

```sh
trial="$HOME/.local/share/my-ai-news/trials/bot-webhook-2026-12-19-0olJ1HX6"
python3 "$trial/claude_echo.py" --verify
```

现有例程固定写入 `outbox/reply.json`，并拒绝覆盖。复测脚本会先暂存首轮的三个文件，再调用原来的 `single_echo.py`。成功后归档复测结果并恢复首轮原件。若仍在等回执，首轮原件保存在 `claude-retest/original/`，复测中的文件在试验目录下。不要删除旧文件、清空目录、直接重跑原脚本或手工补写回执。若失败，请报告卡在哪一步和脱敏后的错误。

## 验证范围

创建例程时使用了界面。两轮实际请求和文件读取均由程序完成，依赖 [Grok Bot 的 Webhook 触发器](https://docs.grok.com/grok-bot/routine-triggers) 和这台 Mac 已有的[本机执行权限](https://docs.grok.com/grok-bot/approvals-security-and-privacy)。HTTP 请求由本机发出，无需在 Mac 上开放公网端口。两轮均未搜索 X、运行 Build 或写入日常库。

同日已另做一次[真实 X 搜索和长 JSON 回传测试](grok-bot-webhook-x-2026-12-19.md)。测试结束时例程曾恢复为只接收编号。后来加入的搜索分支按任务编号隔离文件，仍不接受外部提示词、文件路径或命令。锁屏回写仍未验证。
