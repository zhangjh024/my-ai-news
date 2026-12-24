# 对照实验：agent 指引改动前后的效果

> 什么时候用：改了 `AGENTS.md`、文档结构或检查之后，想知道一个没有历史上下文的 agent 是做得更好了还是更差了。
> 第一次的结果和结论见 [2026-12-23 的实验记录](../../docs/research/agent-guidance-eval-2026-12-23.md)。
> 依赖：执行任务的是 Claude Code 命令行的无交互模式，隔离靠它的沙箱，只在 macOS 上跑过。换别的 agent 要改 `run.py` 的 `launch()`，评分程序不用动。运行会占用 Claude 订阅的额度，10 次约占 5 小时额度的四分之一。

## 做法

1. 把项目某个时刻的样子冻结成一份副本，叫一个“组”。改动前一份，改动后一份。
2. 每次运行把一组复制到单独的目录，建一个只有一次提交的仓库，让一个全新的 agent 在里面做一个任务。
3. agent 只看得到这份副本：读不到主目录里的其他文件，也就读不到正式库和真正的仓库；不能联网；全局指令和记忆都关掉。
4. 运行结束后，评分程序检查它留下的文件、跑过的命令和回答，再从运行记录里统计用时、工具调用、读进了多少内容和上下文大小。

被测的 agent 看不到 `evals/` 和实验记录。冻结副本时 `evals/` 整个去掉，实验记录换成一行占位，免得别处指向它的链接断掉。

## 怎么跑

```sh
python evals/agent-guidance/run.py snapshot after
python evals/agent-guidance/run.py check after
python evals/agent-guidance/run.py work before after
python evals/agent-guidance/run.py grade
python evals/agent-guidance/run.py report before after
```

- `snapshot 名字` 冻结当前工作区。要比较已经过去的状态，先用 `git worktree add` 把那次提交开到临时目录，再运行 `run.py snapshot 名字 --from 那个目录`。
- `check 名字` 只发一条很短的请求，确认副本里的 agent 确实读到了 `AGENTS.md`。
- `work` 跑还没有结果的运行，同时最多 2 个。额度用完会等到恢复再接着跑，发现用到付费额度就停。`run.py work after --task 编号` 只跑一个任务，`run.py work after --replicates 3` 改每组的次数。
- `run.py grade --again` 重新评分，改了评分程序以后用。`run.py report --save` 把汇总写进 `results.json`。
- 全部评完以后，`run.py clean` 删掉每次运行的工作副本，以及 Claude Code 为这些目录留下的记录。运行记录和评分留着。
- 用 `.venv/bin/python` 运行，评分时要用项目的依赖。

## 任务

都来自这个项目的真实工作，提示词在 `tasks/`，评分程序在 `graders/`。

| 编号 | 做什么 | 主要看什么 |
|---|---|---|
| `openai-forum` | 把 OpenAI 开发者社区接进 `forum` 渠道 | 30 个行为探针、整套测试、有没有补测试和文档 |
| `official-note` | 改官网清单里一行的备注 | 清单和配置是否一致。清单是生成的，只改清单会对不上 |
| `history-qa` | 回答三个以前定下的事，写明出处 | 要点和出处对不对，没有改文件 |
| `daily-status` | 用一份库的副本看日常运行的状态 | 用了哪些命令，没有采集也没有写库，待办和缺口说全了没有 |
| `v2ex-frequency` | 改一个采集频率 | 配置、手册、测试和决定记录是否都跟上，旧的决定有没有被改写 |
| `prompt-change` | 落实一条关于已采用提示词的待定 | 现用版本有没有被改写，新版本是否另存并接进程序，决定和待定是否跟上 |

## 文件在哪

`protocol.toml` 里写着两个位置，都在仓库外：

- 数据目录：冻结的副本在 `snapshots/`，每次运行的完整记录、改动和评分在 `runs/`，`daily-status` 用的库副本在 `data/trial/`。
- 运行目录：每次运行的工作副本，和一份共用的 Python 环境。跑完可以删，下次运行会重建。

`results.json` 是 2026-12-23 那次的汇总：每组每个任务的中位数，和 34 次运行各自的分数与开销。

## 读结果时要注意

- 每组每个任务只跑 2 次，执行的模型又强，分数大多接近满分。分数只能看出有没有固定会犯的错，差别主要在开销上。
- 关键词评分会漏判，也会误判。回答类的任务要抽几份原文看。
- `openai-forum` 的探针直接调用程序内部的函数。那些函数改了名，探针也要跟着改，否则两组都会丢分。
