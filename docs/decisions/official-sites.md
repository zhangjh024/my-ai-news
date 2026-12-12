# 决定记录：官网

> 2026-12-09 之前的讨论没有补记，比如各家的放弃清单和待定来源。

## 2026-12-09 日常收集用抓取规则，不让 agent 每次读页面

- **定了什么**：官网的日常收集，有 RSS 的读 RSS，没有的给网站写抓取规则，由程序执行。agent 不负责每天读页面，只负责写规则、修规则，以及读结果做后续处理。
- **为什么**：
  - 竞品都这么做，便宜、稳定。
  - 抓取规则是普通的代码或配置，不依赖任何一个 agent，迁移性最好。
- **没选的**：
  - A：每次都让 agent 把所有页面挨个打开读一遍。最贵、最慢，大多数页面一天里没有更新，同一个页面两次读的结果也可能不一样。
  - B：用通用程序拿页面、比对新旧，变了才交给 agent 读。这是讨论时我先建议的，用户看过竞品的做法后选了 C。
- **当时的数据**：
  - 官网清单有 6 家共 54 个来源，其中 20 个有 RSS，只有 Meta 的论文库必须开浏览器。
  - 竞品做法：AIHOT 给每个列表页写一条 CSS 选择器；ai-news-radar 给静态页面写 Python 抓取脚本；newsnow 一个网站一个适配器；BestBlogs 借 RSSHub。调研过的项目里没有让 agent 读指定页面来采集的。
- **代价**：网站一改版规则就会坏，要做到一条都没读到时报警。
- **试跑**（2026-12-09 晚，在临时目录里做，没进仓库）：
  - 一个约 750 行的 Python 命令行程序，加一份 54 条规则的配置。规则分 6 种通用写法（RSS、CSS 选择器、按日期分块、页面里嵌的 JSON、页面的 Markdown 版、正则），没有一个来源要单独写代码。写规则大约 25 分钟。
  - 54 个来源都抓到了内容，没有被拦的。连跑 4 遍，第 2 到 4 遍都没有误报的新条目。抽查的最新一条和网页一致。
  - 45 个完全正常，9 个有缺陷：日期只到月（3 个）、大部分条目没有日期（3 个）、页面只露出 10 条（1 个）、日期只到年而且顺序不稳定（Google Research 论文库）、要借 r.jina.ai 中转（Meta 论文库）。
  - 竞品规则用上了 4 条，详见 [竞品做法](../research/competitor-methods.md)。

## 2026-12-12 从官网开始实现并按试跑结果调整


用户同意开始开发，按测试结果调整。以下是依据前次试跑和现有清单采用的实现起点。时间是可调整的默认值，尚未安装任何定时任务。

| 事项 | 实现起点 | 另一个选项和取舍 |
|---|---|---|
| 程序和规则 | Python 命令行程序放在 `src/my_ai_news/`，通用规则写在 `config/official-sites.toml`，离线测试放在 `tests/`。网页有覆盖完整的官方订阅时优先读取，否则按页面结构提取 | 每站单写脚本更灵活，重复维护的部分也多。先用共用规则，确实表达不了的单独提出来 |
| 清单由谁维护 | 官网配置是唯一来源，生成现有路径下的 `official-sites.md`，检查生成结果是否一致。保留现有名称、地址、分组和备注 | 也可以继续手改 Markdown，再用名称关联规则。改名、同名或拆分栏目时容易错配 |
| 频率和交付 | 每隔 6 小时收一次，按本机时区每天 08:00 汇总上次出报后的新增，漏跑后补收。先输出本地 Markdown 和运行摘要，调度用 launchd 或 cron，安装定时任务、对外推送另行确认 | 每天只收一次更省请求，但短列表可能被新内容挤满。只给本地文件还不能主动通知，若要主动送达可先选本机通知 |
| 什么算新 | 首次只建基线并预览。之后按稳定条目 ID、规范化原文链接、更新日志的产品和版本或小节锚点依次识别。记录原始链接和内容指纹。检测到标题或已采内容变更时单列为修订。无可靠标识的列为待核对 | 只比日期或标题更简单，遇到置顶、缺日期、标题改动就容易误报。保留首次发现时间，发布日期缺失时留空 |
| 读到哪一步 | 收标题、原文链接、发布日期、来源、分类和页面已有的导语。按清单备注过滤，日报按来源分组，相同原文合并并保留出处。有必要补日期或区分条目时再看公开详情页 | 全量读正文、生成摘要能提供更多上下文，但会增加请求和核对成本。首轮先让人能点回原文 |
| 存什么、存在哪 | 本地 SQLite 存条目、首次及最后见到时间、修订、每个来源的采集结果和出报记录。数据库和日报默认存用户目录 `~/.local/share/my-ai-news/`，试跑用临时目录 | 按天存 JSON 文件更方便翻看，但跨天去重、失败重跑和补报要自己拼历史 |
| 出错怎么办 | 每个来源独立记录。超时和服务端故障有限重试，遇到登录、验证码或限流立即停该来源。解析为空、未翻到已知记录或缺页都在日报中显式标出，保留上次成功位置。其他来源继续。运行出错返回非零状态 | 整批失败会连带丢掉正常来源。静默跳过会把抓取失败误当成没有新闻 |

**先验收一个小样本。** 先跑 OpenAI 新闻总页、Anthropic Newsroom 和 Claude Code changelog，分别检查分类过滤、列表翻页和版本识别。对照网页核对结果，重复运行不重报，模拟改标题、缺页、解析为空和中断恢复。通过后再逐批覆盖其余来源，日报始终列出尚未接入的范围。也可一次接入全部来源，但出错时更难定位。

**特殊页面。** 列表翻到与上次成功记录重叠，排序不稳的论文库按稳定链接比对并注明未覆盖范围。System prompts 要逐个查看模型页的小节。Meta 论文库只尝试公开原页，遇阻就报未核实，不走中转。本轮按仓库里的清单重新实现，保留离线回归测试。

## 2026-12-12 对照网页核实订阅采集

- **OpenAI**：在[新闻总页](https://openai.com/news/)的正文区域找出 8 个不同的 `/index/` 链接，去掉末尾斜杠后都能在[官方订阅](https://openai.com/news/rss.xml)中找到。订阅共 1459 条，无分类 180 条，Startup 33 条。按现有备注过滤后还有一对原文地址相同、发布时间不同的记录，合并后剩 1245 条。用链接去重，不能按时间去重。
- **Claude Code**：[官方订阅](https://code.claude.com/docs/en/changelog/rss.xml)的 15 个版本在[网页](https://code.claude.com/docs/en/changelog)里都有对应的锚点。用版本号识别，保留链接里的锚点。只保留变更说明的开头，供读者判断是否点开。
- **边界**：本次核实了当时页面可见的链接，没能核实两次采集之间的覆盖率。整页解析为空或依赖分类的页面丢失了全部分类时，采集报错。

## 2026-12-12 核对 Anthropic Newsroom 的地址和翻页

- **怎么试的**：读取 [Newsroom](https://www.anthropic.com/news) 给浏览器的文章列表，逐条核对页面正文里的链接。24 条都能对应，其中 2 条使用独立地址，拼接栏目名和文章路径会出错。
- **限制**：页面有 See more 按钮，标明还有文章，没找到普通的下一页链接。本次只读首屏。没有调用隐藏接口或把历史文章当成本次新增。
- **处理**：有公开下一页链接时，逐页查到和上次成功列表有重叠为止。多条记录时只遇到一条置顶旧消息还会继续找。只有按钮时明确提示首屏限制，接不上历史就报可能漏收。用合成页面测试了翻页、重复链接、跨站跳转和缺页。真实站点翻到后续页仍没能核实。

## 2026-12-12 官网命令行首次实跑和重跑

- **实跑**：05:36 UTC 用仓库外的空目录执行采集。OpenAI 新闻、Anthropic Newsroom、Claude Code 更新日志分别留下 1245、24、15 条。数据库有 1284 个不同的原文链接，首次全部作为历史基线。
- **重跑**：关掉进程后用同一目录再次请求这三个来源，条数一致，新增和修订都是 0。SQLite 完整性检查通过。这次只能验证短时间内重跑，不能证明跨天不会漏收。
- **故障检查**：用合成条目模拟顺序变化、改标题、重复原文和写入中断。写入失败时整批回滚，重开数据库后能补回未写完的条目。单个来源访问失败不改上次成功位置。

## 2026-12-12 核实 OpenAI 的其他订阅入口

- **接入**：[部署安全中心](https://deploymentsafety.openai.com/)的订阅有 37 条，[开发者社区公告](https://community.openai.com/c/announcements/6)有 25 条。两个来源各自前面的两条都能在网页找到相同链接。
- **旧地址**：[ChatGPT 与 Codex 更新日志](https://learn.chatgpt.com/docs/changelog)的订阅保留了旧站地址。抽查首条的旧地址，沿公开跳转到清单里的页面，对应版本的锚点存在。215 条里能匹配 205 个锚点，其余 10 条没能核实能否定位到具体小节。保留原始链接。
- **停止项**：The Prompt 首页请求触发验证或登录页检查，已停，没能核实更新情况。未尝试其他入口。该来源仍在清单中，暂不自动请求。其余三个来源用当次响应分别回放两次，均无重复新增。

## 2026-12-12 对照 Anthropic 的文章、开发者博客和版本记录

- [Claude Articles](https://claude.com/resources/articles) 和 [claude.dev](https://claude.dev/) 的订阅分别读到 50、23 条。两者各抽查开头两条，都能在网页找到原文链接。[Claude Platform 更新日志](https://platform.claude.com/docs/en/release-notes/overview) 的 207 个锚点都在网页中。
- [Transformer Circuits](https://transformer-circuits.pub/) 的 59 条原文地址和列表里的日期均能与订阅对上。但订阅只写了更新时间，不能当作发布时间。日报将其标为“更新于”，保留发布日期为空。
- 以上来源逐个用当次响应重跑，均未误报新增或修订。

## 2026-12-12 Google 博客的压缩响应和缺失日期

- **实测**：[Google AI](https://blog.google/innovation-and-ai/technology/ai/) 的订阅有 20 条，都带 AI 标签。首页静态链接没匹配到首条，在[文章页](https://blog.google/innovation-and-ai/technology/ai/new-updates-to-synthid-detector/)核对到一致的发布时间。[Google Research](https://research.google/blog/) 的订阅读到 100 条，开头两条都能匹配网页。
- **修复**：[DeepMind](https://deepmind.google/blog/) 返回压缩内容，直接按 XML 读失败。识别 gzip 并限制解压大小后读到 100 条。另用合成响应核对压缩包截断、解压超限和验证页均会报错。
- **仍有缺口**：[Google Developers](https://developers.googleblog.com/) 的 20 条订阅都没有发布时间，首条在网页上能读到日期。当前保留原文和首次发现时间，未用订阅生成时间补日期。

## 2026-12-12 核实 Google 更新日志和标签过滤

- [Gemini 平台更新日志](https://docs.cloud.google.com/gemini-enterprise-agent-platform/release-notes)网页标题已变，旧名仍出现在订阅中。订阅的 30 个锚点都能在网页找到。页面还提前展示了标为 2026-12-15 的小节，订阅最新一条标为 2026-12-11。没能核实这项预告的实际上线时间，不当作已发布消息。
- [Workspace 更新页](https://workspaceupdates.googleblog.com/)原订阅返回 302，目标使用 HTTP。单独打开[目标的 HTTPS 地址](https://feeds.feedburner.com/GoogleAppsUpdates)，订阅标题和首页开头两条链接一致。清单改记该地址。25 条里按原有 Gemini 标签规则留下 5 条。
- [Google Cloud AI](https://cloud.google.com/blog/products/ai-machine-learning) 的 20 条里去掉 4 条带客户或开发者实践标签的文章。[Antigravity 博客](https://antigravity.google/blog) 的 38 条链接均能在网页找到。以上来源的重复回放均无新增。

## 2026-12-12 Meta 新闻总订阅会挤掉带 AI 标签的消息

- **核对**：[新闻总订阅](https://about.fb.com/feed/)的 10 条中没有一条带 AI 标签。换成清单备注已有的 [AI 分类订阅](https://about.fb.com/news/tag/ai/feed/)，10 条都带 AI 标签，全部能在 [AI 分类页](https://about.fb.com/news/tag/ai/)找到相同链接。地区版 Muse 消息仍有漏标。
- **处理**：维持只收 AI 标签的范围，改用分类订阅，避免总订阅被其他新闻占满。没有把标题提到 Muse 的文章直接算成带 AI 标签。
- **工程博客**：[Engineering at Meta](https://engineering.fb.com/) 的 9 条链接均能对应网页，按清单指出的 ML Applications 和 AI Research 分类留下 5 条。先用这两个分类并排除播客，可能漏掉其他分类里的 AI 实践文章。

## 2026-12-12 对照 Anthropic 研究栏目和研究院的重合程度

- [Research](https://www.anthropic.com/research) 和 [Institute](https://www.anthropic.com/institute) 首屏各读到 24 条。两边最近 20 条里有 7 个相同原文链接，整屏有 8 个相同链接。开头相同，往后各自都有独有文章，保留两个入口。
- 两个列表各有一条文章没有站内路径，但提供了指向其他页面的完整链接。修正了先读站内路径才检查外链的错误。逐条和网页链接比对通过，按页面的研究团队分类。仍只覆盖首屏。

## 2026-12-12 Claude 更新日志按网页翻页

- **实测**：[网页](https://claude.com/changelog)首屏有 20 条，[页面声明的订阅](https://claude.com/changelog/rss.xml)有 49 条，交集却只有 19 条。漏掉的[首条原文](https://claude.com/changelog/dispatch-is-now-retired)可打开，页面标为 2026-12-11。没能核实订阅是暂时滞后还是长期漏发。
- **处理**：按网页的标题链接、日期、导语和产品标签读取。按 View more 打开[下一页](https://claude.com/changelog?page=2)，用第二页的条目模拟上次成功位置。回放实际两页，共取到 40 个不同条目，找到历史记录后停止。只取订阅会漏首条，只取第一页有漏收风险。

## 2026-12-12 区分发布日期、月份和活动日期

- [活动页](https://www.anthropic.com/events)首屏有 10 个不同的活动链接，日期表示举办时间。它们放进活动说明，不当作发文日期。页面有下一页链接。
- [Responsible Scaling Policy](https://www.anthropic.com/responsible-scaling-policy)的版本表列出政策生效时间，下面的更新记录还有风险报告。按页面带日期和锚点的 13 个更新小节采集，避免把生效日期当发布时间。仅替换原有文件、未改页面小节的情况仍可能漏掉。
- [Alignment Science](https://alignment.anthropic.com/) 列表有 96 个不同的文章链接。按前面的月份标题归属，保留到月的精度。三个页面回放均未重复报新。

## 2026-12-12 OpenAI 安全研究和 Signals 首屏核对

- [安全研究](https://openai.com/safety-alignment/)读到 20 个不同链接，都有日期。[Signals](https://openai.com/signals/) 的近期新闻用两种不同标记，按一种标记初次只读到 2 条，逐项对照后修正为 6 条。另有 10 个报告链接，日期只到月。
- Signals 两类共 16 个不同链接、14 个不同标题，既有新闻解读也有报告原文。保留不同的原文链接。两页均有加载更多按钮，当前在日报标明只检查首屏。

## 2026-12-12 核对 DeepSeek 的新闻侧栏与变更小节

- 在[新闻页](https://api-docs.deepseek.com/news/news261113/)的文档侧栏核实 20 个不同链接，逐条对照标题末尾的日期。当前页仍是最新一条，标为 2026-11-13。
- [变更记录](https://api-docs.deepseek.com/updates/)有 23 个日期和 25 个独立变更小节。2026-10-17 同时有搜索接口和模型更新。用小节锚点区分同日更新，日期取自所属日期标题，重复回放未报新。

## 2026-12-12 DeepMind 首篇置顶和重复展示

- [论文列表](https://deepmind.google/research/publications/)首屏有 30 个不同链接，日期按日、月、年排列，页面提供下一页链接。实测日期范围从 2026-03-10 到 2026-11-29。
- [Institute](https://institute.deepmind.com/) 有 18 张文章卡片，按链接去重后为 14 篇。同一文章在不同位置的标题、日期和导语一致。首张卡片日期为 2026-09-16，列表中还能找到 2026-12-11 的文章。不能用首条日期判断是否停更。

## 2026-12-12 论文库和会议列表只核实到首屏

- [Google Research 论文库](https://research.google/pubs/)两次打开首屏，15 个原文链接和顺序都相同。这次没复现旧记录中的乱序，不能证明长期排序稳定。年份筛选器仍显示 2026 年 698 篇，首屏已有标为 2027 年、注明待刊的论文。
- **处理**：按原文链接去重，首次出现的论文单列待核对。期刊年份不能说明哪天发布，直接报新会混入旧论文和预告。[会议列表](https://research.google/conferences-and-events/)有 15 个不同活动链接，举办时间和地点留作说明。两页的翻页按钮都没有可直接跟随的页面地址，日报提示覆盖限制。

## 2026-12-12 Google 两个博客入口有重合

- [Innovation & AI](https://blog.google/innovation-and-ai/) 页面直接提供 10 张带链接的文章卡片，最新日期为 2026-12-10。另有动态加载的 All the Latest 区块，本次没能核实该区块的完整内容，程序在日报里提示。
- 将卡片链接和 [AI 栏目订阅](https://blog.google/innovation-and-ai/technology/ai/rss/) 的 20 条比对，发现[同一篇文章](https://blog.google/innovation-and-ai/infrastructure-and-cloud/global-network/american-farm-bureau-federation-partnership/)，打开原文核对了日期。更正清单中“和上面那个不重合”的备注，保留两个入口，按原文去重。

## 2026-12-12 Antigravity 同一发布在多个产品栏重复

- [Antigravity 更新日志](https://antigravity.google/docs/changelog)共 336 张卡片，全部有不同的页面锚点。56 张带模型发布标识的卡片实际只有 10 个标识，同一标识的标题一致。按发布标识合并，其他变更按锚点区分，留下 290 条。仅按锚点会重复，仅按版本号又可能把不同产品合并。
- [Gemma 更新页](https://gemma.ai/models/releases/)有 31 个带日期的发布小节。每个小节保留自身锚点和该日期下的变更说明，两页回放都没有重复新增。

## 2026-12-12 处理共用一个页面地址的更新日志

- [ChatGPT 版本说明](https://help.openai.com/en/articles/6825453-chatgpt-release-notes)有 250 个日期区块，其中 4 个既没有二级标题也没有三级标题，已核对并用区块内的首段或列表补上。[OpenAI API](https://developers.openai.com/api/docs/changelog) 的 213 条变更分布在 174 天，其中 2026-12-11 同日有 5 条。[Gemini Apps](https://gemini.google/release-notes/) 有 98 个日期区块。
- **实现取舍**：按来源和日期分组，同一天有多项时合并，保存简短预览以及完整小节文字的指纹，链接回实际页面。仅用链接会把不同日期合成一条，按标题又会在改名时误报。测试覆盖同日追加、不同日期共用链接、同日条目换序和导语之外的修改。同日后来补充的新功能会列为修订。

## 2026-12-12 Grok API 更新小节

- [API 更新页](https://docs.grok.com/developers/release-notes)核对到 60 个不同的小节锚点。部分栏目标题只有月份，日期按网页保留月日，只有明确写了年份的部分才合成年月日。
- 首条说明在版本号中间含有可换行标记，按文本片段加空格会改变版本号。改成只在段落、列表等块之间补空格。对照原文和含换行标记的合成样例，版本号保持完整。

## 2026-12-12 对照 Grok 总更新页和产品分栏

- [总页](https://grok.com/product/changelog)有 24 条，15 条 Build、9 条 Bot。逐一核对产品页面声明的订阅，[Grok](https://grok.com/product/grok/changelog/rss.xml) 有 60 条，[Bot](https://grok.com/product/bot/changelog/rss.xml) 有 93 条，[Build](https://grok.com/product/build/changelog/rss.xml) 有 216 条，[API](https://grok.com/product/api/changelog/rss.xml) 有 31 条。共 400 个不同链接，包含总页全部 24 条。未逐一验证历史锚点能否定位。
- **处理**：保留同一个清单来源，读取已列明的分产品订阅，分别验证连续性。用合成样例验证一个分栏断档时，其他栏正常也会报错。整组成功才更新进度，代价是某个分栏失效会推迟同组其他栏的更新。

## 2026-12-12 核对新闻卡片与普通列表

- [Grok 新闻页](https://grok.com/news)有 61 个不同文章链接。只找时间标签能拿到 57 条，会漏掉顶部的 4 张卡片，包括 2026-12-10 的文章。现在分别取卡片和列表中的标题、日期和分类。
- [SpaceXSI 新闻页](https://spacexsi.com/news)的 46 个文章入口中，时间线上的 9 个也出现在列表，保留带完整日期的 37 条。置顶日期为 2026-09-21，排在它后面的文章日期为 2026-10-22。按整页链接集合核对，两个来源都没有遗漏，重复读同一份页面没有新增或修订。

## 2026-12-12 区分 Cursor 博客目录和更新日志

- [博客](https://cursor.com/blog)目录有 12 篇，置顶的 3 篇都在目录中。只取目录，沿用 Customers 排除规则，不把客户轮播、媒体报道和下方更新日志混入。实测带箭头的展开按钮之前没有触发提示，已补上首屏覆盖提示和测试。
- [更新日志](https://cursor.com/changelog)及[下一页](https://cursor.com/changelog/page/2)各有 5 个独立文章链接。用第二页做旧列表、从第一页回放，程序读到第二页后接上旧记录，共有 10 条。这个实验只验证翻页，不代表本轮新发布了 5 条。

## 2026-12-12 实测 Gemini API 日志中的日期

- [Google AI Studio 更新页](https://aistudio.google.com/docs/changelog)把 Markdown 直接放在网页里。读到 162 个不同的日期小节。倒数第二节标题为 2024-03-19，内部编号却写成 `03-09-24`，因此取可见标题日期，保留原页面作为链接，不从编号推算日期或拼接锚点。
- 按天合并列表项，用整节内容判断修订。原页回放没有重报，另用合成样例验证后面的列表项改动也能识别。

## 2026-12-12 追踪 Claude 已有模型的提示词更新

- [总览](https://platform.claude.com/docs/en/release-notes/system-prompts/overview)列了 23 个模型，日期在详情页。首批 6 页有 17 个不同的日期链接。[Claude Fable 5.2](https://platform.claude.com/docs/en/release-notes/system-prompts/claude-fable-5-2)同一天有两段正文，[Claude Sonnet 4.6](https://platform.claude.com/docs/en/release-notes/system-prompts/claude-sonnet-4-6)有 4 个日期。仅比较目录会漏掉同型号更新。
- 每次优先检查新型号，再按队列轮查，一次最多 6 页。按默认频率每天可检查 24 页，把请求分散到多次。旧型号首次读取时只建基线，之后按日期锚点识别新增，正文只参与计算指纹，不落库。合成测试覆盖首次轮到旧型号、新日期、同日改动及验证页中断。失败时不推进队列。

- **后续轮查验证**：按同样的分批上限逐页核对总览列出的 23 个模型，64 个不同的日期锚点都能在各自页面的链接中找到。对这些页面做 8 轮离线回放，库里保留 64 条记录，正文为空，新增和修订都是 0。验证的是页面覆盖和重复读取，尚未观察到线上自然发生的新版本。

## 2026-12-12 Meta Research 的展开列表

- [研究主页](https://research.meta.ai/)首屏 12 张文章卡片去重后有 9 个链接。网页自带的展开列表共有 21 篇，覆盖这些首屏链接。置顶和正文列表共用 3 篇，按文章 ID 去重。最晚日期为 2026-12-11。
- 只解析页面已带的公开数据，校验可见卡片都在结果内。合成测试覆盖复用文章、主题标签引用和卡片不一致；真实页面回放无重报。

## 2026-12-12 核对 Meta 开发者博客的日期和地址

- [开发者博客](https://dev.meta.ai/resources/blog)首屏显示 6 篇，列表卡片不显示日期。网页加载的 171 条记录中，12 条给出了明确的文章地址，覆盖首屏全部链接。另有 159 条没有这个字段，保留覆盖提示，不按短名猜地址。未逐条核实这部分历史文章的现址。
- 用首条记录的创建时间按 UTC 取日期，与[原文](https://dev.meta.ai/resources/blog/build-with-muse-ember-1-1)的日期 2026-12-07 一致。其余记录未逐篇对照，创建日期可能与发布日期有差异。

## 2026-12-12 交叉核对 Muse 博客

- [Muse 博客](https://muse.ai/blog)有 4 篇文章，最近一篇日期为 2026-11-13。其中[关于 Muse 安全设计的文章](https://muse.ai/blog/security-and-safety-for-ai-agents-our-approach-with-muse)也出现在 Meta 研究主页。两份列表与原文标题、日期 2026-09-08 一致。保留两个出处，沿用原文地址合并消息。

## 2026-12-12 Muse Code 版本和日期

- Chrome 打开[更新页](https://dev.meta.ai/docs/muse-code/changelog)，与[官方 Markdown](https://dev.meta.ai/docs/muse-code/changelog.md)核对，33 个版本标题顺序一致。首个版本 1.4.28 显示 2026-12-08，另外 32 个版本标题下未标日期。已改正清单中“页面上没有日期”的备注。
- 按版本识别条目，保留网页锚点和首项摘要，完整小节计算指纹。回放发现 HTML 注释会导致解析失败，已跳过注释。测试确认版本之间不串日期，摘要之外的补充会记为修订。

## 2026-12-12 Meta 论文库不再需要中转

- 直接请求[论文库](https://ai.meta.com/results/?content_types%5B0%5D=publication)，首屏 24 个不同的标题和链接与 Chrome 显示逐条一致。也能直接打开[下一页](https://ai.meta.com/results/?page=2&content_types%5B0%5D=publication)，两页共 48 个不同链接。已更正清单获取方式。
- 普通请求的首条日期为 2026-11-12，Chrome 显示与[论文详情页](https://ai.meta.com/research/publications/unbundling-multimodal-vision-encoding/)均为 2026-11-13。首屏还夹有 2016 年的论文。按原文地址追踪，不采信列表日期，首次出现的链接放入待核对。未使用第三方中转。

## 2026-12-12 补回 Google Developers 的文章日期

- 从官网搜索表单找到[默认列表](https://developers.googleblog.com/search/)和[下一页](https://developers.googleblog.com/search/?page=2)。各有 10 篇，标题和链接合起来与此次订阅中的 20 篇完全一致，都能取到日期和栏目。命令行实测首屏最新日期为 2026-12-10。
- 改读有日期的分页列表，保留清单的官网入口与订阅地址。首次只建首屏基线，下一次找不到足够的旧记录时再翻页。用当次页面模拟翻页，读到 20 个不同链接，日期和栏目均有值。

## 待定

- 是否安装系统定时任务、采用本机通知或其他送达方式。建议先看本地日报，确认内容和漏收提示有用后再开通知。
- 有两处现有文档和这个决定不一致，等上面几项定了再一起改：
  - `docs/source-screening-criteria.md` 的"记录获取方式"一节写着"不给每个网站单独写解析规则"；
  - AGENTS.md 的"默认收集的对象是网页"一节写着"默认做法是打开网页去看"。
- 试跑发现的问题，要在正式版里解决：
  - 至少 9 个来源只读列表第一页（比如 Anthropic 24 篇、OpenAI 安全页 60 篇里露出 20 篇），两次收集之间发得多就会漏。
  - 7 个更新日志类来源没有每条的链接，用"日期 + 标题"拼出来当身份证，标题一改就会被当成新条目。
  - Google Research 论文库每次排序都在变，分不清是新论文还是重新排了序。
