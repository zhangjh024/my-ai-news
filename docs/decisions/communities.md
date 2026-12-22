# 决定记录：社区

## 2026-12-12 试跑从 Hacker News 讨论提取 GitHub 链接

- **怎么试的**：从 [Hacker News 首页](https://news.ycombinator.com/)选了 [Crush v1.0](https://news.ycombinator.com/item?id=50856699)。帖子标注时间为 2026-12-11T18:05:42，打开时 213 分、129 条评论。只核对这页里属于主帖仓库的链接。
- **结果**：主帖指向 [v1.0.0 发布页](https://github.com/charmbracelet/crush/releases/tag/v1.0.0)，评论里有[仓库首页](https://github.com/charmbracelet/crush)和 [issue 928](https://github.com/charmbracelet/crush/issues/928)。逐个打开后确认都属于编程 agent `charmbracelet/crush`。按仓库能合成一个项目，发布和 issue 仍是不同事件。同一帖中出现多次，不能算多处独立讨论。
- **对照**：当天看过的 GitHub 日榜和新仓库搜索首页都没有这个仓库。评论里提到的 issue 是否有新进展没能核实，不能把发帖时间当作事件发生时间。

## 2026-12-12 复核还未打开的社区首页

- 分别用未登录的 Chrome 打开清单中的 Linux.do 和 Reddit 首页。Linux.do 返回 HTTP 403 和验证页，Reddit 返回 HTTP 403。两个入口都在第一次受阻时停止。
- 没能核实首页内容和发帖频率，没有通过其他入口继续取帖。清单保留未核实状态，不能把受限当成没有新帖。

## 2026-12-12 试跑 V2EX 正文和回复中的仓库链接

- **怎么试的**：从 [V2EX 首页](https://www.v2ex.com/)选了[介绍多 Bot 协作工具的帖子](https://www.v2ex.com/t/1263879#reply4)。详情页标注发布时间为 2026-12-11 05:37:01 UTC，能读到 4 条回复。回复没有可比较的点赞数，本次只把它们当线索。
- **结果**：正文提到 [Togobot](https://github.com/alexazhou/togobot)，回复里另有 [DS-Bot](https://github.com/Fei-Craft/DS-Bot) 和 [OpenMausBot](https://github.com/milind-soni/OpenMausBot)。逐个打开，仓库名和链接能对上，README 都介绍了多个 AI 助手协作。都是项目首页，没有版本发布或 issue 链接。

## 2026-12-12 核对 Product Hunt 订阅的日期含义

- **订阅**：先读取清单中的[公开订阅](https://www.producthunt.com/feed)，50 条都有各自的帖子 ID，没有票数字段。按原文的时区取日期，updated 都在 2026-12-11，published 则分布在 10 个日期，最早为 2026-11-05，最晚为 2026-12-10。两种时间不能互换。
- **网页**：用未登录的 Chrome 打开清单中的首页时返回 HTTP 403 和验证页，已停。没能核实页面上的实际发布日、票数或排名。订阅仍能用于发现候选，不能据其顺序推断产品日榜。

## 2026-12-12 检查即刻圈子首页能否用来判断最近更新

- **怎么试的**：依次打开清单中 5 个圈子的手机版页面，核对显示名称、加入人数、帖子所属圈子和页面给出的创建时间。每页都能读到 10 个不同的帖子 ID，按 UTC 转换时间后都不是倒序。
- **结果**：5 页中没有一页把时间最新的帖子放在第一位。产品安利社首帖为 2026-11-27，最晚的在第 10 位，为 2026-12-11。人工智能讨论组首页能看到 2026-12-12 的帖子。
- **对清单的影响**：原先的对口比例只能说明当时的抽样，没能核实是最近连续发出的帖子。清单改记本次可见的日期范围。仅靠这一页也没能核实“产品发布会”是否仍每天发布。

## 2026-12-12 核对原 Cursor 论坛的名称和公告范围

- [论坛首页](https://forum.cursor.com/)标题为 Grok - Community Forum，简介面向 Grok 用户。[产品更名公告](https://forum.cursor.com/t/cursor-is-now-grok-build/179623)标为 2026-11-30，Grok Build 是编程产品的名称。
- [站点统计](https://forum.cursor.com/about)里近 7 天有 420 个主题。[公开分类数据](https://forum.cursor.com/categories.json)的顶层分类按周相加为 278，其中 Support 为 197。页面说明这里也收设置和使用问题，分类合计也和站点统计对不上，没能核实故障报告占比。
- [公告订阅](https://forum.cursor.com/c/announcements/11.rss)里 25 个不同链接均能在[公告区首页](https://forum.cursor.com/c/announcements/11)找到，分类一一相符。其中 Announcements 有 12 条，Release Discussions 有 13 条。

## 2026-12-12 核对 OpenAI 社区的主题数和公告时间

- [社区首页](https://community.openai.com/)可以直接读取。[站点统计](https://community.openai.com/about)近 7 天有 1426 个主题、10476 篇发言。[分类数据](https://community.openai.com/categories.json)中 ChatGPT 的周主题数为 1138，顶层分类合计 1236。分类与全站的统计范围是否一致没能核实，清单不据此推算全站占比。
- 首页的公告区指向官网清单已接入的[同一页面](https://community.openai.com/c/announcements/6)。页面最后一列是 Activity。抽查首条，这列显示 2026-12-12，[公告订阅](https://community.openai.com/c/announcements/6.rss)的发布时间按 UTC 为 2026-12-11。活动时间不能直接当作新主题发布时间。

## 2026-12-12 核对 Google AI 开发者论坛分区

- [首页](https://discuss.ai.google.dev/)列出的 12 个分类与[公开分类数据](https://discuss.ai.google.dev/categories.json)逐项相符。原清单里的 Google Antigravity、Gemini API 和 Google AI Studio 是周主题数排在前面的分区，依次为 955、237、201。Gemma 和 Stitch 也各有新主题。
- [站点统计](https://discuss.ai.google.dev/about)近 7 天为 1487 个主题，分类的周主题数相加为 1423。两者差异原因没能核实。清单用站点统计表示全站规模，分类数据只比较分区。

## 2026-12-12 按发帖时间和分数试查 Hacker News

- 查看 [HN Search 公开说明](https://hn.algolia.com/api)，用 [2026-12-11 全天的查询](https://hn.algolia.com/api/v1/search_by_date?tags=story&numericFilters=created_at_i%3E%3D1796947200%2Ccreated_at_i%3C1797033600%2Cpoints%3E%3D50&hitsPerPage=60)限定 UTC 零点起、次日零点前的主帖和至少 50 分。返回 51 个不同的 ID，逐条检查时间和分数均符合条件。这是全站数量，未筛 AI 相关性。
- 当天较早打开的首页只包含其中 20 个 ID。再次打开 [Crush v1.0](https://news.ycombinator.com/item?id=50856699)，发帖时间和评论数不变，分数从 213 变成 214，与这次搜索结果一致。按发帖日期搜索得到的是查询时的分数，没能核实帖子在当天结束时是否已过线。

## 2026-12-12 复核 Crush 讨论中各个事件的时间

- **主帖**：[发布页](https://github.com/charmbracelet/crush/releases/tag/v1.0.0)标明 v1.0.0 发布于 2026-12-10 15:43:42 UTC。[Hacker News 主帖](https://news.ycombinator.com/item?id=50856699)的发布时间为 2026-12-11 18:05:42 UTC。按讨论日查到它时版本已在前一天发布。
- **评论**：[这条回复](https://news.ycombinator.com/item?id=50857775)在 2026-12-11 19:19:07 UTC 提到 [issue 928](https://github.com/charmbracelet/crush/issues/928)。GitHub 的公开记录显示它于 2025-08-30 创建，2026-12-11 19:42:27 UTC 关闭。能核实状态后来发生变化，没能核实是否与该条回复有关，也不能据此认定变更已包含在上述版本里。
- 同一个仓库可以同时有旧版本进入热议、旧问题被再次提到、问题状态更新。按仓库关联时仍要区分事件链接，保留原帖和事件各自的时间。

## 2026-12-12 V2EX 最近主题页的时间含义

- [最近主题](https://www.v2ex.com/recent)这次显示 25 个不同主题，其中 11 个链接标为零回复。第 4 项的显示时间晚于前 3 项，不能按时间倒序截到某一行就停止。
- **有回复**：[学习工具箱](https://www.v2ex.com/t/1263279#reply38)发布于 2026-12-09，列表显示的是 2026-12-12 12:38:25 的最后回复。[Astra 讨论](https://www.v2ex.com/t/1264047#reply14)在 2026-12-12 08:22:17 发帖，列表显示 15:59:21，也和最后回复一致。以上按页面标注的 UTC+8 记录。
- **无回复**：[剪贴板工具帖](https://www.v2ex.com/t/1264091#reply0)的列表时间与发帖时间相同。三篇详情页的发帖时间和回复数都与各自的结构化数据一致。规范链接不带回复锚点。
- **限制**：[API 2.0 说明](https://edge.v2ex.com/help/api)列明了个人访问令牌，本轮未调用这组接口。没能通过最近主题首屏核实全站每天的新帖数。

## 2026-12-12 回查同一批 Hacker News 主帖

- **复核**：再次使用[前一轮的查询](https://hn.algolia.com/api/v1/search_by_date?tags=story&numericFilters=created_at_i%3E%3D1796947200%2Ccreated_at_i%3C1797033600%2Cpoints%3E%3D50&hitsPerPage=60)，检查 12 月 11 日 UTC 全天发出、至少 50 分的主帖。两次都是 51 个不同的帖子编号，顺序、标题和发帖时间一致。46 帖分数增加。36 帖评论数变化，其中 34 帖增加，2 帖减少。
- **对照网页**：[Crush 讨论](https://news.ycombinator.com/item?id=50856699)从 214 分、129 条评论变为 226 分、134 条评论。[第一处减少](https://news.ycombinator.com/item?id=50857365)从 68 条变为 67 条，[另一处](https://news.ycombinator.com/item?id=50852885)从 136 条变为 135 条。当前网页与第二次查询一致。没能核实减少原因。
- **去重风险**：有[一篇主帖](https://news.ycombinator.com/item?id=50850750)在两次查询间更换了外链，页面与后一次一致。用外链标识讨论会重复计数。热度、外链和评论数都应保留观察时间，不能据此改变发帖时间。这次没有发现新过线的主帖。

## 2026-12-12 主帖直接指向已采集的官网文章

- **怎么试的**：把同一查询返回的 51 个主帖外链与官网库里的规范化原文地址逐一比对，不用标题推测。命中 4 个帖子。逐篇打开讨论页和官网原文，外链都与查询结果一致。
- **发布时间**：这几篇讨论都发在 12 月 11 日 UTC。[TensorFlow 讨论](https://news.ycombinator.com/item?id=50860741)对应的 [Google 原文](https://developers.googleblog.com/whats-new-in-tensorflow-222/)标为 12 月 9 日。[预训练讨论](https://news.ycombinator.com/item?id=50847451)对应的[署名区](https://alignment.anthropic.com/2026/pretraining-misalignment/)也写 12 月 9 日，目录只标到月。[风险评估讨论](https://news.ycombinator.com/item?id=50850547)对应的[公告](https://www.anthropic.com/news/risk-report-updates)标为 12 月 10 日。另有 [Astra 讨论](https://news.ycombinator.com/item?id=50857431)指向 [OpenAI 的发布页](https://openai.com/index/introducing-gpt-6-3-astra/)。
- **局限**：只用发帖日回看同日发布的原文会漏掉前三篇关联。另有 2 个主帖没有外链，没把它们当作没有讨论价值。这次未比较正文和评论涉及的其他文章。

## 2026-12-12 试跑官网原文的讨论查询

- **命令**：`discussions --date 2026-12-11` 按 UTC 发帖日请求搜索结果，比对主帖外链和本地已有的官网原文。再次查到 51 帖，其中 4 帖指向 4 篇已收原文，与前面逐篇核对的帖子编号和链接一致。查询前后本地库校验值一致。
- **翻页**：用 12 月 10 日的[同类查询](https://hn.algolia.com/api/v1/search_by_date?tags=story&numericFilters=created_at_i%3E%3D1796860800%2Ccreated_at_i%3C1796947200%2Cpoints%3E%3D50&hitsPerPage=30)把每页上限临时调到 30，连续三页分别读到 30、30、4 帖，共 64 个不同的编号，全部符合日期和分数要求。
- **限制**：主帖标题可以和原文不同。只按去掉跟踪参数的原文地址比对，保留版本锚点。多帖讨论同一篇原文时分别列出热度，未关联的帖子不进入这个查询的输出。空响应、跨页重复、总数变化或顺序异常时提示没能核实，不把部分结果当成完整结果。

## 2026-12-12 用主帖链接反查本地仓库

- **怎么试的**：运行 `discussions --repositories --date 2026-12-10`，按 UTC 发帖日查至少 50 分的主帖。同时核对本地 GitHub 日榜、新仓库搜索和论文榜共 110 个不同的仓库名。把之前按每页 30 帖取得的三页结果再跑一遍，比对帖子编号和外链，回放前后采集库的校验值一致。
- **结果**：64 帖里有 3 帖匹配，分别是 [Qwen-SVG](https://news.ycombinator.com/item?id=50837516)、[iDroid](https://news.ycombinator.com/item?id=50833569) 和 [Universal Brain](https://news.ycombinator.com/item?id=50832741)。两次得到相同的对应关系。三者都在 12 月 12 日的新仓库搜索中，Qwen-SVG 还对应 12 月 11 日上榜、12 月 9 日发表的论文。
- **发现的问题**：iDroid 讨论在 Android 上运行 iOS，仅凭跨站出现就推荐会混入无关项目。命令只列线索，不影响日报。同一榜单日只看最新一次论文记录，仓库同名却有不同编号时单列疑点。

## 2026-12-12 用单帖命令核对正文和评论

- **怎么试的**：`./news thread --id 50856699` 只读取 [Crush 讨论](https://news.ycombinator.com/item?id=50856699) 当前页。12:09:06 UTC 读到主帖 244 分，标注 146 条评论，实际提取到 146 条评论正文。输出 5 个仓库名、7 个不同的 GitHub 地址。采集库校验值未变。
- **逐条核对**：另行核对 7 个链接及涉及的 5 条评论。主帖指向 [Crush 发布](https://github.com/charmbracelet/crush/releases/tag/v1.0.0)，正文和一条评论都指向仓库首页。[issue 928](https://github.com/charmbracelet/crush/issues/928) 只在评论出现。GitHub 记录的创建日为 2025-08-30，关闭日为 2026-12-11，均按 UTC。发布日为 2026-12-10，与发帖日也不同。
- **判断边界**：同页还提到 [OpenCode 的 PR](https://github.com/anomalyco/opencode/pull/68406)，核对时仍开放。[Shoe](https://github.com/gobijan/shoe) 的公开简介只说明它是终端和复用工具，AI 相关性没能核实。按仓库归组保留原链接和出处，主帖热度只列一次。评论分数没能核实，不进日报。
- **离线复核**：另回放 14 份已读的讨论页。在没有显示评论总数的页面保留未知，评论正文数与标注不一致或有下一页时单独提醒。页脚的 GitHub 链接未被当作讨论内容。

## 2026-12-12 V2EX 首页换帖和回复锚点

- **怎么试的**：对照同日两份 [V2EX 首页](https://www.v2ex.com/)，页脚站点时间分别为 06:50 和 13:22 UTC。只取主列表的主题链接，分开比较完整地址和主题编号。
- **结果**：两份页面各有 50 个不同主题，按完整地址有 35 个后来才看到，按编号只有 13 个。共同出现的 37 个主题中，22 个只有链接末尾的回复数不同。
- **核对旧帖**：第二份才出现的[浏览器翻译扩展讨论](https://www.v2ex.com/t/1263595#reply39)有 39 条回复，结构化数据标明发帖时间是 2026-12-10 05:26:35 UTC，与网页按东八区显示的时间一致。新进入首页不等于刚发帖。
- **全站统计**：页面累计主题数从 1264109 变成 1264178，增加 69。只看首页不能数全站新帖，总数变化也不能直接当成发帖量。

## 2026-12-12 讨论中的反馈仓库和其他项目

- **试跑**：打开[翻译扩展讨论](https://www.v2ex.com/t/1263595#reply39)，主帖链接没有 GitHub 地址。39 条回复里有 5 个不同 GitHub 地址，逐项核实了链接和用途。未核实各条回复热度。
- **归属**：[反馈仓库](https://github.com/beyond-translate/feedback)根目录只列出 `.github`，下层只见反馈模板目录。回复中的[问题列表](https://github.com/beyond-translate/feedback/issues)、[里程碑](https://github.com/beyond-translate/feedback/milestone/1)、[字幕翻译问题](https://github.com/beyond-translate/feedback/issues/2)和[文本翻译问题](https://github.com/beyond-translate/feedback/issues/5)都指向这里。另一个[词典仓库](https://github.com/crimx/ext-saladict)是回复者举的交互示例。没有依据把这两个仓库当成主帖产品的源码。
- **漏项**：用现有仓库链接识别规则试读这批地址，认出了仓库首页和两条具体问题，没认出问题列表和里程碑。里程碑页标题是 0.1.7，仅凭它不能确认版本发布。

## 2026-12-12 从 V2EX 单页保留线索出处

- **试跑**：用 `./news thread --site v2ex --id 1263595` 只读指定主题页。用网页标题、发帖时间和规范地址核对结构化数据。39 条回复与页面标注一致，5 个 GitHub 链接的楼层与手工检查相符。没有自动打开外链。
- **离线核对**：用已读的 5 份主题页回放，包括无回复、附言和有回复的页面。主帖、附言和回复分开标注，回复数不符或另有分页时提示覆盖范围。发现一条[最新版本入口](https://github.com/khalil-wei/ClipShelf/releases/latest)，另行打开后指向 ClipShelf 0.6.0。地址没有固定版本号，按动态入口显示。
- **边界**：仅在这个单页命令中试列问题列表、里程碑和最新版本入口，未改动其他平台的匹配范围，不写入日报。

## 2026-12-12 核对即刻产品发布会与产品安利社的关系

- **出处**：从[圈子内的介绍帖](https://m.okjike.com/originalPosts/64a3e0be71578c0921e21977)核实圈子编号与清单中的产品安利社一致，发帖日期是 2023-07-04（UTC）。帖中关于每日第一名的说明限定在测试期间。
- **交叉核对**：沿原帖中的链接，在未登录的 Chrome 查看[服务介绍](https://h5.ruguoapp.com/jk-services-intro/product-launch-event)。页面说明产品发布需要提交材料、审核和付费，产品会在发布会广场展示。没有提交材料或开通服务。不能把圈子里的普通分享一概当成付费发布。
- **时效**：[今日发布会](https://h5.ruguoapp.com/jk-product-launch-event/today)直接请求只有网页框架。独立浏览器打开两次，都只显示页面名称、探索产品和刷新提示，没有读到具体产品、日期或排名。清单中关于是否仍每天发布的疑问没能核实，也不能由此判断没有产品发布。

## 2026-12-12 在 OpenAI 开发者社区试查 GitHub 链接

- **怎么试的**：从官网库里的社区公告找到 [Agents API 和托管沙箱](https://community.openai.com/t/introducing-the-agents-api-and-hosted-sandboxes/1396481)，对照这一个公开主题的网页、网页中的结构化数据和[主题数据](https://community.openai.com/t/introducing-the-agents-api-and-hosted-sandboxes/1396481.json)。逐楼比对正文中的 GitHub 链接、发帖时间和赞数。
- **结果**：主帖时间按秒为 2026-09-10 20:54:46 UTC，与公告订阅相同。主帖 11 赞，7 条公开回复共 26 赞。唯一出现的 GitHub 链接在主帖，指向 [openai/codex](https://github.com/openai/codex)，已核对公开仓库。这是相关项目入口，不能据此认定有版本发布。
- **容易数错的地方**：楼号依次是 1、3、4、6、7、8、9、10。主题数据的 `posts_count` 是 8，`reply_count` 是 2，`highest_post_number` 是 10。网页实际可读的 7 条回复与 `answerCount` 一致，不能把最大楼号或 `reply_count` 当回复总数。缺号原因没能核实。

## 2026-12-12 用单帖命令复核开发者社区公告

- **联网**：运行 `./news thread --site openai --id 1396481`，只读上次试过的公开主题页。主帖时间、11 赞、本页 7 条回复、主帖中的 1 个仓库链接都与之前逐楼对照的结果一致。命令不请求用户贴出的网址。试跑前后采集库校验值相同。
- **分页**：另打开[一条较新的公告](https://community.openai.com/t/1429732)。网页的回复数标记和本页读到的回复正文都是 18 条，但还有下一页。回放时能正确提示只核对了当前页。没能核实整帖回复数，也不能因为这页没有找到 GitHub 链接就排除整帖。
- **离线检查**：用合成主题核对回复出处和对应赞数。楼号有间隔时沿用原编号，重复或地址对不上时报错。正文之外的链接不计入。没有改动论坛公告的采集范围。

## 2026-12-12 在 Grok 论坛指南中查 GitHub 线索

- **怎么试的**：从[指南列表](https://forum.cursor.com/c/guides/20)挑了[远程 MCP](https://forum.cursor.com/t/remote-mcp-with-oauth-in-grok-bot-the-checklist-that-made-it-work-for-us-a-template-to-try/179353)、[技能开销](https://forum.cursor.com/t/making-grok-bot-skills-cheaper-and-more-reliable-eight-measured-tricks-plus-what-native-support-could-do/178929)和[编程 agent 的 token 使用](https://forum.cursor.com/t/a-map-of-where-your-coding-agents-tokens-actually-go-200-tools-patterns-and-setups/166868)。只读这 3 个公开主题页。远程 MCP 这页除主帖外只看到编号 5 的一条回复，没能核实缺号原因。
- **链接**：只有 token 使用这篇出现 GitHub 仓库，项目卡片的来源和标题各链接一次，去重后是同一个 [QuesmaOrg/awesome-ai-tokenomics](https://github.com/QuesmaOrg/awesome-ai-tokenomics)。已核对仓库和 [README](https://github.com/QuesmaOrg/awesome-ai-tokenomics/blob/main/README.md)，是定价、用量测量和优化工具的资料清单，不能算成两个项目或两次推荐。
- **时间**：[主题数据](https://forum.cursor.com/t/a-map-of-where-your-coding-agents-tokens-actually-go-200-tools-patterns-and-setups/166868.json)标注该主题创建于 2026-07-28 14:08:30.978 UTC，主帖创建于 14:08:31.055 UTC。网页上的主题时间和首帖时间分别对应这两个字段。按秒比较时会相差一秒，不能因此判为不同帖子。

## 2026-12-12 试跑 Grok 论坛单帖命令

- **联网**：`./news thread --site grok --id 166868` 读取前面核对过的指南页，卡片中重复的仓库地址只输出 1 次。按页面分别列出主帖时间和主题创建时间。页面没有可核对的回复总数，提示只看到了当前页。本地库校验值不变。
- **对照**：回放 Grok 论坛的 3 篇指南和 1 篇更名公告、OpenAI 开发者社区的 2 篇公告，正文数和 GitHub 链接一致。Grok 样本里只有楼号没有指向回复的链接，保留楼号，不拼地址。另用合成页检查不同回复中同一仓库的出处都能保留，浏览数不会当成赞数。

## 2026-12-12 在 Google AI 开发者论坛试查 GitHub 线索

- **怎么试的**：打开一篇[远程 MCP 功能建议](https://discuss.ai.google.dev/t/feature-request-support-opt-in-repo-scoped-stdio-mcp-servers-agents-mcp-config-json-in-remote-agents/211149)和一篇[反馈入口问题](https://discuss.ai.google.dev/t/bug-report-lack-of-discoverable-or-functional-bug-reporting-channels-for-antigravity-ide-vs-code-extension-broken-product-json-package-json/191483)，只看当页。在这两篇里查可点击的 GitHub 链接都是 0 条。
- **纯文字线索**：后一篇的代码片段实际写有 `github.com/google-antigravity/antigravity-sdk-python/issues/205`，对照[公开仓库](https://github.com/google-antigravity/antigravity-sdk-python)和 [issue](https://github.com/google-antigravity/antigravity-sdk-python/issues/205)确认对应同一反馈，issue 已关闭。关闭状态不能说明产品问题已解决。
- **计数**：后一篇正文区有主帖和 3 条回复，和[主题数据](https://discuss.ai.google.dev/t/bug-report-lack-of-discoverable-or-functional-bug-reporting-channels-for-antigravity-ide-vs-code-extension-broken-product-json-package-json/191483.json)的 4 条发言逐一对应。网页的 `answerCount` 为 2。最后一条只有图片，没有回答标记、分数或回复链接。未读取图片内容，也没能核实这条发言的赞数。

## 2026-12-12 试跑 Google AI 开发者论坛单帖命令

- **联网**：`./news thread --site google --id 191483` 查到主帖和 3 条回复，没有 GitHub 超链接。命令指出主帖有文字地址需要核对，第 4 楼只有图片，没把缺少赞数写成零。网页回答数和实际回复数不同，输出提醒没能核实整帖覆盖。未请求图片或外部项目，采集库校验值不变。
- **边界**：回放 Google、OpenAI、Grok 共 8 个已读主题页，逐一对照公开回复数、可点链接和分页提示。文字地址只提示出现位置，不自动拼网址。另用合成页面核实普通文字回复缺失出处时仍会报错。

## 2026-12-12 同一个仓库在不同社区出现，能否当成同一新闻

- **怎么试的**：把 [OpenAI 社区公告](https://community.openai.com/t/introducing-the-agents-api-and-hosted-sandboxes/1396481)里的仓库入口与 [Hacker News 的 Astra 讨论](https://news.ycombinator.com/item?id=50857431)对照。重新运行单帖命令，14:38:59 UTC 主帖为 1570 分，标注 864 条评论，本页读到 864 条正文。有 1 个 GitHub 仓库链接，出现在[评论里](https://news.ycombinator.com/item?id=50861510)，指向 [Codex issue 63706](https://github.com/openai/codex/issues/63706)。评论得分没能核实。
- **时间核对**：主帖标为 12 月 11 日。评论页和[评论数据](https://hacker-news.firebaseio.com/v0/item/50861510.json)对应 12 月 12 日 01:11:29 UTC。接口里的斜杠是 HTML 实体，按 HTML 解析后与页面链接相同。GitHub 显示该 issue 创建于 2026-11-24，查看时仍为开放状态。帖子热度不能代替问题本身的热度。
- **结论**：两个平台都提到 [openai/codex](https://github.com/openai/codex)，但社区公告指向项目主页，评论指向旧问题。按仓库可找到关联，不能据此认定为同一事件或一次新版本发布。

## 2026-12-12 单独保留仓库线索所在评论的时间

- **问题**：Hacker News 单页输出过去只有主帖的时间。上一轮那条引用 Codex 问题的评论隔天才发，沿用主帖日期会把引用时间提前。
- **复核**：在仓库外回放 12 个不同的主帖页，5 页有指向项目或事件的评论，共 17 条不同的评论，其中 1 条与主帖不在同一日期。对照网页中每个评论编号对应的时间，17 条都一致。命令只读主帖这一页，没有追加请求评论页。
- **处理**：时间跟在评论出处后面，保留网页的时间标注。合成样例还核对了时间缺失、日期不成立和只有日期的情况，均保留出处并提示时间没能核实，不借用主帖时间。

## 2026-12-12 讨论关联沿用官网停收范围

- **问题**：本地保留了旧的更新日志。用同一条链接分别模拟新闻和已停收来源，原来的讨论核对会把两个来源都列出来。现在只关联仍符合官网规则的原文。如果只有停收内容，直接提示没有可核对的原文，省去联网查询。
- **复核**：只读回放 12 月 11 日的 51 篇 Hacker News 主帖，命中的 4 篇原文与原结果逐条一致，包含风险报告和介绍 TensorFlow 新版本的博客。再把试跑库中仅属于排除范围的 1,984 条不同链接逐一构造成模拟主帖，命中 0 篇。没有为这些模拟主帖访问网页。

## 2026-12-13 从主帖直接找尚未上本地榜单的仓库

- **实测**：05:52:36 UTC 查询前一天至少 50 分的主帖，37 篇中有 10 篇直达 GitHub，涉及 8 个仓库名。用相同响应核对本地已有的 110 个仓库名，匹配 0 篇。只反查已知仓库会漏掉这些线索。
- **逐帖核对**：[abc 猜想](https://news.ycombinator.com/item?id=50867875)、[沙努埃尔猜想](https://news.ycombinator.com/item?id=50869920)和[奇数点的 ζ 函数值](https://news.ycombinator.com/item?id=50870425)都指向 openai/math。核对仓库目录，分别对应不同的手稿文件。[仓库说明](https://github.com/openai/math/blob/main/README.md)明确提到验证进度不一。不能合并成一次发帖或将标题当作已验证的研究结论。
- **独立核对**：`discussions --github-links` 只读主帖查询，保留仓库首页及具体事件，无需本地快照，不跟随外链，不进入日报。回放 12 月 10、11、12 日的 64、51、37 篇主帖，分别取到 4、3、10 条，逐条与原始地址和帖子编号一致。再联网查 11 日，过线主帖已变成 56 篇，直达 GitHub 的仍是原来 3 篇。查询前后试跑库校验值相同。

## 2026-12-13 Hacker News 讨论沿用官网已核实的同一篇原文

- **实测**：在有原文核对记录的试跑库副本中，重新查询 12 月 10 日发帖、至少 50 分的主帖。两页共 68 篇，3 帖分别指向 3 篇已收原文。[Gemini Transcribe 讨论](https://news.ycombinator.com/item?id=50841026)直接链接 Google 博客。打开主帖，地址、发帖时间、587 分和 296 条评论均与本次查询相同。查询前后库文件校验值一致。
- **展示**：沿用官网采集时对新闻卡片、跳转目标、原文标题和日期的核对结果。上述讨论只显示一篇原文，列出 Google 和 DeepMind 两个出处。Google 原文的结构化发布时间为 17:00:00 UTC，DeepMind 订阅时间为 17:06:40 UTC，只展示双方核实一致的日期。讨论时间单独保留。查询不跟随主帖外链。
- **回放**：用已核实的两个地址分别模拟发帖，得到 1 篇原文和 2 条各自带热度的讨论。跳转指向别处时分开展示。同名但锚点不同的地址没有匹配。用历史库中已排除的 1984 个地址模拟发帖，均未重新出现。

## 2026-12-13 回查没有主帖外链的讨论

- **按编号对照**：再次查询 12 月 11 日 UTC 发出、至少 50 分的 Hacker News 主帖。上次的 51 个编号都还在，本次有 56 个。多出的 5 个中有 2 个没有外链。没能核实它们何时达到分数线。
- **单帖试跑**：用 `thread` 打开其中的[软件工厂讨论](https://news.ycombinator.com/item?id=50859956)。主帖于 12 月 11 日 22:04:24 UTC 发出。12 月 13 日 06:30 UTC 实读为 94 分、130 条评论，本页读到 130 条评论正文。主帖没有外链，正文也没有可点击的 GitHub 链接。
- **项目来自评论**：[这条回复](https://news.ycombinator.com/item?id=50872302)标注时间为 12 月 13 日 02:41:55。单独打开核对，链接指向 [Shpigford/nurb](https://github.com/Shpigford/nurb)。仓库公开，README 介绍用自然语言辅助设计 3D 打印零件，属于 AI 应用与工具。没有安装。评论分数没能核实，不能把主帖分数算给项目。
- **遗漏范围**：在本机已有的 GitHub 和论文榜快照里按仓库全名没有命中。另一条评论指向筛选过的问题列表，没有具体问题编号，按现有规则没计为事件。仅对照主帖外链或同日评论都会遗漏上面的项目。

## 2026-12-13 单独列出没有主帖外链的 Hacker News 讨论

- **试跑**：用 `discussions --text-posts` 回放 12 月 10、11、12 日的公开查询响应。按发帖日分别有 68、56、37 个至少 50 分的主帖，其中未提供主帖外链的分别有 4、4、1 个。逐条核对编号、分数、评论数和发帖时间，按分数排列，均与原响应相符。
- **边界**：只查主帖列表，不因没有外链而推断正文或评论中没有项目。每帖附上 `thread` 单页命令供另行核对。不自动访问评论区、不读写本地库、不把未筛选的讨论纳入日报。外链字段格式异常时返回失败。

## 2026-12-13 用无外链主帖核对教学仓库和新项目的区别

- **实测**：从上面的列表挑选 [AI 技术书讨论](https://news.ycombinator.com/item?id=50854831)，单独打开该页，主帖 356 分，页面标注和实际读到的评论都是 146 条。单独打开[提及 minGPT 的回复](https://news.ycombinator.com/item?id=50855899)，时间、链接和所属主帖与页面一致。评论分数没能核实。
- **核对**：目标是 [karpathy/minGPT](https://github.com/karpathy/mingpt)。GitHub 显示仓库公开、没有正式归档，作者在 README 中于 2023 年 1 月注明已处于半归档状态。这是用于理解训练与推理的模型教学实现，未计入新工具。评论区另有 Gist 和 GitHub Pages 链接，未从这些地址推断仓库。

## 2026-12-13 核对 Hacker News 滚动一天的主帖数

- **怎么查**：用[公开查询](https://hn.algolia.com/api/v1/search_by_date?tags=story&numericFilters=created_at_i%3E%3D1797057300%2Ccreated_at_i%3C1797143700%2Cpoints%3E%3D50&hitsPerPage=60)限定发帖时间从 12 月 12 日 06:35 UTC 起至 13 日 06:35 UTC 前，分数至少 50。06:35:25 UTC 收到的完整结果共 33 个不同的主帖编号。逐条核对，12 日有 30 个，13 日有 3 个。
- **对照**：把 05:52:36 UTC 查过的 12 日结果限定在重叠时段，30 个编号相同，其中 22 个分数已变。清单只记这次全站抽样的时间和数量，没能核实长期日均值。未改变按 UTC 发帖日查询的程序。

## 2026-12-13 V2EX 回复中的项目线索保留引用时间

- **回放**：重读已保存的 5 个公开主题页，按楼层逐一对照回复里的 7 处 GitHub 链接和网页时间。翻译扩展讨论的主帖发于 12 月 10 日，5 个链接中有 2 个出现在次日。第 35 楼举例的词典项目和第 36 楼的反馈问题分别标为 12 月 11 日 12:58:58 和 14:38:45 UTC。
- **处理**：单帖查询保留楼层和各自的回复时间，按网页时区换算到 UTC。只看对应回复的时间标记，缺失、冲突、格式不对或早于主帖时标为没能核实。保留同一链接所在的不同楼层。未访问新的讨论或仓库，未用回复时间推断项目发布日期。

## 2026-12-13 间隔一天核对 V2EX 的主题数

- **站点统计**：在 12 月 12 日和 13 日直接读取 [V2EX 首页](https://www.v2ex.com/)，两份页脚都显示 06:50 UTC。右侧累计主题数由 1,264,109 变为 1,264,282，净增 173。不能从累计数变化推算实际发帖量。第二份主列表还能看到编号为 1,264,283 的主题，最大编号也不能当作累计数。
- **主列表**：各有 50 个不同的主题编号。按完整链接有 47 条只见于后一份，按编号仅 28 条。两次共同出现的 22 个主题标题都相同，其中 19 个的回复数和列表时间变了。逐条核对了标题链接中的编号、回复锚点和页面展示的回复数。

## 2026-12-13 核实 V2EX 最新主题的公开接口与时间字段

- **入口**：[公开接口说明](https://www.v2ex.com/p/7v9TEc53)标明[最新主题](https://www.v2ex.com/api/topics/latest.json)无需认证。[API 2.0 说明](https://www.v2ex.com/help/api)另有令牌要求，没有调用。06:51 UTC 匿名读了一次最新主题，39 个不同主题按创建时间倒序，范围从 02:33:48 到 06:45:14 UTC。与刚读过的首页主列表有 11 个编号重合，标题和回复数都一致。
- **问题**：有 5 个主题的 `last_touched` 早于 `created`。打开[游戏演示讨论](https://www.v2ex.com/t/1264236)，10 条回复中的第 8 条时间与 `last_touched` 相同，都是 05:35:58 UTC。首页和第 10 条回复均为 05:45:15 UTC。[ClipHub 讨论](https://www.v2ex.com/t/1264264)有 1 条回复，时间为 05:28:51 UTC，`last_touched` 却和发帖时间同为 05:01:10 UTC。
- **边界**：两个主题的 `created` 和回复数均与详情页一致。没能核实 `last_touched` 的计算规则，不能用它代替最后回复时间。未用最新主题的数量推算全站发帖量。

## 2026-12-13 最新主题中有首页没看到的 GitHub 项目

- **样本**：对照上轮同一分钟读到的 V2EX 首页和最新主题。最新主题的 39 篇主帖中，8 篇正文有可识别的 GitHub 链接，共 8 个仓库名、9 个不同地址。只有 1 篇同时出现在首页主列表。这里统计的是页面链接，没有据此确认全部仓库。
- **打开核实**：抽查 3 个首页主列表没看到的主题。分别对照单帖、仓库与 README。[编程助手讨论帖](https://www.v2ex.com/t/1264248)指向 [talk.md](https://github.com/chuchiring/talk.md)，仓库比主帖早 9 分 51 秒创建。[Mearl 讨论](https://www.v2ex.com/t/1264262)指向的[智能体工具](https://github.com/mearlhq/mearl)已创建超过 40 天。这两帖当时都没有回复。[ClipHub](https://github.com/wefantasy/cliphub)的主要用途是剪贴板管理和本地命令自动化，没能核实 AI 相关性。
- **对照**：按仓库编号和全名核对当时已有的 GitHub 日榜和新仓库搜索样本，3 个都没命中。新帖能带来线索，但无法单独证明仓库刚发布或正在走热。未将这些项目列入清单。

## 2026-12-13 回看当天稍晚才出现在搜索结果里的无外链讨论

- 同一时段按主帖编号复查，12 月 13 日 00:00 至 06:35 UTC 前发出的主帖，首次查询时有 3 个达到 50 分，次日 02:27 UTC 有 13 个，原来 3 个都在。没能核实各帖何时过线。
- [Ask HN 的乐观话题](https://news.ycombinator.com/item?id=50872798)在后一次结果中出现。主帖没有外链。02:28:11 UTC 用单帖命令读到 613 分、1184 条评论正文，与当时页面标注的评论总数一致。分别打开 3 个评论地址核对原链接，再读了所指公开仓库的 README。
- [storytold/autocraft](https://github.com/storytold/autocraft) · [评论 50878360](https://news.ycombinator.com/item?id=50878360)。编程 agent 工具，用模型协助维护者分拣和处理 issue、PR。
- [Niko1221/Strata](https://github.com/Niko1221/Strata) · [评论 50877457](https://news.ycombinator.com/item?id=50877457)。桌面 AI 应用，支持本地对话、编程和图像处理。
- [sfumato-ai/seppia](https://github.com/sfumato-ai/seppia) · [评论 50876205](https://news.ycombinator.com/item?id=50876205)。推理引擎，按项目约定不列为 GitHub 工具候选。
- 两个候选仓库创建时间都早于最近 7 天。没有在本机已有的日榜、新仓库搜索和论文榜快照中找到这两个完整仓库名。抽样范围有限，没能核实评论得分、项目热度是否真实或是否应该收录。

## 2026-12-13 核对项目分享帖里隔天才出现的仓库链接

- 12 月 14 日 02:29:44 UTC，用单帖命令核对 [Ask HN 十二月项目分享](https://news.ycombinator.com/item?id=50880426)。网页标注 168 分、572 条评论，读到 572 条正文。主帖没有外链。
- 77 条评论含有指向具体仓库或事件的链接，共 99 个不同地址，按完整仓库名归为 96 组。另有 2 个个人主页，未计入。按网页标注的日期，13 条含链接的评论发在次日，涉及 18 个仓库名，在这页前一天的评论里都没有出现。
- [12 月 13 日 22:36:44 的评论](https://news.ycombinator.com/item?id=50882338)链接到 [mainplane-ai/mainplane](https://github.com/mainplane-ai/mainplane)。README 介绍在多台自有机器上调度编程 agent。
- [12 月 14 日 02:10:13 的评论](https://news.ycombinator.com/item?id=50884134)链接到 [orbi-build/orbi](https://github.com/orbi-build/orbi)。README 介绍从 GitHub issue 到实现、测试和审查 PR 的流程。
- 单独打开这两条回复，核对主帖、时间、原始链接和公开仓库。两条都符合工具范围。其余的仓库没有逐个核实。评论得分和热度真实性没能核实，不能用主帖分数为各个项目计分。

## 2026-12-13 按评论日期复查较早的 Hacker News 讨论

- 对照前面两条评论和官方公开数据中的 [Mainplane 评论](https://hacker-news.firebaseio.com/v0/item/50882338.json)、[Orbi 评论](https://hacker-news.firebaseio.com/v0/item/50884134.json)，父帖编号、原始链接和 UTC 时间都能对上。单帖命令可加 `--comments-on`，只列指定 UTC 日期的评论链接。仍只读当前页，不打开外链，不写库。
- 回放 572 条评论。当日 432 条含 81 个仓库或事件链接，次日 140 条含 18 个。按日期分组的评论编号和地址都对得上，未筛选时原结果保留。时间缺失、无效或早于主帖时不归入指定日。
- 12 月 14 日 02:33:08 UTC 实跑，页面有 578 条评论，当天 146 条，程序列出 19 个不同链接，逐一与评论中的地址和编号核对一致。新增的[评论](https://news.ycombinator.com/item?id=50884272)指向 [OpenReturn](https://github.com/captaincole/OpenReturn)，README 介绍用 AI 辅助整理报税资料。仅核实项目用途。
- [评论数据](https://hacker-news.firebaseio.com/v0/item/50884272.json)和页面均显示 02:28:36 UTC，但 02:29:44 UTC 读到的整页还没有该编号。没能核实延迟原因。若仅看上次读取时刻之后发布的回复，这次就会漏掉它。

## 2026-12-13 Hacker News 主帖接入统一采集

- 2026-12-14 02:47 UTC，分别用 `./news gather --channel hn --hn-date` 读取 12 月 10 日和 11 日的公开搜索结果，以 UTC 发帖日、读取时至少 50 分为准。前一天两页共 70 帖，后一天一页 57 帖，各有 4 帖未给外链。未请求主帖外链或回复。
- 逐帖核对编号、标题、发帖时间、外链、分数和评论数。与同一试跑库比对，7 帖指向已收的官网地址，3 帖指向本轮 GitHub 采样里的仓库。这里只核对地址，不把每个主帖都当作 AI 消息。
- 按主帖编号保存独立讨论地址，默认查最近两个完整 UTC 日，允许重查指定日期。模拟同一链接有两个讨论、其中一个后来涨分，两帖仍分别保留，分数更新没有重复入库。

## 2026-12-13 V2EX 最新主题接入统一采集

- 2026-12-14 02:49 UTC，用 `./news gather --channel v2ex` 只读一次[公开最新主题](https://www.v2ex.com/api/topics/latest.json)。39 个不同编号，发帖时间从 01:09:46 到 02:48:40 UTC。逐条比对标题、原帖地址、发帖时间和回复数。窗口只覆盖这次读到的主题。
- 有 3 个主题正文提供可识别的 GitHub 项目链接。介绍把 Agent Skill 转成流程图的主题当时没有回复，不能只看回复数。没有跟随外链，没能核实这些仓库的实际功能。程序不保存成员资料和主题正文。
- 用之前已读的另一组 39 个主题回放，能区分 8 个项目链接和 1 个特定版本的链接。模拟回复数变化不会产生新主题。地址与编号不符、主题重复或列表顺序异常时保留原结果并报错。

## 2026-12-13 即刻圈子接入可选的统一采集

- 2026-12-14 03:20 至 03:21 UTC，分别用 `gather --channel jike` 和指定圈子的命令读取[AI探索站](https://m.okjike.com/topics/63579abb6724cc583b9bba9a)与[人工智能讨论组](https://m.okjike.com/topics/55fadac08cc2e30e00e2e42a)公开首页。两页各有 10 张卡片，各 4 张带视频，均只取另外 6 张的短文字摘录。两页第一帖都不是当天样本中创建时间最晚的帖子。
- 逐条比对可见文字、点赞与评论数。另以一次公开请求抽查[首帖原文](https://m.okjike.com/originalPosts/6b1e9039b95a204afeb7f7d2)，编号、圈子、创建时间与文字一致。其他原帖未逐页核实。程序不打开帖子外链和用户资料，不保存作者、评论或媒体文件。
- 按发帖日查看 12 月 8 日至 14 日 UTC，窗口内 10 条，2 条招聘略过，8 条待核对。仅在摘录里提到研究员或讨论工程实践不作为正式发布。离线回放已有的 5 个圈子首页，另模拟计数变化、重复编号、帖子隐去与圈子不符。重复采集按编号更新，不从首页位置推断发布日期或覆盖率。

## 2026-12-13 试接 Grok 论坛公告区时停止

- 打开[公告区首页](https://forum.cursor.com/c/announcements/11)，可见 Announcements 和 Release Discussions。列表最后一列是 Activity。关于 Grok 4.7 的讨论显示 12 月 12 日有活动，不能据此认定当天发帖。
- 2026-12-14 03:45 UTC，本机直接读取同一公开页面返回 HTTP 403。立即停止，没有再请求订阅、主题或其他接口。当前程序能否稳定读取和核实公告发帖时间都没能核实，未接入统一采集。

## 2026-12-13 统一采集可选的 Google AI 开发者论坛

- 2026-12-14 03:47 UTC，用 `gather --channel forum` 试读[最新活动页](https://discuss.ai.google.dev/latest)和页面列出的[新帖订阅](https://discuss.ai.google.dev/latest.rss)。各有 30 个主题，重合 19 个编号。其中一条的两个标题语言不同，只保留编号、地址、标题和分类都一致的 18 条。活动页的最后活动时间可能来自回复，取订阅的发帖时间。仅这一页不能覆盖全部新主题。
- 逐条对照上述字段和页面回复数。[Yeet 项目介绍](https://discuss.ai.google.dev/t/showcase-yeet-trigger-local-antigravity-projects-from-ios-share-sheet-system-translate-open-source-bridge-zero-vendor-relay/213449)的主题页标记发帖时间为 03:36:55 UTC，与订阅一致。只在主帖找到一条 GitHub 项目链接，未从引用、回复或纯文本推测仓库。统一库未保存用户名及正文。
- 初筛保留项目介绍 1 条，3 条技术问题待核对，略过 14 条账号、账单或登录类求助。回放重复采集、标题不一致、时间缺时区、编号冲突、引用链接和更新日志等情况。只试读这一个论坛，未扩大到其他论坛。

## 2026-12-15 用 Computer Use 采集指定社区

- Linux.do、Reddit、Product Hunt 和 Grok 社区论坛在清单的“获取方式”栏标为 `Computer Use`，由 agent 操作获准使用的本机 Chrome 只读采集。
- [Skydive 试跑](../research/browser-collection.md)在已有登录会话中读到了 Linux.do 和 Reddit 的帖子，也读到了 Product Hunt 的产品详情和 Grok 公告区的旧帖。Product Hunt 订阅缺少票数，直接请求 Grok 公告区曾受阻，现有接口保留作补充。标签只指定采集方式，自动采集的稳定性仍待验证。

## 2026-12-15 Reddit 用 Arctic Shift 自动采，登录状态的浏览器作备用

- **定了什么**：Reddit 由程序通过第三方归档接口 [Arctic Shift](https://github.com/ArthurHeitmann/arctic_shift) 自动采集，接进统一采集的 `reddit` 渠道。备用方法是登录状态的浏览器，参考 [ai-news-brief](https://github.com/frankzch/ai-news-brief)（Playwright 加持久登录的浏览器配置）和 [reddit-universal-scraper](https://github.com/ksanjeev284/reddit-universal-scraper)（浏览器扩展在用户登录浏览时收集）的做法。备用方法这次没有实现。
- **怎么采**：照 Hacker News 的做法，按 UTC 发帖日读，按帖子编号更新。默认回看前三个完整 UTC 日，只保留读取时至少 50 分的帖子。只存标题、链接、发帖时间、分数和评论数，不存作者和正文，不请求 Reddit 本身和帖子外链。
- **为什么**：Reddit 的官方 API 已停止受理新申请并将在 2027-03 结束，RSS 已在 2026-11-13 关闭，公开 JSON 要登录。Claude 的 Chrome 扩展也不允许访问 reddit.com。Arctic Shift 是普通的 HTTP 接口，不要账号，换 agent 不受影响。
- **为什么回看三天**：Arctic Shift 在帖子发出时入库，分数和评论数约 36 小时后才更新。前三天里最早的一天分数一定已经更新，较近的两天用来尽早发现已经过线的帖子。
- **没选的方案**：官方 API、公开 JSON 和 RSS 已经走不通。自建 Redlib 要多跑一个服务，还要交出账号 Cookie。reddrix 的反检测抓取属于绕过限制。付费的 redditapis.com 来历没核实。PullPush 的数据停在 2026-10-13。详见[竞品做法里的 Reddit 一节](../research/competitor-methods.md)。
- **和以前决定的关系**：12-14 定过“不再接新渠道”，Reddit 是用户这次明确要接的例外。清单里 Reddit 的获取方式标的是 `Computer Use`（本机 Chrome），现在它成了备用。
- **当时的数据**：2026-12-15 07:27 UTC 实测，r/LocalLLaMA 在 12-12 全天有 98 帖，其中 20 帖至少 50 分。当天的最新一帖发于查询前 10 分钟。 07:35 UTC 首次正式采集 r/LocalLLaMA，12-12 至 12-14 三天共 309 帖，过线入库 61 帖，其中 1 帖和 Hacker News 的主帖指向同一原文。12-14 那天第一次查询超时（HTTP 422），隔 20 秒重试成功，所以程序遇到超时会等 10 秒重试一次，再失败记为缺口。
- **风险**：Arctic Shift 是个人维护的免费服务，维护者说不能保证 2027 年 1 月和 3 月之后还能继续入库，12-08 起不再收 NSFW 内容。它失效时改用备用方法，备用方法依赖用户的 Reddit 登录状态和 agent 的浏览器控制能力。

## 2026-12-15 Reddit 版块名单

- **定了什么**：用户让 Claude Code 拟名单。选了 9 个版块，写在[社区清单](../sources/communities/communities.md)的“Reddit 版块”里：r/LocalLLaMA、r/singularity、r/OpenAI、r/ClaudeAI、r/GeminiAI、r/StableDiffusion、r/ClaudeCode、r/codex、r/opencode。清单里 Reddit 一行的获取方式也按当天的决定改成了 Arctic Shift 接口，本机 Chrome 作备用。
- **候选从哪来**：四个竞品的配置（reddit-ai-trends、tech-news-digest、ai-news-brief、Horizon），按项目范围补的编程 agent、MCP、提示词和应用类版块，以及在 Arctic Shift 里按产品名前缀查到的版块。共 43 个。
- **怎么筛的**：沿用[筛选标准](../source-screening-criteria.md)的思路，换成适合版块的量法。
  - 活跃：看一天里有没有帖子过 50 分。43 个候选都读了 12-11，入围和边缘的 16 个又读了 12-09。12-11 是 GPT-6.3 Astra 发布日，12-09 是普通工作日。
  - 对口和重复：读各版块过线帖的标题来判断。社区按“整站读、逐帖判断”来采，所以夹有闲聊的版块也收，交给后面的判断步骤过滤。
- **没选的**：
  - 没有或几乎没有帖子过线（12-11 过线数 0 或 1）：r/MachineLearning、r/mcp、r/AI_Agents、r/LLMDevs、r/LangChain、r/Rag、r/PromptEngineering、r/ChatGPTPromptGenius、r/ChatGPTCoding、r/cursor、r/grok、r/GrokBot、r/GithubCopilot、r/opencodeCLI、r/modelcontextprotocol、r/ollama、r/openclaw、r/Bard、r/AgentsOfAI、r/MCPservers、r/GoogleAntigravityIDE。r/AIToolTesting、r/AgentSkills、r/GeminiCLI 当天没有帖子。把线降到 20 分，r/mcp、r/AI_Agents、r/PromptEngineering、r/LLMDevs 一天也只有 1 到 4 帖。
  - 不对口：r/ChatGPT 的过线帖多是玩笑图和闲聊。r/vibecoding 多是个人作品展示。r/accelerate 两天各有 26 和 34 帖过线，但口号和表态类的帖子多，题材和 r/singularity 相同。r/ArtificialInteligence 的过线帖多是政治话题和玩笑。
  - 题材和已选版块相同、量更小：r/LocalLLM（8 帖过线，r/LocalLLaMA 29 帖）、r/Anthropic（7 帖，r/ClaudeAI 22 帖）、r/artificial（2 帖，都在其他版块出现过）、r/comfyui（3 和 6 帖，话题和 r/StableDiffusion 重合）、r/DeepSeek 和 r/Qwen_AI（各 3 到 4 帖，两家的发布 r/LocalLLaMA 已有）。这一组按完全相同的标题或链接算，重合不到 80%，是按题材判断放弃的，可以加回来。
- **代价**：MCP、提示词和 agent 框架在 Reddit 上没有够热的版块，这几类靠 GitHub 渠道覆盖。
- **当时的数据**：07:54 至 07:59 UTC 按默认方式正式采集，9 个版块 × 3 个发帖日（12-12 至 12-14）。27 次读取里有 2 次查询超时，单独重跑后补上，没有缺口。共入库 379 帖，其中 r/singularity 100 帖、r/LocalLLaMA 61 帖、r/codex 51 帖。一次默认运行约 45 次请求，用时约 5 分钟。

## 2026-12-15 Linux.do 由 agent 在本机 Chrome 翻页，写成文件再由程序入库

- **定了什么**：Linux.do 继续由 agent 操作本机 Chrome 只读采集。每次读“当天热门”约 12 页，把读到的主题写成一个文件，由 `./news gather --channel linuxdo --linuxdo-file 文件` 校验后入库。只保留点赞不少于 50 的主题。步骤见[采集方法](../sources/communities/how-to-collect-linuxdo.md)。
- **为什么**：第一次试采只读了一页 50 帖，用户觉得太少。实测翻 12 页能拿到 600 帖，按点赞不少于 50 筛出约 100 帖，和 Hacker News 的量相当。榜单不严格按点赞数排，所以要读够页数再筛。
- **为什么写成文件再入库**：agent 读到的内容不直接写库，由程序核对地址、编号、时间和计数后再保存，做法和 X 一样。换 agent 时只要它能照方法文档读页面、写出同样格式的文件。
- **没选的方案**：让程序借用浏览器的 `cf_clearance` Cookie 自动请求，要读取用户浏览器的 Cookie。用 Telegram 转发频道，没有点赞和回复数。伪装浏览器指纹属于绕过限制。详见[竞品做法里的 Linux.do 一节](../research/competitor-methods.md)。
- **依赖**：要有能操作本机 Chrome 的 agent，用户要先在这个 Chrome 里通过 Cloudflare 验证并保持登录。这条渠道不能无人值守，所以不在默认采集里。请求用的是用户的登录账号，每次只读约 12 页，两次请求间隔 1.5 秒。
- **和以前决定的关系**：12-14 定过“不再接新渠道”，这是用户明确要接的第二个例外，第一个是 Reddit。
- **当时的数据**：2026-12-15 08:11 UTC 读 12 页共 600 个主题，发帖时间从 12-14 07:34 到 12-15 07:10 UTC。点赞不少于 100 的 36 帖，不少于 50 的 102 帖，不少于 30 的 181 帖。带“人工智能”标签的 269 帖。

## 2026-12-15 Product Hunt 由 agent 在本机 Chrome 读日榜，写成文件再由程序入库

- **定了什么**：Product Hunt 照 Linux.do 的做法接进正式库。agent 在本机 Chrome 里读太平洋时间已结束那天的“全部发布榜”，把票数不少于 50 的产品写成文件，由 `./news gather --channel producthunt --producthunt-file 文件` 校验入库。步骤见[采集方法](../sources/communities/how-to-collect-producthunt.md)。
- **为什么读这个页面**：首页的“今天”榜票数还在变，“昨天”只显示前 5 名。按天的历史日榜能看到已结束那天的最终名次和票数。日榜默认的“Featured”页签是编辑精选，12-14 只有 17 项，“All”页签按票数给全部发布排名，过线的有 25 项，所以用“All”。
- **怎么证明没漏**：“All”页签滚动加载，加载顺序不按名次，同一产品还可能渲染两次。实测名次严格按票数排，所以要求文件里的名次从 1 连续到第 k 名，并记下第 k+1 名的票数；它低于 50，就说明过线的产品已全部收到。
- **没选的方案**：官方订阅程序能直接读，但没有票数和名次，发布日期跨好几周，排不出当天的榜。首页的“今天”榜在一天结束前票数还在变。
- **依赖**：同 Linux.do，要有能操作本机 Chrome 的 agent，不能无人值守，不在默认采集里。读这个页面不需要登录。
- **和以前决定的关系**：12-14 定过“不再接新渠道”，这是用户明确要接的例外，和 Reddit、Linux.do、Arena 同一批。
- **当时的数据**：2026-12-15 08:33 UTC 读太平洋时间 12-14 的“All”页签，当天名次排到 359。票数不少于 50 的 25 项，第 26 名 40 票。入库后筛选结果：保留 22，略过 3 个和 AI 无关的产品。

## 2026-12-15 Grok 社区论坛按栏目订阅自动采集

- **定了什么**：Grok 社区论坛由程序直接读四个栏目的订阅：Announcements（含子栏目 Release Discussions）、Discussions、Guides、Showcase。接进统一采集的 `forum` 渠道，记为 `forum/grok`。`--channel forum` 现在默认采 Google AI 开发者论坛和 Grok 社区论坛两个，可用 `--forum google` 或 `--forum grok` 只采一个。
- **为什么按栏目**：2026-12-15 分类数据显示一周约 300 个新主题，其中 Support 220 个（Bug Reports 204 个）、Ideas 54 个（功能请求 47 个），多是个人故障和功能愿望。当天热门 50 帖里 46 帖是 Bug Reports，点赞 0 到 2，按热度筛几乎留不下东西。四个栏目一周约 30 个新主题，其中 Showcase 的 Built for Grok 多是 MCP、技能和扩展，属于项目范围。
- **栏目过滤条件**：不收 Support（Bug Reports、Help）、Ideas（Feature Requests、Feedback）、Account & Billing、Meta。Showcase 下的 Extension Verification 是发布者申请认证扩展，也不收。标明更新日志的主题按 AGENTS.md 不收。
- **怎么读**：每个栏目读一次订阅，每份约 25 条，按发帖时间倒序。订阅里有发帖时间、栏目名、主帖正文和帖数，程序取帖数算回复数，只从主帖正文（不含引用）里记 GitHub 链接，不存正文和用户名。Showcase 一周约 24 帖，25 条能覆盖约一周，每天采一次不会漏。
- **公告和发布讨论分开看**：待定里原建议“按网页分类区分，发布讨论只作社区线索”，这次按此实现。Announcements 栏目在筛选里归为“保留”，原因写“官方公告”；Release Discussions 按普通论坛讨论处理，归入待核对。
- **没选的方案**：照 Google 论坛读最新活动页加新帖订阅，一次只覆盖几个小时，Grok 论坛一天约 40 个新主题会漏掉大半，而且多数是故障报告。读当天热门，理由见上。用本机 Chrome 采：这次程序直接请求能读，不需要；被拦时再用本机 Chrome 补采。
- **当时的数据**：09:11 UTC 试读分类数据和当天热门，09:14 UTC 正式采集，4 次请求都成功。四个栏目订阅共 100 条，留下 98 个主题：Announcements 12、Release Discussions 13、Discussions 25、Guides 25、Showcase 23（Built for Grok 22、Built with Grok 1）。最新一条公告是 11-30 的更名公告。最近 7 天的 28 个主题里，筛选保留 11 个带 GitHub 链接的 AI 工具展示，其余待核对。

## 2026-12-16 即刻保留公开帖子的完整文字

- **定了什么**　用户要求即刻采集保存帖子全文。仍按原有圈子、公开首页和帖子筛选条件收集。核对页面可见文字后，将完整正文连同段落和原始链接写入 `channel_bodies`。不跟随外链，不保存作者资料、评论内容或媒体文件。
- **为什么**　即刻没有独立标题，之前把开头 100 个字符当成标题，其余文字没有入库。用户截图里的[科技圈大小事原帖](https://m.okjike.com/originalPosts/6b20c91b65bca2672794fbbd)整理空白后有 225 个字符，旧记录在 “co” 后就断了。只加宽卡片无法恢复后半段。
- **怎么读**　标题仍用短摘录，悬停卡片和阅读详情优先显示完整帖子，长文可滚动。旧记录只有摘录时标明「仅存摘录」。同一帖子再次采到时沿用原编号和首次发现时间，补入正文。第一遍判断沿用统一的素材长度上限和重判规则。
- **没选的方案**　逐个打开原帖会增加请求。公开首页已经带有文字，采集程序会对照卡片可见内容，核对不通过就报告失败。此次没有批量回填正式库。
- **试跑**　用单独的临时目录读取[科技圈大小事首页](https://m.okjike.com/topics/597ae4ac096cde0012cf6c06)。10 张卡片中 9 条入选，9 条都有独立正文。抽查[最长一帖](https://m.okjike.com/originalPosts/6b1d6b8ab95a204afe995390)，入库正文含换行共 3,987 个字符，与原帖文字逐字一致。截图那条不在本次首页，另外用核对过的公开原文做单条预览，验证悬停卡片和阅读详情都能读到末尾。

## 2026-12-20 社区入选和看不出都补正文再复核

按[正文复核流程](../sources/communities/review.md)处理模型初筛 V 和 ?。仅凭标题会误收内容，单独处理 need_more 又会漏掉已选内容。另取 5 条标记需补材料的 L 在副本中复核，其中两条仍为 L，三条没有正文。正式库和初筛库保持不动。

采用含备用信源的对照试跑库，按 12 月 14 至 20 日 UTC 素材取样。12 月 20 日本机入库共 686 条原始记录。初筛模型入选 218 条，看不出 40 条，共 258 条。其中 208 条取得主帖、原文或其他可读材料，通过本机已配置的 API 完成复核。初筛 V 中，132 条保留，31 条改为 L，3 条为 M，6 条为 O，8 条为 ?，另有 38 条无正文而沿用初筛。初筛 ? 中，10 条改为 V，8 条为 L，1 条为 M，4 条为 O，5 条为 ?，另有 12 条无正文而沿用初筛。

当前入选 180 条，较初筛 218 条净减 38 条。其中 142 条经复核入选，38 条等待正文。缺正文共 50 条，分别为 Reddit 45 条、HN 4 条、Linux.do 1 条。不以评论、图片文件名或无关版本补足正文。Techdirt 的评论也使用 article 标签，Wolfram 的正文在主帖嵌入的笔记本里，Product Hunt 产品页可能换到另一次发布。这些页面要按主帖或发布版本核对。

复核新增 V2EX Pilotlight，正文提供自动化集成和 MCP 细节。移出 V2EX keep-awake-for-ai，正文只有工具名和链接。

| 渠道 | 初筛入选 | 目标 | 完成 | 当前入选 |
|---|---:|---:|---:|---:|
| Reddit | 137 | 156 | 111 | 111 |
| HN | 26 | 32 | 28 | 29 |
| 论坛 | 18 | 22 | 22 | 18 |
| 即刻 | 9 | 14 | 14 | 4 |
| Linux.do | 8 | 12 | 11 | 3 |
| Product Hunt | 12 | 13 | 13 | 10 |
| V2EX | 8 | 9 | 9 | 5 |

## 待定


- **Reddit 的分数线和帖量**：分数线暂时和 Hacker News 一样用 50。9 个版块一天约有 150 帖过线，是 Hacker News 的三倍左右。可以保持 50 交给判断步骤过滤，也可以提高分数线或按版块分别设线。建议先保持，等判断步骤跑通后按结果调。只读帖子自带的外链，正文里的 GitHub 链接没有收。

- 讨论里明确写出但不可点击的 GitHub 地址，可忽略，也可按原样单列给人核对。建议先单列，不推测不完整的仓库名，也不将文字引用计入已核实项目数。上面 Google 论坛的 issue 只出现在代码片段里。

- **讨论里没有具体 issue 编号的链接**：可略过问题列表和里程碑，或保留成独立类型用于回查。建议保留原始地址及所在回复，不把列表当成一条 issue，也不把里程碑当成发布页。聚合时区分反馈、举例和主帖项目。

- V2EX 可以按列表显示时间找近期讨论，或另查详情页的发帖时间来数新帖。建议用主题编号去重，另外记录发帖和最后回复时间。否则旧帖有新回复时会被当作新帖，回复数变化还会改变列表链接。

- 按分数查主帖可每天只查前一天，也可回查相邻日期、按帖子 ID 去重。建议保留回查，分数会变，过线可能晚于发布时间。只看首页还会漏掉本次搜索中的大部分帖子。

- 对即刻可只按首页帖子 ID 发现线索，也可等找到公开的时间序列后再作为日更来源。建议先按前者处理并提示覆盖范围，首页顺序和日期跨度都无法证明收全当天内容。

- 这页的 129 条评论都没有显示得分，没能核实哪些是高赞。可只取主帖，也可保留评论中的线索并注明来源。建议保留，评论分数留空，帖子热度只计一次。仅取主帖会漏掉本次的 issue。
