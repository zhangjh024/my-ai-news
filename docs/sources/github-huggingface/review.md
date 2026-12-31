# GitHub 项目筛选和阅读

## 采集与简介初筛

在项目目录运行完整流程。采集全部成功后，程序先按规则标记疑似成批刷量的项目，再调用代码代理判断其他项目的简介，最后补采并复核 README。

```sh
./news gather --channel github --review --readme --client codex
```

运行 `gather` 时，`--readme` 必须与 `--review` 一起使用。普通采集只保存数据。若只需简介初筛，使用 `--review`，不加 `--readme`。采集未全部成功时不会继续分析。

```sh
./news gather --channel github --review --client codex
```

已有采集数据时，两个阶段分别运行。已有初筛结果只需第二条命令。日期是 UTC 观察日，省略时使用最近成功观察日，只处理渠道条目中保留的当前版本。

自动初筛先看最新观察日，再继续其他待筛日期。按调度分配的名额同时读 1 至 3 批简介，先完成的先写入。手动订阅命令和 README 复核仍逐批读。

```sh
./news github-review --on 2026-12-20 --client claude
./news github-review --readme --on 2026-12-20 --client codex
```

采集、处理和阅读时保持 `--data-dir` 一致。两个阶段均可加 `--status` 查看进度而不联网或调用模型，也可加 `--limit N` 限制本阶段本次处理的模型项目组。程序与命令不绑定特定 agent。`--client codex` 使用 Codex CLI（`gpt-6-luna`，`low`），`--client claude` 使用 Claude Code（`sonnet`，`high`）。示例依赖各自的订阅登录和命令行参数。处理失败后不会切换客户端。

初筛每批最多 20 个项目，按[七类标签](../../processing.md#七类标签)判断。疑似成批刷量的项目由规则标为 `?`，不交给模型。初筛只读 `news.sqlite3`，判断和阅读信息写入 `screened.sqlite3`。只更新热度不会重判。未补采正文时，可用 `--recheck 作者/仓库名` 复核已有的模型判断。

## README 复核

自动运行涉及多个观察日时先处理最新一天，再继续旧日期。没有可读正文、正文区不唯一或未通过身份核对的项目保留初筛结果。不会根据图片、文件列表或未经核对的页面推断仓库用途。

常规复核对象限于模型初筛为有价值（`V`）或看不出（`?`）的项目。初筛中的 `need_more` 字段不决定补采范围。人工判断、规则标记为疑似刷量和其他标签不纳入。程序只访问 GitHub 公开仓库首页，核对地址、仓库全名、公开状态、非 fork 状态和稳定仓库编号。拒绝跳转，不追踪页面链接，不下载或执行代码。读取页面渲染的 README 文本，不读取原始 Markdown。

`github-review --readme --status` 也会提示初筛为无关、简介可能提到语音转写的项目，只供查漏。已找到具体线索时，可用 `github-review --inspect-readme 作者/仓库 --on 2026-12-29 --client codex` 单独抽查一个模型初筛为无关（`O`）的仓库，日期换成实际观察日。仍需核对仓库身份，正文用当前 README 标准判断，保留初筛及人工判断。当前版本已复核则跳过。抽查中断后用同一命令继续，普通复核不会接手这条。不要与 `--readme`、`--recheck`、`--since`、`--status` 或 `--limit` 同用。

缺少 README 或读取失败时保留初筛判断。站点受限时停止访问。成功取得的正文写入 `news.sqlite3` 的 `github_readmes`，不改原始列表和快照。相同仓库编号和相同素材只分析一次，同时保留各入口。按简介版本关联并复用已有正文。重复运行 `--readme` 只补缺口，已完成项目不重复调用。

设置 `--limit` 时先处理已存正文，名额不足时优先读同一版简介补采失败次数少的仓库。网页读取失败也占本轮的名额。日常报告把有补采报错的步骤列为部分完成。查看状态时，「看不出」按判断来源分别计数，规则标记不计入模型待补采。

同一仓库、同一版简介至少两次未补成，最近一次核对过仓库身份且首页未展示可读的 README 时，日常增量复核等到下次补漏时段或满 6 小时再请求，以先到的时间为准。等待中的项目单列，保留原有判断，不占本次名额。手动命令仍可直接补采。连接错误、跳转或无法核对身份都不能作为正文为空的证据。

模型按文本大小分批，每批最多 6 个项目，单份长 README 独立送审，不受 2000 字导语限制。超过单次任务上限时保留正文和初筛结果，单独报出仓库名，其余项目和后续观察日照常处理。已有的超长正文不占下次的 `--limit` 名额。输入含名称、简介、README、入口和是否曾出现，不含初筛标签。每条判断须提供能在该 README 中找到的引文。校验通过后，判断、中文标题和分类写入 `screened.sqlite3` 的 `judgments` 与 `github_analysis`，初筛记录保留。漏回或未通过校验的条目单独补跑一次。人工判断优先。README 新判断生效前仍以初筛为准。

对已在补采范围内的项目可定向复核，使用本地已采正文，尚未采集则先补采。可重复指定项目，不能与 `--limit` 或 `--status` 同用。

```sh
./news github-review --readme --on 2026-12-20 --client codex --recheck 作者/仓库名
```

## 入库与续跑

默认数据目录为 `~/.local/share/my-ai-news/`，请一起备份原始库 `news.sqlite3` 和筛选库 `screened.sqlite3`。搜索和日榜的原始响应另存到 `raw/github/日期/`，采集时清理超过 14 天的文件。这个期限只适用于原始响应，库里的快照继续保留。

| 步骤 | 写入位置 | 内容 |
|---|---|---|
| 保存快照 | 原始库 `github_search`、`github_trending` | 分别保存搜索和日榜快照 |
| 记录采集 | 原始库 `channel_runs` | 各入口的观察时间、采集状态和保留条数 |
| 保存候选 | 原始库 `channel_entries` | 只保存进入处理的候选。按 `(feed, uid)` 更新 `item` 和 `last_run`，保留首次入库记录 `first_run` |
| 规则预筛 | 筛选库 `judgments` | 记录命中规则的标签和理由 |
| 模型初筛 | 筛选库 `judgments`、`github_analysis` | 校验后在同一事务写入判断和阅读信息。`judgments` 保存标签、概括和理由，`github_analysis` 通过 `judgment_id` 关联 `judgments.id`，保存中文标题和分类 |
| 补采 README | 原始库 `github_readmes` | 每次成功即保存正文，按 `(feed, uid, base_digest)` 复用同一版简介对应的正文 |
| README 读取失败 | 原始库 `github_readme_failures` | 按 `(uid, base_digest)` 记普通失败次数，成功后清除这个仓库的记录。站点受限不计入 |
| README 复核 | 筛选库 `judgments`、`github_analysis` | 按新素材版本在同一事务写入复核结果，保留初筛记录 |

Web「筛选结果」默认只显示当前生效的 `V`，无需单独导入入选项目。直接统计 `judgments` 行数会把历史判断和未入选条目也算进去。

用以下命令只读检查指定 UTC 观察日的初筛和复核进度。

```sh
./news github-review --on 2026-12-20 --status
./news github-review --on 2026-12-20 --readme --status
```

采集成功后，按初筛、README 复核的顺序续跑有缺口的阶段。去掉对应命令的 `--status`，如之前指定过 `--client`，请加回相同参数。程序复用已有正文和生效判断，正常续跑无需清库或加 `--recheck`。

## 网页阅读

运行 `./news web`，打开 [GitHub 筛选结果](http://127.0.0.1:8765/?source=@github&tab=screened)。升级代码后先重启服务。筛选和阅读共用已保存结果，刷新页面不会触发 AI 复核。GitHub README 复核筛选只在「筛选结果」中生效。在「更多筛选」中可看全部复核对象、标签变化、新入选、移出入选、入选分类变化和未完成复核。

[打开指定日期结果](http://127.0.0.1:8765/?source=@github&tab=screened&date=2026-12-20&readme=all)。`readme` 可取 `changed`、`added`、`removed`、`category` 或 `pending`。日期按本机首次入库日计算。

在详情中对照初筛理由、复核依据和 README 正文。仓库说明只代表作者自述，不能证明 star 真实、功能通过实测或刚发布了新版本。

其他 agent 可复用 [简介初筛提示词](review-v1.txt)、[README 复核提示词](review-readme-v1.txt) 和[统一判断规则](../../processing.md)。通用的 `judge export` 和 `judge import` 没有专项分类和阅读标题。六类项目说明见[发现新项目](discover-new-projects.md)。
