# 怎么收集 Reddit

日常任务每天用 [Redlisten 免费版](https://redlisten.com/docs) 读一次[清单](communities.md#reddit-版块)里各版块的近 7 天周榜，留读取时至少 50 分的主帖。只请求 `api.redlisten.com`。无需浏览器、Reddit 账号或特定 agent。

## 本机配置

1. 在 [Redlisten 后台](https://app.redlisten.com/) 取得免费密钥。把密钥单独一行写到 `~/.config/my-ai-news/redlisten.key`，用 `chmod 600 ~/.config/my-ai-news/redlisten.key` 限为本人可读写。不要写进仓库、命令参数或日志。
2. 用 `./news doctor` 看「社区」一行，检查本机文件、权限和格式。是否能用要看实际采集结果。
3. 正常运行 `./news daily run` 即可。Reddit 在 UTC 02:00 换到下一天，第一次到期时采集。只想做这一项就用 `./news daily run --task reddit`。这两条命令运行完就退出，[定时启动](../../daily-run.md#定时)另行配置。

## 采集和核对

| 命令 | 用途 |
|---|---|
| `./news daily status` | 看最近一次任务读到几个版块、失败名单、请求数、返回条数和月余量估算 |
| `./news daily report` | 汇总最近几天日常采集的用量，含重试。单独跑的 gather 不在这里 |
| `./news gather --channel reddit` | 立即读整份清单，和日常任务分开计进度 |
| `./news gather --channel reddit --subreddit LocalLLaMA --subreddit codex` | 只读点名的版块，可指定清单之外的版块 |
| `./news shortlist --channel reddit --level all` | 只读查看已入库的条目和出处 |

开发或试跑时，先把 `MY_AI_NEWS_DATA_DIR` 设为[独立目录](../../development.md#数据目录和试跑)。直接跑 gather 或强制重跑日常任务都会消耗真额度。两个入口只做采集时都不调用模型，[社区初筛和正文复核](review.md)沿用现有流程。

## 读到哪里停

- 各版块分别读 `/r/{版块}/top.json?t=week&limit=50`。一页不足 50 条也看 `after` 接着翻。分数在临界值附近会乱序，一页里有至少 3 个不同的非置顶帖低于 50 分时，读完这页，再往后读一页。如果仍有新过线帖，继续到一页没有新过线帖或没有下一页。
- 按版块和帖子编号去重，更新标题、链接、UTC 发帖时间、分数、评论数和主帖正文。文字里的图片或视频保留位置标记，不下载媒体。跳过已移除的帖子，不存用户名和评论，不打开帖子外链。之前已入库的帖不会因为分数下降或退出周榜被删。
- 周榜会变。隔天重读能发现晚过线的帖子，无法证明某个发帖日已收齐。周榜的 `query_day` 留空，按日期查归档时仍能发现缺口。
- 空榜、重复翻页、旧缓存、响应不完整或翻满 10 页仍没读完，都记为失败。这个版块本轮不入库，其他已读完的版块保留。同一时段日常重试只读失败或没轮到的版块。

## 额度和失败处理

[免费额度](https://redlisten.com/docs)按账号合计，每个 UTC 月 1,000 次请求、50,000 条结果，每把密钥每分钟 30 次。翻一页用一次请求，返回的重复帖、低分帖也计条数。程序串行读取，间隔至少 2.1 秒。单轮达到 30 次时提醒留意月额度。余量用接口响应头和本页条数推算，准确用量看后台。

遇到密钥问题、限流、要求验证或服务故障，本轮停止请求该服务，不切换到付费服务或个人浏览器。日常流程遵守网站退避和接口给出的更长等待时间。月额度不足一页时停止，等到下个 UTC 月。若缺密钥或权限不对，先修正本机配置。

## 按日期查旧归档

[Arctic Shift](https://github.com/ArthurHeitmann/arctic_shift) 只在明确指定时使用，和周榜共用同一套帖子编号。服务有可能滞后或不可用。

- `./news gather --channel reddit --subreddit LocalLLaMA --reddit-date 2026-12-12` 只查一个已结束的 UTC 发帖日。
- `./news gather --channel reddit --reddit-source arctic-shift` 默认查前三个完整 UTC 日。加 `--reddit-back 4` 可改为四天，最近 7 天内漏读的日期会一起补查。
- 日常任务切回旧归档时，在个人 `daily.toml` 的 `[[task]]` 里为 `id = "reddit"` 设置 `source = "arctic-shift"`。只有这时配置里的 `back` 才生效。不要把日期参数和 `--reddit-source redlisten` 混用。
