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
