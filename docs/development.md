# 开发指南

> 什么时候读：要改程序、修采集规则、加命令或试跑之前。只查一条命令怎么用，看 `./news <命令> --help` 和 [README](../README.md) 就够了。
> 这里也记开发时踩过的坑。踩到新的，接着写在对应的小节里。

## 环境和测试

- Python 3.11 或更新，Python 依赖见 `requirements.txt`。`./news` 会用项目里的 `.venv`。新闻的第二份正文对照可选用 Node.js 20 或更新版本。在仓库根目录运行 `npm ci --prefix scripts/webxtract --ignore-scripts --no-audit --no-fund` 安装锁定版本。只装 Python 也能采集，实际调用 webxtract 的集成测试会跳过。
- 整套测试：`PYTHONPATH=src .venv/bin/python -m unittest discover -s tests`。离线，不联网，不调用模型，约半分钟。
- 修改阅读评测脚本时，另跑 `PYTHONPATH=src .venv/bin/python -m unittest discover -s evals/reading`。上面的命令不含这组测试。
- 只跑一个文件：在上面的命令后面加 `-p test_daily.py`。项目没装 pytest。
- 阅读页的切换测试使用 Playwright 启动独立的无头 Chrome，只访问临时库的本地服务。缺少 Playwright 或 Chrome 时跳过这项，接口测试照常运行。
- 测试里的网络用假客户端，数据库建在临时目录里。新功能照同一个文件里已有的写法补测试。
- Reddit 周榜用独立的 HTTPS 连接。测试里同时替换 `redlisten.KEY_FILE` 和 `redlisten.HTTPSConnection`，只替换通用客户端挡不住它。测旧归档时明确指定 `--reddit-source arctic-shift` 或日期参数。
- 测试要核对按本机时间显示的时刻时，先在测试里固定时区：`patch.dict(os.environ, TZ="America/New_York")` 加 `time.tzset()`，结束时再调一次 `time.tzset()` 恢复。不固定的话只在自己电脑的时区能通过，2026-12-23 日常运行的测试有 7 个漏了这一步。
- 互斥参数要测显式传入默认值的情况。Python 3.11 的 argparse 可能把显式传入的小整数当成没有传，例子是 GitHub 搜索的页数。互斥组里可先用 `None`，解析完成后再补默认值。
- 环境或某个渠道不对劲时运行 `./news doctor`，只读。

整套测试还替你检查下面这些，改了相关内容不用另外核对：

| 检查 | 在哪个测试里 |
|---|---|
| 文档里的链接和标题锚点都存在，写到的 `./news` 命令和选项程序都认 | `test_docs.py` |
| 程序和配置里提到的文档都存在 | `test_docs.py` |
| 决定记录的标题带日期、按日期排、“待定”在最后；信源清单只放信源 | `test_docs.py` |
| `AGENTS.md` 没有超过每次必读的大小上限 | `test_docs.py` |
| 每个模块第一行都有说明，并且列在下面的“代码在哪”里 | `test_docs.py` |
| 官网清单和配置一致 | `test_catalog.py` |
| 数据目录、导出文件和任务文件不能放在项目文件夹里 | `test_data_dir.py` |
| 发给模型的提示词没有被无意改动 | `test_prompts_pinned.py` |

## 数据目录和试跑

- 不带 `--data-dir` 的命令读写正式库 `~/.local/share/my-ai-news/`，里面是 `news.sqlite3`（原始库）、`screened.sqlite3`（筛选库）、`daily.sqlite3`（日常运行的记录）和日报。
- 试跑有两种写法，效果一样：每条命令加 `--data-dir 目录`；或者先 `export MY_AI_NEWS_DATA_DIR=目录`，之后这个 shell 里的命令和它们启动的子命令都留在这个目录。两个都写时以 `--data-dir` 为准。agent 的每次工具调用通常是一个新的 shell，环境变量要写在同一条命令里。
- 数据目录、导出文件和任务文件放在项目文件夹里会被程序拒绝，因为采集库里有公众号和新闻全文，而仓库是公开的。自己写的中间文件也放到外面，比如 `mktemp -d` 建的目录。
- 要用真实数据试，就在 `~/.local/share/my-ai-news/trials/<名字>/` 下建一份副本，用 `sqlite3 原文件 ".backup 副本文件"` 复制。那里还有别的会话的试跑目录，不要写进别人的。
- 程序启动子命令时，把数据目录在一个地方统一带上，并在测试的假执行器里断言它在。2026-12-23 做日常运行时，外层命令带了 `--data-dir`，启动的采集命令没带，三个任务写进了正式库。
- 对副本第一次真跑新东西之前，先记下正式库 `news.sqlite3` 里 `SELECT max(id) FROM channel_runs` 的值，跑一个小任务后再比，确认没有写过去。
- 试跑会真的请求网站。先算请求次数，能用已保存的响应离线回放就不请求真站，GitHub 的原始响应在数据目录的 `raw/github/`。X 的限额见[怎么收集 X](sources/x/how-to-collect-x.md)。

## 代码在哪

每个模块第一行说明它做什么、守什么规矩。先运行下面这条，再决定读哪个文件：

```sh
grep -m1 '"""' src/my_ai_news/*.py
```

按流程分：

| 环节 | 模块 |
|---|---|
| 命令行入口 | `__main__.py`，全部子命令和选项 |
| 官网采集和 Markdown 日报 | `catalog.py`（配置和清单）、`collect.py`、`readers.py`（各类页面的解析）、`items.py`、`state.py`（原始库和断点）、`http.py`（请求和访问限制）、`schedule.py`、`report.py`、`audit.py` |
| 多渠道统一采集 | `gather.py` 是入口。各渠道：`wechat.py`、`trending.py`、`github_search.py`、`github_readme.py`、`papers.py`、`hf_blog.py`、`models.py`、`discussions.py`（Hacker News、V2EX 和讨论页）、`forum.py`、`reddit.py`（版块、主帖和日期归档）、`redlisten.py`（Reddit 周榜）、`jike.py`、`media.py`、`raw_files.py` |
| 浏览器读好再入库 | `linuxdo.py`、`producthunt.py`，共用 `agent_files.py` 的校验 |
| 两家榜单及 Linux.do 楼主帖的可选本机助手 | `chrome_boards.py`、`board_browser.py`、`chrome_posts.py`、`scripts/chrome-boards/`。只用已获授权的 Chrome，日常任务读回入库结果 |
| X | 固定名单：`x_accounts.py`、`x_timeline.py`、`fxtwitter.py`。名单外发现和 Grok 退路：`x_discover.py`、`x_found.py`、`grok_build.py`、`x_posts.py` |
| 新闻 | `news_text.py`（找文章、存正文）、`article.py`、`news_extract.py`（网页主标题与正文差异）、`news_chrome.py`（六家媒体补采）、`news_review.py`（初筛） |
| 初筛和判断 | `judge.py`（筛选库、导出导入和校验）、`judge_run.py`（通用筛选）、`official_review.py`、`official_body.py`（待核对的官网文章读原文）、`github_review.py`、`paper_review.py`、`paper_prompts.py`、`paper_numbers.py`、`wechat_review.py`、`community_review.py`、`community_body.py`、`brief_clients.py`（调用 Claude Code、Codex 和本机程序）、`briefs.py` |
| 合成事件 | `events.py`（按硬依据分组）、`priority.py`（规则分档，社区的促销招聘预筛也在这里）、`shortlist.py`、`event_merge.py`（模型合并） |
| 日常运行 | `daily.py`、`daily_collect.py`、`daily_queue.py`、`daily_process.py`、`daily_report.py` |
| 阅读页 | `web.py`（阅读服务和列表）、`web_overview.py`（每日概览）、`web_picks.py`（精选中的后续和另见链接）、`web_digest.py`（保存精选）、`reader_zh.py`（本机翻译），页面文件在 `reader/` |
| 环境检查 | `doctor.py` |

- 给已有的一类信源加一个新成员时，它的名字会登记在采集、补正文、事件、阅读页、日常配置和文档里。先搜一个相邻成员的名字把这些地方找全，比如 `grep -rn "forum/grok" src tests config docs`。
- 加命令或选项后，`--help` 的说明和 README 对应的小节一起改。

## 文档也是程序的输入

改下面这些文件，等于改程序的行为：

| 文件 | 谁在读 | 改的时候 |
|---|---|---|
| `docs/sources/*/*.txt` | 各渠道的初筛命令，原样发给模型 | 不改已采用的版本。先读这个平台最近的决定记录，在副本上试，问过用户，再另存一个新版本号的文件，并改程序里的版本常量 |
| `docs/processing.md` 的“第一遍：逐条读”“各渠道要注意的”“例子”“中文标题提示词”“什么算同一件事”“相关但不合并” | 通用筛选、公众号、社区和事件合并，取出来拼进提示词 | 同上。判断标准有实质改动时，把文档开头的“标准版本”加一，已判断的条目会重判 |
| `docs/sources/wechat/wechat.md`、`x/x.md`、`communities/communities.md`、`news/news.md` | 采集程序按表格解析，决定采哪些号、账号、版块和网站 | 清单由用户定。表格的列和写法不要动 |
| `docs/sources/official-sites/official-sites.md` | 由 `config/official-sites.toml` 生成 | 改配置后运行 `./news sources --write`，不手改 |
| `config/*.toml` | 程序的配置 | `x-accounts.toml` 用 `./news x-accounts --fill` 维护。`daily.toml` 的频率和每一步用的客户端是定过的，改了要记决定 |

- 提示词有没有被动到，`test_prompts_pinned.py` 会报。有意改的，按它的提示记下新的指纹。
- 试提示词时用能力强的模型定标，比如 Claude Sonnet high 或 Codex Astra medium。Codex Luna 能力一般，只用来核对硬性规则（字段填全、没有遗漏、引文逐字），不要为了迁就它去加提示词。
- 换提示词、换模型或改合并规则之前，先回放[2026-12-24 审查记录里的边界用例](research/quality-audit-2026-12-24.md#边界评测用例)。那里每条都写了编号、现在判成什么、考的是什么。“应该判成什么”是 Claude Code 定的，用户没有逐条确认。
- 跨平台的文档、标准和表结构，起草前每个平台都取一小批现有数据看。只按一个渠道写出来的标准，套不上其他渠道的难例。

## 用对照实验验证指引的改动

优化了 `AGENTS.md`、文档的组织方式，或把约定改成自动检查之后，用实际的对照实验验证效果：选有代表性的真实任务，让没有历史上下文的独立 agent 在改动前后各做一遍，比较任务质量、上下文消耗、探索成本和执行效率，再根据结果接着改。整套测试只能说明文档和程序对得上，一个新来的 agent 照着做会不会做对，要让它真做一遍才知道。

- **什么时候跑**：成规模的改动才跑，比如重写或精简 `AGENTS.md`、挪动或拆分文档、新加一类约定或检查。订正一句话、加一行链接这类小改动，跑整套测试就够。发给模型的提示词和判断标准不走这一套，按[文档也是程序的输入](#文档也是程序的输入)在数据副本上试。
- **额度**：每次运行都调用模型，占 Claude 订阅的额度，和[别的会话共用](#和别的会话共用的东西)。2026-12-23 用 Pro 订阅跑，平均每次约占 5 小时额度的 2.3%。按这个数估，6 个任务两组各 2 次是 24 次，约占一半。那一轮连补跑、定稿复核和两次检查共 36 次，从 2% 用到 81%。开跑前先数次数，把要占多少告诉用户，等用户同意再跑。
- **依赖**：现成的程序用 Claude Code 命令行的无交互模式执行任务，隔离靠它的沙箱，只在 macOS 上跑过。换别的 agent 要改 `run.py` 的 `launch()`，评分程序不用动。
- **现成的一套**：在 `evals/agent-guidance/`，怎么跑看那里的 `README.md`。它把改动前后的工作区各冻结成一份副本，每次让一个全新的 agent 在副本里做一个任务，再由评分程序打分、统计开销。现有 6 个任务，都来自这个项目的真实工作。
- **方案可以自己设计**：现有任务代表不了这次改动时，照 `tasks/` 和 `graders/` 里的写法加任务，并登记进 `protocol.toml`。两组只能差这次改动，模型、强度、任务和次数都要一样。执行任务的模型写在 `protocol.toml` 的 `[worker]` 里，现在是 Claude Sonnet 5.6 high。用户 2026-12-23 定过，做实验的 agent 按任务选 Opus 或 Sonnet 的 high 档，不用 Fable。
- **比什么**：任务质量看评分程序给的得分，以及有没有每次都犯的错。上下文消耗看上下文峰值和累计输入。探索成本看工具调用次数和读进的内容。执行效率看用时和折算费用。
- **接着改**：有失分或开销变大的任务，读它的运行记录找原因，改完用 `run.py work 组名 --task 编号` 只重跑这个任务。全部改完后，在定稿上每个任务再跑一次。
- **测不到的**：被测的 agent 不能联网、没有浏览器，采集、补采和处理日常待办这类任务测不了。每个任务每组只跑 2 到 3 次，看得出固定会犯的错和成倍的开销差别，看不出一成以内的变化。
- **记在哪**：过程和数据写进 `docs/research/`，定下的事写决定记录再链接过去。第一次的结果见 [2026-12-23 的实验记录](research/agent-guidance-eval-2026-12-23.md)。新的实验记录要加进 `protocol.toml` 的 `hidden`，不然以后被测的 agent 会读到结论。
- 文档里提到 `evals/` 下的文件只写路径，不做成链接。冻结的副本里没有这个文件夹，做成链接的话，被测的 agent 跑整套测试时链接检查会失败。

## 和别的会话共用的东西

- **这个检出**：常有几个会话同时改同一批文件，都没有提交。`git stash`、`git checkout -- 文件`、`git reset` 会动到所有会话的改动，`git add -A` 会把别人的改动一起加进去，都不要用。要干净的基线，就用 `git worktree add` 开到临时目录，或者比较前后失败的测试名。整套测试失败也可能是别的会话改到一半，先看失败的是不是自己动过的地方。
- **订阅额度**：各个会话用 `--client claude` 启动的调用，都走命令行登录的那个 Claude 订阅，共用它的 5 小时额度。成批调用前先数次数，优先用小样本、回放几个难例，或换 `--client codex`，它是另一份额度。`--client claude` 报“未完成，退出码 1”时，先用一条很短的 `claude -p` 看是不是额度用完了，再查别的。
- **Grok Bot**：Codex 和 Claude Code 会驱动同一个 Grok Bot 窗口和对话。真机测试前先看有没有别的会话正在用它，有就暂停并告诉用户。不关不是自己打开的对话框。

## 提交、推送和合并

提交、推送、开 PR 和合并都等用户说了再做。主分支是 `main`，没有 `master`。

- **提交**：只加自己改的文件。一个文件里混着别人的改动时，只提交自己那几段，别人的留在工作目录里。
- **推送后**：运行 `python3 scripts/unmerged.py`。它只读，列出没合进 `main` 的分支、只在这台电脑上的提交和没提交的改动。把结果告诉用户，问要不要开 PR，当天合掉，不攒着。
- **合并**：先跑整套测试，再用 `gh pr create --base main` 开 PR，用 `gh pr merge 编号 --merge` 合并。用普通合并，不用 squash 和 rebase，也不删工作分支：几个会话都接着在这个分支上做，换了提交编号，下次开 PR 时旧提交会全部重新出现。
- **合并后**：这台电脑上有定时任务在跑一份运行副本时，在副本里拉一次 `main`，合进去的程序、配置和信源清单才对定时任务生效。副本的位置看定时文件里的 `WorkingDirectory`，或者运行 `./news daily schedule` 时输出里写的那份代码。原因和这台电脑上装了什么见[决定记录](decisions/general.md#2026-12-24-榜单第一步三项单独定时用副本运行读数存进一张通用的表)。
- **定了不合并的分支**：把名字和原因写进这个脚本的 `NOT_MERGING`，以后不再提醒。

2026-12-12 到 12-23 的 380 个提交都只推到了工作分支，`main` 一直停在只有文档的样子，GitHub 首页上看不到程序和 README。当时的约定只写了提交和推送，没提合并，每个 agent 推送完就停了。

## 做完之前

- 跑整套测试。
- 用法变了改 README，方法变了改这个平台的方法文档，定了事或放弃了方案写决定记录。
- 回复里分开写：做了什么、实测了什么、哪些没能验证、哪些是自己定的还没经用户确认。
