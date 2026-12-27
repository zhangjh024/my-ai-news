# 竞品做法：按问题整理

> 和 [同类项目调研](similar-projects.md) 互补：那份按项目讲，这份按我们遇到的问题讲，每次讨论到一个问题就补一节。

## 阅读页：怎样在侧栏里找信源（2026-12-20）

看了 [@stopslopai 的 10 张侧栏设计图](https://x.com/stopslopai/status/2134237364851740680)。以下只记录静态图能看见的设计，交互规则见[阅读页决定记录](../decisions/general.md)。

- 第 1、6 张把搜索框放在导航列表上方，旁边标出快捷键。阅读页的全局搜索已有快捷键，侧栏里的搜索需要明确写出搜索对象。
- 第 3、9 张用折线连接父子项。读者沿线能看出某个栏目属于哪家公司、哪一类信源。
- 第 5、8 张把数量放在右侧，部分行没有数字。阅读页可以把空间留给有消息的数量，当前选中项即使是 0 也保留数字。

## 官网：现成的抓取规则能复用多少（2026-12-09）

**背景**：官网的日常收集定了用抓取规则（见 [决定记录](../decisions/official-sites.md)）。官网清单的 54 个来源里，20 个有 RSS，不用写规则；剩下 34 个，查了竞品有没有现成的规则。

| 情况 | 个数 | 来源 |
|---|---|---|
| RSSHub 有规则 | 7 | ChatGPT 版本说明；Anthropic Newsroom、Research；DeepSeek News、Change Log；Cursor Blog、Changelog |
| Olshansk/rss-feeds 有规则 | 1 | Claude 的 Changelog（claude.com/changelog）。它也有 Anthropic Newsroom、Research 和 Cursor Blog 的规则，和上一行重复 |
| 官方自己有 RSS，只是不在总页上 | 1 | Grok Release notes：Grok、Grok Bot、Grok Build、API 四个分页各有一个 RSS |
| 有规则，但已经坏了 | 1 | SpaceXSI News：Olshansk 还按 x.ai/news 抓，x.ai 已经跳到 spacexsi.com，它发布的 feed 停在 2026-09-28，官网 10-22 还有新文章 |
| 没人写过 | 24 | OpenAI 3 个、Anthropic 5 个、Google 9 个、Meta 5 个、xAI 2 个 |

**两个可借的项目**：

- [RSSHub](https://github.com/DIYgod/RSSHub)：规则最多，2026-11 还在更新。许可证是 AGPL-3.0：把代码抄进来，我们的项目也得用 AGPL；只把它当成一个单独的服务跑，读它输出的 RSS，就没有这个问题。
- [Olshansk/rss-feeds](https://github.com/Olshansk/rss-feeds)：764 星，2026-12-10 还有推送，许可证 MIT，可以借代码。除了每个网站的规则，还有一套通用的辅助代码：卡片式列表、页面里嵌的数据、日期解析、feed 检查。它的 Anthropic Newsroom、Research 规则要开浏览器（Selenium）。

**其他竞品帮不上**：AIHOT 开源版的 18 个示范来源都是 RSS；ai-news-radar 只做了有 RSS 的几家官方博客。

**试跑时实际用上的**（2026-12-09，只读了规则，自己重写，没有运行别人的代码）：

- 用上了：Olshansk 的 `anthropic_listing.py`（读 Next.js 页面里嵌的 `initialPage.posts`），几乎原样用在 Anthropic 的 Newsroom、Research、Institute 三个来源；`claude_changelog.py` 用在 Claude 的 Changelog；`cursor_blog.py` 的选择器当天还能匹配 18 篇里的 17 篇。
- 坏了：Olshansk 的 `xainews_blog.py`，x.ai/news 对普通请求返回 403，它的选择器在 spacexsi.com/news 上一个都匹配不到。
- 没用上：RSSHub 的规则。

**结论**：竞品规则能省一部分工夫，但大头（24 个）还是要自己写；借来的规则也会悄悄失效，所以不管借不借，都要有自己的自检。

## Reddit：别人怎么拿（2026-12-15）

> 12-23 更新：Arctic Shift 从 12-17 起停止收录，下面写的“可用”已经过时。新的实测见 [Reddit 归档停摆后，免费公开来源的实测](reddit-sources-2026-12-23.md)。

**背景**：Reddit 在社区清单的 T1。本机程序直接请求返回 403，Claude 的 Chrome 扩展不允许访问 reddit.com。到 GitHub 查了现有项目的做法，并在本机试了不需要账号的几种。

**Reddit 自己在收紧**，下面几条决定了哪些方法还能用：

| 时间 | 变化 | 依据 |
|---|---|---|
| 2026-10-31 | 停止受理新的公开 API 申请 | [reddit-mcp-buddy 的说明](https://github.com/karanb192/reddit-mcp-buddy)引用 r/redditdev 的迁移帖。原帖没能打开核实 |
| 2026-11-13 | 关闭 RSS 订阅 | [reddit-mcp-buddy](https://github.com/karanb192/reddit-mcp-buddy) 和 [redditapis/reddit-rss](https://github.com/redditapis/reddit-rss) 的说明都引用 Reddit 的更新日志，该页返回 403，没能打开。12-15 本机请求 r/LocalLLaMA 的 `.rss` 返回 404 |
| 2026 年内 | 旧的 `.json` 接口要登录 | 12-15 本机请求返回 403。[reddrix 的说明](https://github.com/Coding-Doctor-Omar/reddrix)也这样写 |
| 2027-01-12 | 开始取消未登记应用的 API 访问 | 已在 [Reddit 的应用登记页](https://developers.reddit.com/app-registration)核实 |
| 2027-03 | 剩余的公开 API 访问结束 | 同上 |

[Redlib 的讨论](https://github.com/redlib-org/redlib/issues/609)引用 Reddit 2026 年三季度股东信，说要转向只限登录的体验。股东信原文没有核实。

**各种方法的现状**：

| 方法 | 代表项目 | 现状 | 对我们 |
|---|---|---|---|
| 官方 API 加 OAuth | [PRAW](https://github.com/praw-dev/praw)、[reddit-ai-trends](https://github.com/liyedanpdx/reddit-ai-trends)、[tech-news-digest](https://github.com/draco-agent/tech-news-digest) | 新申请已关闭，2027-03 全部结束。tech-news-digest 在 2026-08 已默认关掉 Reddit | 走不通 |
| 公开的 JSON 和 RSS | [Horizon](https://github.com/Thysrael/Horizon)、[reddit-rss-mcp](https://github.com/ninjackster/reddit-rss-mcp) | 已失效。Horizon 的代码仍是先读 `.json`、失败再读 `.rss`，最后一次改动在 2026-11-10 | 走不通 |
| 第三方归档接口 | [Arctic Shift](https://github.com/ArthurHeitmann/arctic_shift)（2076 星） | 可用，不要账号和密钥，普通请求就能读。本机实测见下 | 可以让程序自动采 |
| 第三方归档接口 | PullPush | r/LocalLLaMA 的最新一帖停在 2026-10-13 | 不能用 |
| 登录状态的浏览器 | [ai-news-brief](https://github.com/frankzch/ai-news-brief) 用 Playwright 加持久登录的浏览器配置，遇到登录页就等人手动登录。[reddit-universal-scraper](https://github.com/ksanjeev284/reddit-universal-scraper) 用浏览器扩展，在用户登录浏览时顺带收集 | 可用，要有登录的 Reddit 账号 | 和我们的 `Computer Use`（本机 Chrome）是一回事。Skydive 已读通，Claude 的扩展不允许访问 |
| 自建 Redlib 前端 | [Redlib](https://github.com/redlib-org/redlib)（4084 星，AGPL-3.0） | 上游镜像从 11 月起收到 403。有人改用 nachtalb 的分支，并配置一个登录账号的会话 Cookie | 要多跑一个服务，还要交出账号 Cookie，不建议 |
| 反检测抓取 | [reddrix](https://github.com/Coding-Doctor-Omar/reddrix) 用反指纹浏览器、模拟鼠标移动来通过人机验证，还支持代理池 | 可用 | 属于绕过限制，违反 AGENTS.md 的约定，不采用 |
| 付费的第三方接口 | redditapis.com，每次调用 0.002 美元 | 没有试 | 来历没核实，不建议 |

**Arctic Shift 实测**（2026-12-15 07:27 UTC，共 3 次请求，用程序自己的 HTTP 客户端）：

- 查 r/LocalLLaMA 在 12-12 全天的帖子，返回 98 帖，其中 20 帖至少 50 分，最高 1444 分。
- 查 12-15 当天，返回 35 帖，最新一帖发于查询前 10 分钟。
- 接口只能按发帖时间排序，一次最多 100 帖。帖子在发出时入库，分数和评论数约 36 小时后才更新，之前是 0 或 1。所以适合像 Hacker News 那样，读前两个完整 UTC 日再按分数取。
- 限制：这是个人维护的免费服务，说明里要求克制使用。维护者在 [issue 96](https://github.com/ArthurHeitmann/arctic_shift/issues/96) 里说不能保证 2027 年 1 月和 3 月之后还能继续入库。12-08 起不再收 NSFW 内容。不带时间范围的查询返回了 422。

**结论**：还能用的只有两条路。Arctic Shift 是普通的 HTTP 接口，程序能自动采，换 agent 也不受影响，但要按 subreddit 查，做不到全站按热度读。登录状态的本机 Chrome 能看到 Reddit 自己的热度排序，但依赖 agent 的浏览器控制能力和用户的登录状态。用哪条、读哪些 subreddit 还没定，见[社区决定记录](../decisions/communities.md)的待定。

## Linux.do：别人怎么拿（2026-12-15）

**背景**：Linux.do 在社区清单的 T1，获取方式是 `Computer Use`（本机 Chrome）。12-15 第一次试采只读了“当天热门”的第一页，50 帖，用户觉得太少。到 GitHub 查了现有项目的做法，并在本机试了两种。

**站点的限制**：所有非浏览器请求（页面、`.json`、`.rss`）都返回 Cloudflare 验证页。[Xero-Team/linuxdo-mcp](https://github.com/Xero-Team/linuxdo-mcp) 在 2026-12-01 测过：换浏览器请求头、用 `curl_cffi` 伪装 TLS 指纹、无头 Chromium 都过不去；有界面的真实浏览器几秒内通过，并留下 `cf_clearance` Cookie。12-15 本机程序请求 `latest.json` 同样返回 403。

**各种方法**：

| 方法 | 代表项目 | 怎么做 | 对我们 |
|---|---|---|---|
| 借用浏览器的 `cf_clearance` | [mrsxs/linuxdo-mcp](https://github.com/mrsxs/linuxdo-mcp)（11 星）、[Xero-Team/linuxdo-mcp](https://github.com/Xero-Team/linuxdo-mcp) | 前者从日常 Chrome 的 Cookie 库里读出 `cf_clearance`（macOS 要授权钥匙串），配同一个 User-Agent 发请求。后者自己开一个有界面的 Chromium 过验证，再用普通 HTTP 客户端请求 | 程序能自动采，但要读取用户浏览器的 Cookie 或再开一个浏览器过验证。Cookie 会过期。没有试 |
| 伪装浏览器指纹 | [snailyp/linuxdo-rss-proxy](https://github.com/snailyp/linuxdo-rss-proxy) 用 `curl_cffi` 转发 RSS | 模拟 Chrome 的 TLS 指纹 | 上面的实测说已经过不去，而且属于绕过限制，不采用 |
| 借第三方代读 | [lco117/linuxdo-rss-cdn](https://github.com/lco117/linuxdo-rss-cdn) | 被验证拦住时，改让 Jina Reader 或 Cloudflare 的浏览器渲染服务去取 RSS | 只针对单个主题的 RSS，不是列表。没有试 |
| 第三方客户端 | [fluxdo](https://github.com/Lingyan000/fluxdo)（2714 星）、[linuxdo-android](https://github.com/xuemk/linuxdo-android)、[LinDo](https://github.com/lucaslus/LinDo) | 应用内嵌网页让用户自己过验证和登录，再请求论坛接口 | 给人用的阅读器，不是采集方法 |
| Telegram 转发频道 | https://t.me/s/LinuxDoNew | 每个新帖转发一条，含标题、板块、编号和摘要 | 程序能直接读，本机实测可用。但一页只有 15 条、约覆盖 9 分钟，没有点赞和回复数，做不到按热度取 |
| agent 操作本机 Chrome | 清单已定的做法 | 在用户已通过验证的 Chrome 里读页面 | 可用，见下面的实测 |

竞品里 newsnow 的 Linux.do 适配器是关着的，DailyBrief 的 `curl` 加 `top.rss` 在本机返回 403（12-06 和 12-07 查的）。

**本机 Chrome 翻页实测**（2026-12-15 08:11 UTC，Claude in Chrome，已有登录会话）：

- 在“当天热门”页面里按页读同站的 `top.json?period=daily&page=N`，每页 50 帖，两次请求间隔 1.5 秒。读了 12 页就停，共 600 个不同的主题，发帖时间从 12-14 07:34 到 12-15 07:10 UTC。12 页之后还有，没有读完。
- 600 帖里点赞不少于 100 的有 36 帖，不少于 50 的有 102 帖，不少于 30 的有 181 帖，不少于 20 的有 274 帖。带“人工智能”标签的有 269 帖。
- 板块分布：搞七捻三 341、开发调优 119、福利羊毛 58、前沿快讯 46、国产替代 23。
- 榜单大致按热度排，但不是严格按点赞数：第 3 页还有 378 赞的帖子。所以不能读到某个点赞数就停，要读够页数再按点赞数筛。
- 点赞不少于 50 的 102 帖存在 `~/.local/share/my-ai-news/trials/computer-use-2026-12-15/linuxdo-top-daily-likes50.tsv`，没有写入正式库。

**结论**：帖子少是因为第一次只读了一页，不是方法的问题。在本机 Chrome 里多翻几页，一天能拿到 600 帖以上，按点赞不少于 50 筛出约 100 帖，和 Hacker News 的量相当。GitHub 上能让程序自动采的做法都要借用浏览器的 `cf_clearance`，涉及读取用户浏览器的 Cookie。采用哪种、数据怎么进正式库还没定，见[社区决定记录](../decisions/communities.md)的待定。

## 事件合并：别人怎么认定是同一件事（2026-12-23）

**背景**：要做跨平台事件合并，同一件事被官网、公众号、X、新闻和社区报道时只看一次。动手前读了 13 个开源项目的源码，只读代码和提示词，没有运行。先说结论：有持久化事件模型、能把后来的报道归入旧事件的只有 AIHOT 一家，多数项目每次运行按标题或向量相似度重算一遍，都没有公布准确率。我们自己的对照试验见[事件合并试跑](event-merge-trial-2026-12-23.md)。

**各家的做法**（括号里是读到的提交）：

| 项目 | 怎么圈候选 | 谁来定 | 后来的报道 | 留不留出处 |
|---|---|---|---|---|
| [AIHOT](https://github.com/KKKKhazix/AIHOT)（8008265） | 向量相似度加词面相似度，另有版本号、榜单、汇总稿等否决规则 | 高相似度自动合并，中间地带每条配最多 3 个候选交给模型 | 归入已有事件，成员只增不拆，人工决定优先，模型的回答有缓存 | 留。事件有代表出处，两个以上出处才写事件标题和概括 |
| [Horizon](https://github.com/Thysrael/Horizon)（3c489ac） | 不圈，同一主题下全部条目 | 一次模型调用，输入是标题、标签和一句话摘要 | 不跨运行保存 | 重复条目的文字并进主条目 |
| [trendsonar](https://github.com/aicezam/trendsonar)（5caf3a3） | 标题向量，24 小时内相似度 0.78 以上 | 0.98 以上直接合并，其余每次 10 对交给模型 | 被否决的配对有缓存 | 出处追加到主条目，被合并的那行删掉 |
| [meridian](https://github.com/iliane5/meridian) 的旧笔记本（dd535630） | 向量降维后聚类，30 小时窗口 | 模型逐簇复核，再合并一遍 | 每天重新聚类 | 3 篇以下的簇直接丢弃。主干代码里已删掉聚类 |
| [ai-news-brief](https://github.com/frankzch/ai-news-brief)（3b3e182） | 全文 SimHash，再用摘要向量 | 只看阈值，相似度 0.85 | 新来的重复条目直接丢弃 | 不留 |
| [tech-news-digest](https://github.com/draco-agent/tech-news-digest)（57df200） | 标题里至少两个词相同 | 标题相似度 0.75，带数字的词不同就不合并 | 每次重算 | 留出处名，多一类出处加 5 分 |
| [ai-news-radar](https://github.com/LearnPrompt/ai-news-radar)（3074bff） | 相同地址，或 6 小时内标题相似度 0.86 | 只看阈值，厂商或型号不同就否决 | 每次重算 | 留，并记合并原因 |
| [worldmonitor](https://github.com/koala73/worldmonitor)（4d48782） | 词面特征的倒排索引 | 阈值 0.604，用标注过的条目对调出来 | 每次重算 | 留，按出版方家族计数 |

另外 4 个没有可借鉴的实现：auto-news 的向量库只用来算和个人收藏的相关度，TrendRadar 主流程只合并同一平台里完全相同的标题，NewsBucket 和 Kagi 的 kite-public 只开源了前端。

**AIHOT 的判断标准和我们的很接近**。它的提示词把两条消息的关系分成四种（[`industry/prompts/group-definitions.md`](https://github.com/KKKKhazix/AIHOT/blob/8008265/industry/prompts/group-definitions.md)）：

- 同一次发生：同一个主体在同一时间对同一个对象做的同一件事。跨语言转述、各家侧重不同、同一次发布的价格和系统卡，都算同一次。
- 同一事件的不同进展：预告和正式发布，发布和之后的上架、评测、解读，事件和当事方的回应。
- 不同的事：不同产品或不同版本的发布，同一家公司同一天的两件事，只是提到同一个产品。
- 汇总稿：日报、周报、盘点，不并入其中任何一件事。

它只合并第一种。拿不准时问一句：如果两篇都是真的，世界上是发生了一件事，还是先后发生了两件有直接关系的事。

**看到的教训**：

- **聚合页的地址不能当同一原文**。ai-news-radar 当天公开的数据里，"Claude 3D Builds"和"Claude Opus 5.6"被并成一件事，因为两条 Product Hunt 记录都指向 `producthunt.com/products/claude`。我们的硬依据分组有同样的问题，这次修了。
- **只给标题不够**。Horizon 的 [#180](https://github.com/Thysrael/Horizon/issues/180) 里，漏合并的原因是模型只看到标题和一句话摘要，补上带名称和版本号的一行说明后就能合上。
- **向量召回会把同一产品的不同事情拉到一起**（AIHOT #210），所以向量后面仍要模型或规则把关。
- **只靠词面相似度做不了跨语言**。worldmonitor 在源码开头写明了这一点，tech-news-digest 和 ai-news-radar 也都只能合并标题几乎相同的条目。
- **合并时删掉被并的条目**（ai-news-brief、trendsonar）会丢出处，热度也没法算。TrendRadar 的维护者在 [#324](https://github.com/sansan0/TrendRadar/issues/324) 里说，直接扔掉重复标题会损失热度，所以没有做。
- ai-news-radar 标成"多源"的 29 个事件里，只有 11 个真有两个以上不同的地址。

**借了什么**：事件和成员关系单独存、成员只增不拆、人工优先。关系不只分"是不是同一件"，另分出"相关但不合并"。汇总稿不并入任何事件。两个以上出处才让模型写事件标题和概括。代表出处先看是不是发布方自己。模型比过的事件对记下来，不重复问。

**没借的**：向量模型和向量库。我们只有 Claude Code 和 Codex 的订阅，没有向量接口的密钥，本机装向量模型又多一个大依赖。AIHOT 那套 800 多行的特征规则和十几个阈值也没有借，它是为每分钟都有新消息的线上服务调的。热度衰减排序也没有做。

## 阅读页：隔天收到的报道去哪找（2026-12-26）

AIHOT [按最新报道排事件](https://github.com/KKKKhazix/AIHOT/blob/ade467cff5cd9b5bf71c60c375e8174d3e85b742/packages/backend/src/publication/stories.ts#L286-L314)，Horizon [从以前的日报检索背景](https://github.com/Thysrael/Horizon/blob/0f93905bba27881965b0672abb78ea6ebc736c2f/src/processing/history.py)。本机按最早入库日保留新事件，另按每个出处自己的入库日找新收的报道。逐日对照和五个项目的版本见[同期对照](competitive-2026-12-26.md)。

## 阅读页：复制别家的原文链接回查（2026-12-26）

AIHOT 给逐条原文地址，Horizon 和 BestBlogs 的标题也能回原文。用这些地址实测，本机曾经只能搜到正文等处的提及。补上原文、讨论和 X 串帖的地址，先列直接出处。借了对方的链接做独立检验，没把它们当成采集源。见[链接回查对照](competitive-2026-12-26.md)。

## 选题和排序：少看到了什么，需不需要重排（2026-12-26）

AIHOT 精选的链接有 29 条直接对应本机，按同一篇文章和同一事件补查后能对到 57 条。Horizon 分组限额和 AIHOT 热度的简化方案都没提高本机每日前十的选题重合数，详见[覆盖与重排实验](competitive-coverage-2026-12-26.md)。

## GitHub：榜单之外还能看到哪些项目（2026-12-26）

AIHOT 有来自组织的仓库，Horizon 能跟版本，另外两家读日榜或周榜。本机先把 X 和论坛帖子里已经标过的仓库链接放到事件出处旁，未扩充名单。见[线索和逐条回查实验](competitive-coverage-2026-12-26.md)。

## 筛选和提炼，怎样看得出判断有根据（2026-12-26）

AIHOT 在分界附近才加第二票，提炼后另查数字。拿公开分数预测后两天精选漏掉 17 / 33 条。本机复核还会改类、增加事实，暂不缩减范围。事实附近的数字也可能张冠李戴。阅读页让人直接核对同一篇原文里的前后文，见[筛选和证据对照](competitive-evidence-2026-12-26.md)。

## 跨渠道去重，哪些线索只用来提醒（2026-12-26）

AIHOT 的热点参与方、报道和进展不是同一计数。Horizon 清理链接片段、Radar 简化查询参数的办法直接搬到本机会碰到同页面不同发布日期和公众号长链接。不同来源的相同原题改用只读检查，见[链接回放和两个漏项](competitive-events-2026-12-26.md)。

## 内容提炼，读者能在哪一层找到答案（2026-12-26）

对着 AIHOT 精选逐条问一个具体问题。56 题能找到相同事件，26 题只读事件标题和概括就能回答，19 题要读出处。另取同址的 16 篇官网材料，直接核对原文能补回 5 题，长文提纲仍会漏 1 题。先让读者能查看已补读的正文，见[信息对照和补读成本](competitive-details-2026-12-26.md)。

## X 采集，首次回补和日常发现分开看（2026-12-26）

AIHOT 区分作者自己的串帖与回复别人。本机排除首次回补后，62 个相同编号仍晚约 7.77 小时，主要等下一轮采集。另一种遗漏是时间线中只有首帖和别人的评论。核实评论指向的上文，能补回作者放在续帖里的项目地址。见[时差拆分和两批串帖回放](competitive-x-2026-12-26.md)。

## 历史背景，找到原文和认定事件关系分开评估（2026-12-26）

Horizon 五期有 22 处带日期的历史引用。用本机已有的 5 个旧文网址实测，优先看正文主动引用的链接，前三位命中从 2 个升至 4 个。把本机事件的检索窗口从 4 天改到 90 天，已有关联的前三命中反而少 2 个。见[候选排序和旧文查找](competitive-history-2026-12-26.md)。

## 新仓库，先区分检索命中和能进入初筛（2026-12-26）

把星数下限由 49 降到 19，AIHOT 的五个仓库能从查到三个变成五个。按本机现有批量标记重算，能进入初筛的仍是三个。另取四天抽看 171 个低星项目，组织账号和关键词都漏了可核实的工具。见[GitHub 发现试验](competitive-repositories-2026-12-26.md)。

## 信源，按事件核对缺口，再回原始栏目估算成本（2026-12-26）

在 AIHOT 的 15 个域名中查 250 条报道，网址只对上 1 个，同一事件至少对上 111 条。回到 vLLM 和 Pydantic 的实际栏目，五天有 9 条，公开流只看到 7 条。Pydantic 首屏的卡片标签、RSS 的多个标签与栏目范围也有差异。见[原文、事件和候选增量对照](competitive-sources-2026-12-26.md)。

## 正文和阅读页，哪些细节会丢（2026-12-26）

[技术文章表格](competitive-tables-2026-12-26.md)和 [Product Hunt 榜单日期](competitive-producthunt-2026-12-26.md)都要跟着读者检查到详情。前者核对原文每行、复核输入和小屏末格，后者核对同一个产品地址在不同榜单日的两次发布。另测[按标题找回同一事件](competitive-retrieval-2026-12-26.md)，同题高分仍需看原稿。

## 日报，怎样区分没选中、挂到主稿下和当时还没收到（2026-12-26）

AIHOT 的日报多看一层网页，同期 85 条精选里能核实的从 70 条增至 79 条。反过来，本机可对到五期 20 个头条及看点位置中的 15 个，但当时已经收到材料的只有 3 个。详见[逐期核对和关联跳转](competitive-daily-2026-12-26.md)。

## 默认流没看到时，复核关键词和时间线（2026-12-26）

AIHOT 的默认浏览有分数门槛。某次前十个热点的 22 篇报道，17 篇在默认浏览，另 5 篇能在搜索里找到。两家官网九篇中能在对方查到的从七篇升至八篇。保留原对照组，另记查到的途径。见[热榜、搜索与同一原文](competitive-hot-2026-12-26.md)。

## 提前发现，用结榜前已经公开的版本核对（2026-12-26）

对每份日榜分别取当天 06:00 和 18:00 前的 Radar 文件，核对当时已经存在的产品名称、地址和介绍。前八天入选的 161 项里，晚一份有 155 项，限制到标为 AI 相关的项目只剩 92 项。按当时的输入分批测过提前筛选和结榜后补筛的代价。见[十八份快照和官方订阅](competitive-product-discovery-2026-12-26.md)。
