# Reddit 另外四个版块怎么补

> 同日更新　[免费密钥实测](redlisten-free-2026-12-24.md)已完成。下面保留申请密钥前的公开预览结果和用量估算。

2026-12-24 03:10 至 03:20 UTC，接[上轮调研](reddit-sources-2026-12-23.md)。只查候选，没有注册、付费、访问 Reddit 帖子、改正式库或启动 AI 筛选。

**最值得继续核实的是 Redlisten 的免费 API。** 它有 GeminiAI、ClaudeCode、codex、opencode 四个版块的公开样本。拿密钥后能否连续翻页、分数能否及时更新、数据授权是否覆盖本项目，都还没证实。暂时没有找到免注册且能稳定补齐四个版块的来源。

03:12 UTC，用 Arctic Shift 查 r/ClaudeCode 在 12-23 的帖子，仍返回 HTTP 500，没再请求。[维护者 12-21 的说明](https://github.com/ArthurHeitmann/arctic_shift/issues/99#issuecomment-7926427554)没有给恢复日期。[flyryan 的清单](https://github.com/flyryan/ai-news-aggregator/blob/main/config/reddit_subreddits.txt)仍只覆盖我们 9 个版块中的 5 个。

## 免注册能补多少

逐个打开 Redlisten 提供的公开 JSON 预览。9 个版块都能读到周榜前 10 帖和最新 10 帖，共 180 个不同编号。每条都有标题、时间、分数、评论数和帖子链接，90 个周榜帖里 62 个有片段。没拿到完整正文和帖子指向的外链。各版块最新一帖离读取时已有 6 至 19 个多小时。

拿 12-20 在本机 Chrome 读到的 12-18、12-19 两个 UTC 日、至少 50 分的帖子，按编号对照这一次预览。Chrome 当时也可能漏帖。

| 版块 | Chrome 样本 | 预览匹配 | 预览最新发帖时间（12-23 UTC） |
|---|---:|---:|---:|
| [GeminiAI](https://redlisten.com/r/geminiai?format=json) | 35 | 4 | 20:56 |
| [ClaudeCode](https://redlisten.com/r/claudecode?format=json) | 22 | 2 | 07:53 |
| [codex](https://redlisten.com/r/codex?format=json) | 24 | 2 | 17:58 |
| [opencode](https://redlisten.com/r/opencode?format=json) | 3 | 1 | 17:12 |
| 四个版块合计 | 84 | 9 | |
| 另五个版块合计 | 181 | 9 | |

匹配的 18 帖标题和发帖时间都能对上，其中 17 帖在 Chrome 读到时已有 300 分。公开预览不能指定日期或翻页。这次只检验了隔几天回找旧帖的能力，无法推算每天读取的覆盖率，也无法推算带密钥的 API 能读到多少。

按上轮建议的 20 分筛 flyryan，能匹配 265 帖中的 178 帖。预览补 9 帖，合计 187 帖，仍差 78 帖。上轮说的 181 帖是五个版块在数据文件中能找到的数量，按 20 分筛会少 3 帖。项目现行 50 分线没改。

## 免费额度够不够

[Redlisten 文档](https://redlisten.com/docs)写明，免费账户每月 1,000 次请求、50,000 条返回记录，每页最多 50 条，版块列表可回看 7 天。完整列表需要它的密钥，不用提供个人 Reddit 登录态。文档列有帖子编号、正文、外链、分数和评论数，也说明可能返回旧缓存或部分结果。

从正式库只读核对 12-12 至 12-16 五个完整 UTC 日。四个版块每天共 551、469、545、556、622 帖，包含未过线的帖子。按每个版块分别翻页，帖数除以 50 向上取整，另留一页确认跨过日期边界。按连续日期窗口的平均请求数折算 31 天，返回量按每页都满估算。未计故障重试和额外补漏。

| 每天读取的范围 | 估计请求数/月 | 估计返回条数/月 |
|---|---:|---:|
| 四个版块，读前一天 | 521 | 约 26,000 |
| 四个版块，读前一天，每个版块再看一页高分帖 | 645 | 约 32,200 |
| 四个版块，连读前两天 | 860 | 约 43,000 |
| 四个版块，照现行日常流程连读前四天 | 1,550 | 约 77,500 |
| 九个版块，读前一天 | 1,240 | 约 62,000 |

这只是用过去帖量算预算。高分榜一页未必能找回晚过线的帖子。四天回查即使不算翻页损耗，两个可用窗口也分别有 2,121、2,192 帖，折算每月约 6.7 万条，超过免费额度。九个版块合并读取能减少页面空位，但还没核实合并后能否翻到起点。

## 其他候选

| 候选 | 查到的情况 |
|---|---|
| [NewsBlur](https://forum.newsblur.com/t/reddit-rss-feeds-are-back-on-newsblur/13966) | 公开版块订阅恢复了，上游也是 Redlisten。繁忙版块抽样，热门榜和周榜按最新列表返回，不能用来独立核实漏帖。 |
| [F5Bot](https://f5bot.com/faq)、[Feedly](https://help.feedly.com/article/545-how-do-i-connect-to-reddit-to-get-reddit-feeds) | 前者可限定版块，但要匹配关键词，不支持通配符，有每日提醒上限。后者的说明要求授权 Reddit 账号。 |
| [Harness Hub](https://www.harness-hub.org/reddit)、[RedCopilot](https://redcopilot.certifiedkarma.com/r/opencode/)、[modelsentiment](https://modelsentiment.com/upcoming) | 实读页面，分别找到 300、10、75 个不同的 Reddit 主帖编号，与 265 帖分别匹配 2、0、0 个。各页选题和日期范围不同。AIpointy 返回 503 和限制提示，停止该站。 |
| GitHub 日报与索引 | 抽查下列 8 份文件，按 Reddit 链接提取 44 个不同主帖编号，命中 3 个样本帖。四个缺口版块只命中 GeminiAI 的 1 帖。 |
| [Redditapis](https://www.redditapis.com/pricing) | [版块列表](https://docs.redditapis.com/docs/listings/posts)标明每页最多 100 帖，每月免费读 1,000 次。未实测。[使用规则第 3 节](https://www.redditapis.com/acceptable-use-policy)也禁止通过它做 Reddit 用户协议禁止的事。 |
| [ScrapeCreators](https://scrapecreators.com/reddit/endpoints/subreddit-posts)、[ChatterAPI](https://chatterapi.com/tools/subreddit-posts) | 前者是 flyryan 的上游，注册给 100 个试用额度。后者用 Chrome 试查一次 ClaudeCode，自动检查后提交，提示验证失败，保留原页，未重试。[使用规则](https://chatterapi.com/acceptable-use)禁止抓免费工具页代替付费接口。 |
| [Reddit Pro](https://support.reddithelp.com/hc/en-us/articles/47619216411284-Reddit-Pro-Feature-Trends)、[研究者项目](https://support.reddithelp.com/hc/en-us/articles/49381918834964-Reddit-for-Researchers-Program) | Pro 能看关键词相关讨论，明确不让下载其他用户的帖子和评论。研究者项目要求高校身份和申请审批。 |
| [Sprinklr](https://www.sprinklr.com/help/articles/reddit/reddit-as-a-listening-source/63e38da355780d70a15bd9fa)、[Brandwatch](https://social-media-management-help.brandwatch.com/en/articles/17451091-overview-of-changes-to-brandwatch-s-reddit-coverage-august-2026) | Sprinklr 可按版块看分数，但从 2026-03 起限制逐帖导出，API 也受限。Brandwatch 支持导出，8 月调整后移除了 Reddit Score 列，也不保证收全。 |

GitHub 抽查的文件包括 [Pulse](https://github.com/chokonaira/pulse-update/blob/1413b6bfd2f519af4a989bc9b458cf6e98528dfb/site/data/days/2026-12-20.json)、[开发者日报](https://github.com/jigneshshiyal/jigneshshiyal.github.io/blob/ea71b59dba6c6c97637cff7ac726c8a951fffa5e/data/news/2026-12-20.json)、[LLM 编年](https://github.com/tmzncty/LLM_Chronicle/blob/cab0d5b3e92ab0634fb24afd5233788bbe2010da/sources/2026/12/index.json)、[AI 趋势](https://github.com/namgue-oh/ai-trend-radar/blob/HEAD/data/daily/2026-12-23.json)、[Subway](https://github.com/ryota-murakami/subway/blob/HEAD/_posts/2026-12-19-reddit.md)、[AI 日报](https://github.com/EmotionalRonan/ai-daily-report/blob/HEAD/data/2026-12-19.json)、[AI 使用记录](https://github.com/hashiiiii/homepage/blob/HEAD/articles/2026-12-19.md)、[Daily Diff](https://github.com/dboeter/daily-diff/blob/HEAD/site/feeds/ai-agents.xml)。抽查的是这些文件可直接还原的主帖编号，没有推算整个项目的覆盖率。

## 还要核实什么

1. [Redlisten 自己的条款](https://redlisten.com/terms)允许按配额自动调用和本机保存，禁止批量再分发原帖，并声明不担保第三方权利。[Reddit 用户协议](https://redditinc.com/policies/user-agreement)和[开发者政策](https://support.reddithelp.com/hc/en-us/articles/42728983564564-Responsible-Builder-Policy)限制未经许可的采集。还没有证据能确认上游授权涵盖本项目的保存和 AI 初筛。先核实这一点，再考虑带密钥试跑。
2. 如能试跑，先选最忙的 codex 和较小的 opencode，各查一个完整 UTC 日。核对能否翻到日期起点、是否返回旧缓存或部分结果，再隔天比一次同帖分数、正文和外链。只留主帖，排除删除记录和用户名。四个版块是否采用、是否调整回查范围都待定。

本机试跑目录为 `~/.local/share/my-ai-news/trials/reddit-more-20261224-AKvbOxFH/`。预览和编号对照见 `preview.py`、`counts.py`、`ghrefs.json`，帖量和连续回查窗口见 `quota.py`、`windows.py`。旧样本沿用上轮试跑文件。
