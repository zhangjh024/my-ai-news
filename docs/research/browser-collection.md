# 本机浏览器采集调研

## 怎么复测

1. 从[社区清单](../sources/communities/communities.md)、[榜单清单](../sources/leaderboards/leaderboards.md)或[新闻清单](../sources/news/news.md)选一个入口。确认 agent 能操作用户授权的本机 Chrome 配置。独立浏览器或无痕窗口的结果要另记。
2. 先按[本机浏览器采集约定](../../AGENTS.md#本机浏览器采集)区分自动检查、手动验证和拒绝访问。自动检查先等页面加载，超时记下等待时长和页面提示。手动验证留在原标签页，请用户操作，等待时继续其他工作，目标内容出现后再接着采。
3. 页面载入后只读公开内容。先核对列表，再抽查一条详情。榜单要核对分类、时间窗口和指标含义。
4. 记录日期、agent、会话是否已有登录状态、列表和详情分别能读到什么、还有哪些缺口。不要记录账号、Cookie 或会话令牌。程序能否稳定自动采集要另行验证。

## 各 agent 的验证范围

| Agent | 本机 Chrome 复测情况 |
| --- | --- |
| Skydive | 已用现有普通 Chrome 窗口试读下表中的社区和榜单。 |
| Claude | 2026-12-15 由 Claude Code 通过 Claude in Chrome 扩展，在本机普通 Chrome 窗口复测了 Linux.do、Product Hunt、Arena 和 Grok 公告区；扩展不允许访问 reddit.com。结果见下文。 |
| Codex | 使用 Chrome DevTools MCP 在本机普通 Chrome 中复测 Bloomberg（2026-12-19），以及 Reuters 和纽约时报正文（2026-12-23）。社区和榜单入口另行核实。 |

## 2026-12-15 社区与榜单

依据 Skydive《社区与榜单采集试跑报告》整理，包含首轮和后续补测。试跑期间未主动登录或登出。以下只记录页面可读范围，未验证无人值守采集。

| 入口 | Skydive 看到的内容 | 限制及复核要点 |
| --- | --- | --- |
| Linux.do 最新主题 | 列表和帖子正文可读。 | 已有登录会话，匿名可读性没能核实。 |
| Reddit 的 r/LocalLLaMA 最新帖子 | 已有登录会话中能读到列表和帖子正文。 | 无痕访问受阻，无法据此确定是否必须登录。 |
| Grok 社区论坛公告区 | 列表和旧帖详情可读。 | 列表的 Activity 表示最近活动，判断是否为新公告要看首帖日期。 |
| Product Hunt | 首轮停在安全检查页。补测时 Cloudflare 自动完成检查，从打开页面到首页载入约 21 秒，产品详情可读。 | 列表和详情的互动数会变化，核对时记下采样时间。 |
| Arena | 首轮停在安全检查页。补测时 Cloudflare 自动完成检查，从打开页面到榜单概览载入约 45 秒，Agent 分类榜和模型详情可读。 | 只核实了所查看的分类，其他子榜需分别核对。 |
| skills.sh Trending | 可展开折叠组，查看单项排名和详情。 | 榜单标注的近期安装量与详情页累计安装量要分开记，实际统计窗口仍待核实。 |

## 2026-12-15 Claude Code 复测社区与榜单

07:02 至 07:11 UTC。先用程序的 HTTP 客户端对每站请求一次，再用 Claude in Chrome 操作本机普通 Chrome 只读采集。没有登录、登出、投票或发帖，没有遇到要手动完成的验证。采到的数据存在仓库外的 `~/.local/share/my-ai-news/trials/computer-use-2026-12-15/`，没有写入正式库，也不存用户名。

| 入口 | 程序直接请求 | 本机 Chrome（Claude） | 采到的内容 | 限制 |
| --- | --- | --- | --- | --- |
| Linux.do | `latest.json` 返回 403 | 已有登录会话，最新主题和当天热门页直接加载，没出现 Cloudflare 检查 | 当天热门第一页 50 帖，发帖时间从 12-14 07:00 到 12-15 05:07 UTC，其中 20 帖带“人工智能”标签 | 匿名访问没核实。只读了第一页 |
| Reddit | `r/LocalLLaMA/hot.json` 返回 403 | Claude in Chrome 扩展拒绝访问 reddit.com，没有绕过 | 无 | Claude 目前采不到。Skydive 在已有登录会话中能读 |
| Product Hunt | 官方订阅返回 200，50 条，没有票数 | 未登录，首页直接加载，没出现安全检查 | 今天的榜单 29 项（25 项有名次，另 4 项没有名次，可能是推广位），昨天前 5 名，都有票数和评论数。首页 34 项中有 28 项也在订阅里 | 按太平洋时间分日，读取时今天的票数还在变。昨天的完整名单要另开页面 |
| Arena | `/leaderboard` 返回 403 | 未登录，概览和子榜约 5 秒内加载，没出现 Cloudflare 检查 | 文本、WebDev、Agent、文生图、文生视频 5 个子榜的前 15 名，以及各页标注的日期、票数和模型数 | 子榜页默认只显示前 15 名。页面日期从 11-22 到 12-13 不等，含义没能核实 |
| Grok 社区论坛 | `latest.json`、公告区和分类的 JSON 都返回 200，12-14 曾返回 403 | 未登录，公告区直接加载，30 个主题的编号和顺序与直接请求一致 | 最新活动 30 帖，其中 23 帖属于 Bug Reports。公告区 30 帖，最新一帖发于 11-30 | latest 按最新活动排序，不是按发帖时间 |

- **程序能否自动采集**：Grok 论坛的公开 JSON 和 Product Hunt 订阅这次可以由程序直接读取。Linux.do、Reddit 和 Arena 的程序请求都返回 403，程序自带的无头 Chrome 没有试。
- **依赖**：这次用的是 Claude Code 的 Claude in Chrome 扩展。换 agent 要用它自己的浏览器控制方式重测，各家扩展允许访问的网站也可能不同，比如这次 reddit.com 被拒绝。
- **为什么没出现安全检查**：用户当天已经在这个 Chrome 里手动通过了这些站的 Cloudflare 验证，所以页面直接加载。这些站仍然有验证，不能把这次的结果当成不需要验证。验证失效后会再出现检查页，届时先等自动检查；要求手动验证就停下，请用户在 Chrome 里通过后再采。

## 2026-12-19 Claude Code 复测新闻：Bloomberg

约 06:05 至 06:10 UTC。Claude Code 通过 Claude in Chrome 扩展，在本机普通 Chrome 里只读打开。Bloomberg 没有登录。没有用程序重试，12-14 程序请求 AI 栏目页和文章页都返回 403，见[新闻决定记录](../decisions/news.md)。

| 页面 | 本机 Chrome（Claude） |
| --- | --- |
| 首页 | 正常加载，导航里有 AI 栏目 |
| AI 栏目页 `https://www.bloomberg.com/ai` | 正常加载。28 篇文章链接，其中 23 篇是普通报道，5 篇是专题。12-18 发的有 19 篇，12-19 有 4 篇，其余是 11-09 到 12-17 的旧文。底部有 Load more |
| 文章页，抽查 2 篇 | 只显示开头：一篇报道 2 段 78 词，后面模糊；一篇专题 4 段 130 词。页面标注的摘要 22 到 30 词。文章顶部的 "Takeaways by Bloomberg AI" 要订阅 |
| `https://feeds.bloomberg.com/technology/news.rss` | 跳到 `www.bloomberg.com/feeds/technology/news.rss`，显示 "Are you a robot?"，要求按住按钮验证。按约定停下，没有操作 |

- 出现人机验证时，是这次在 Bloomberg 打开的第 5 个页面。之后在这个 Chrome 里打开 Bloomberg，可能也要先通过验证。
- 程序能否自动采集：没有新结论，仍按 12-14 的结果，AI 栏目页和文章页都挡程序。

## 2026-12-19 Claude Code 复测新闻：其余 25 家

约 06:13 至 06:50 UTC，接着上面 Bloomberg 那次。Claude Code 通过 Claude in Chrome 扩展，在本机普通 Chrome 里只读打开，各网站都没有登录。每家先开 AI 栏目页（没有的用科技栏目），再从列表里点开一篇文章。同一网站两次打开之间隔 10 秒以上，全程约 55 个页面。没有点同意 cookie、订阅或验证按钮。

| 网站 | 打开的列表页 | 列表上的文章 | 抽查的一篇文章 |
| --- | --- | --- | --- |
| Reuters | `/technology/artificial-intelligence/` | 20 篇，12-16 至 12-19 | 第一次停在检查页；约 25 分钟后再开，显示"访问暂时受限"，按约定停止 |
| The Wall Street Journal | `/tech/ai` | 38 篇 | 全文，789 词 |
| Financial Times | `/artificial-intelligence` | Cloudflare 自动检查约 24 秒后打开；30 篇，12-17 至 12-19 有 19 篇 | 也先过自动检查；全文，827 词（网站标 783） |
| The New York Times | `/spotlight/artificial-intelligence` | 29 个链接，12-15 至 12-18 有 16 篇 | 第一次停在检查页；再开显示"怀疑你是机器人"，按约定停止 |
| CNBC | `/ai-artificial-intelligence/` | 23 篇，12-17、12-18 共 22 篇，混着侧栏的非 AI 新闻 | 全文，约 470 词 |
| Axios | `/technology/automation-and-ai`（科技栏目导航里的 AI） | 10 篇 | 全文，471 词 |
| The Verge | `/ai-artificial-intelligence` | 30 篇，12-15 至 12-18 | 全文（短讯，194 词，网站标 162） |
| Wired | `/tag/artificial-intelligence/`（`/tag/ai/` 会跳过去） | 26 篇 | 全文，986 词（网站标 862） |
| Business Insider | `/artificial-intelligence` | 48 个链接，混着顶部导航里的别的新闻 | 全文，467 词（和网站标的一样） |
| Fortune | `/section/artificial-intelligence/` | 48 篇，12-16 至 12-18 | 全文，约 1180 词 |
| Politico | 没有 AI 栏目页（`/news/artificial-intelligence` 是 404），用科技栏目 `/tech-news-updates-analysis` | 30 篇，18 篇标题和 AI 有关 | 第一篇显示网站的 500 错误；换一篇是全文，约 380 词 |
| The Washington Post | `/technology/innovations/`（导航里叫 Artificial Intelligence） | 25 篇，12-15 至 12-18 有 20 篇 | 全文，约 1200 词 |
| The Guardian | `/technology/artificialintelligenceai` | 21 篇，12-16 至 12-19 有 19 篇 | 全文，936 词 |
| Forbes | `/ai/` | 59 个链接，近 5 天 28 篇；约 15 个是付费推广、企业专栏或视频系列 | 全文，约 1290 词，但这篇讲学生贷款，栏目页混着无关文章 |
| Nikkei Asia | `/business/technology/artificial-intelligence` | 28 篇 | 只有第一段，40 词 |
| South China Morning Post | `/topics/artificial-intelligence` | 33 篇，开头几篇是侧栏热门 | 页面只显示开头约 160 词，提示被广告拦截、VPN 或隐私设置挡住；网站标注的正文 672 词能读到 |
| The Atlantic | `/projects/artificial-intelligence/`（科技栏目导航里有） | 11 篇，12-12 至 12-18 | 全文，约 1760 词 |
| Scientific American | `/artificial-intelligence/` | 12 篇，12-09 至 12-17 | 弹出"要订阅才能继续读"，只有前 3 段约 100 词。12-14 在同一个 Chrome 里还是全文，应是免费篇数用完了 |
| Fast Company | `/section/artificial-intelligence` | 30 个链接，混着专题和赞助内容 | 全文：页面先显示约 1000 词，其余要点"展开"；网站标注的正文 1204 词 |
| BBC | `/innovation/artificial-intelligence`，会跳到 `/technology/artificial-intelligence` | 21 篇 | 全文，383 词，和程序读到的一样 |
| CNN | 没找到 AI 栏目页，用 `/business/tech` | 19 篇，9 篇和 AI 有关 | 全文，约 1100 词（网站标 1083） |
| NBC News | `/artificial-intelligence` | 43 篇，15 篇标着订阅专享 | 订阅专享的一篇也是全文，939 词（网站标注的正文 974） |
| MIT Technology Review | `/topic/artificial-intelligence/` | 11 篇，12-08 至 12-17。程序直接请求读不到这个列表 | 全文，899 词 |
| Tom's Hardware | `/tech-industry/artificial-intelligence` | 12 个链接，10 篇是 AI | 只有开头 2 段约 200 词，其余约 1150 词要注册 |
| Techmeme | 首页 | 21 组 | 无 |

- 被当成机器人：加上 Bloomberg，这一轮有 3 家在打开文章或 RSS 时拦了这个 Chrome。Bloomberg 要按住按钮验证，Reuters 显示"访问暂时受限"，NYT 显示"怀疑你是机器人"。Reuters 列出的可能原因里有"使用开发者或检查工具"，是不是扩展的操作方式被识别了，没能核实。之后用户自己在这个 Chrome 里打开这 3 家，可能也会先被拦。
- 免费篇数会被用掉：Scientific American 12-14 还能看全文，这次已经要订阅。用 Chrome 读，消耗的是用户自己在这些网站的免费篇数。
- 程序能否自动采集：这次没有用程序重试，结论仍见[新闻决定记录](../decisions/news.md)和[新闻方法文档](../sources/news/how-to-collect-news.md)。

## 2026-12-19 Bloomberg 单站试采

11:30 至 11:33 UTC，使用独立试采目录，未写入正式采集库和筛选库。

- 本机 Chrome 通过 Chrome DevTools MCP 打开[彭博 AI 栏目](https://www.bloomberg.com/ai)。首次导航等待 18 秒后超时，标签页未保留。随后在空白新标签页里打开该栏目，返回 HTTP 403，页面要求点击验证。未操作验证，停止该站访问并关闭试采标签页。本轮未能核实栏目列表和文章开头。其他 agent 需要具备操作本机已授权 Chrome 的能力才能做这一步。
- 程序用 `./news news-text --site bloomberg --site techmeme --data-dir <试采目录>` 读取 [Techmeme 首页](https://www.techmeme.com/)，21 组中有 1 组以彭博为主报道，内容是币安失窃案。只选 `--site bloomberg` 不会连带读取 Techmeme。
- 另外试读 [Techmeme River](https://www.techmeme.com/river)，只取指向彭博的报道链接和标题线索，未跟随链接。两次按项目的 `article_key` 规范化链接，都得到相同的 53 条，Techmeme 收录日为 12 月 14 至 18 日。正式库已有 7 条。按标题初筛其余 46 条，16 条 AI 候选、8 条待核实、22 条略过。未据此推断彭博原文发布时间或全文内容。
- 首页与 River 覆盖的时段不同。River 只包含 Techmeme 选中的部分报道，本次无法对照彭博栏目算覆盖率。River 仍是试采入口，日常程序和[新闻采集约定](../sources/news/how-to-collect-news.md)未改。

### 同日复测 Bloomberg AI 栏目

11:37 至 11:40 UTC，Codex 通过 Chrome DevTools MCP 切到用户已打开的 [AI 栏目](https://www.bloomberg.com/ai)。页面有登录和订阅入口，已能看到文章列表。没有观察到验证过程，未刷新栏目，未登录，未点 Load more。前一轮的验证标签页已经关闭，未测试在同一验证页恢复采集。

- 列表两次核对一致。中间的图片和标题可能指向同一篇，按链接去重后有 23 篇普通报道、5 篇专题，另有 1 篇图文和 4 个视频。28 篇报道与专题中，链接路径标有 12 月 19 日的 6 篇，12 月 18 日的 17 篇，更早的 5 篇。路径日期只作线索，发布时间以文章页为准。
- 与前一轮 Techmeme River 的 53 个彭博链接按规范化地址比对，有 3 篇重合。其余 25 篇里包括 Whoop 探索智能体代用户联系诊所、亚马逊家用机器人演示、美国拟建 AI 供应链预警平台等。
- 另开一个标签页，依次抽查 5 篇文章，两次打开间隔均超过 10 秒。每篇都能读到发布时间和公开的前两段，分别为 104、64、60、79、59 个英文词。只记标题、链接、时间和自行整理的中文概述，未保存正文。抽查结束关闭新开的文章页，保留用户的栏目页。
- 以上只验证本机 Chrome 本轮可读。未复测普通 HTTP 请求，未确认无人值守采集、验证有效期或翻页覆盖情况。

### 同日复测 Bloomberg 正文显示

- 12:10 至 12:14 UTC，本机 Chrome 抽查的 7 篇文章都曾显示清晰的末段和文末区域。12:20 UTC 再看其中一篇，另一个标签页出现订阅提示。两次浏览器配置状态有差异。
- 12:36 UTC，用户打开[王毅谈 AI 治理的报道](https://www.bloomberg.com/news/articles/2026-12-19/china-s-wang-warns-against-unchecked-ai-development-competition)，截图里正文逐渐淡出。用户随后确认，在原页等一会儿就能阅读。此前两次试读这篇文章，第一次只读到开头约 64 词，第二次能读到文末，可见正文约 176 词。
- 未单独测量等待时长，也未确认造成变化的具体原因。两次打开同一网站至少间隔 10 秒的规定只控制访问频率。

## 2026-12-23 Reuters 与纽约时报正文复测

08:01 至 08:04 UTC，Codex 通过 Chrome DevTools MCP 使用本机普通 Chrome，从本轮栏目补采结果中各抽 3 篇报道。沿用现有浏览器状态，部分页面可见登录入口。未核实账号权益，未登录、切换扩展或更改设置。此前路透商业栏目需要用户手动验证，以下文章页均未再次要求验证。

打开第一篇路透报道时工具超时，换新标签页正常打开同一原文后继续。每篇都滚动检查正文中段、末段和末段之后的内容，稍后在原页再次确认末段仍可见。词数按可见正文段落估算，未保存正文。

| 媒体 | 抽查原文与约计英文词数 | 文末依据 |
| --- | --- | --- |
| Reuters | [OpenAI 智能体实验](https://www.reuters.com/business/openai-halts-ai-experiment-after-agents-begin-pursuing-own-goals-2026-12-21/) 499、[欧洲机器人产业](https://www.reuters.com/world/china/europe-bets-factory-know-how-ai-robot-race-against-us-china-2026-12-23/) 1,010、[加州拟处罚 Waymo](https://www.reuters.com/legal/litigation/california-proposes-25-million-penalty-waymo-over-transporting-minors-2026-12-23/) 373 | 3 篇均能看到末段后的采编署名和新闻准则。 |
| 纽约时报 | [OpenAI 智能体实验](https://www.nytimes.com/2026/12/21/business/openai-agents-experiment-model-wedding-daughter.html) 858、[美国芯片出口限制](https://www.nytimes.com/2026/12/22/business/ai-chips-export-us-china-eu-japan.html) 949、[如何界定 AI 音乐](https://www.nytimes.com/2026/12/22/arts/music/ai-music-labeling-detection.html) 1,333 | 前两篇能看到纸版信息，第三篇能看到作者简介和相关话题。 |

这次两站各 3 篇都能读到文末。[12 月 19 日的复测](#2026-12-19-claude-code-复测新闻其余-25-家)曾遇到网站限制。未对比不同扩展状态，无法确定成功原因，也未验证跨日或批量采集的稳定性。抽查后，六家统一改为[初筛后复核重点和待核对项](../sources/news/chrome.md)。程序读取订阅的配置保持不变。
