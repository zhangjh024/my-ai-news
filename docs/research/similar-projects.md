# 同类项目调研

> 目的：列出值得参考的竞品，以及对它们做法的分析。我判断可能没用或者和竞品无关的内容，统一放在最后的"待你决定"一节。
> 调研日期：2026-12-03，12-05 重新整理。
> 方法：GitHub 搜索 62 组中英文关键词（去重后 1082 个仓库），加网页搜索补漏；候选项目逐个核实星数、最近推送时间和许可证；重点项目读过 README 和源码。
> ⭐ 和"最近推送"都是 2026-12-03 的数据。

---

## 一、重点竞品拆解

### 1. [KKKKhazix/AIHOT](https://github.com/KKKKhazix/AIHOT)　⭐11,753 · MIT · 推送 2026-12-03

数字生命卡兹克开源的 AI 热点站框架，定位是"把信源和精选标准换成你的，它就是你的行业热点站"。

- **信源**：开源版 `industry/sources.json` 只带 18 个示范源（官方博客 RSS，按 T1/T2/T3 分级），线上版的完整名单不公开。支持 6 种信源类型：
  - `rss`
  - `web_list`：用 CSS 选择器抓列表页，可选 Jina Reader 渲染
  - `json_list`
  - `x_search`：X，走 SocialData 付费 API
  - `mp_account`：公众号，走「极致了」付费 API
  - `external`：外部脚本推送进来

  也可以指向自建的 RSSHub。
- **获取方式**：不用无头浏览器，也不用 agent 采集。
- **处理**：判重 → LLM 预筛 → 两次独立打分 → 按信源等级设入选门槛 → 写中文标题和摘要 → 聚类（向量 + LLM 判断是否同一事件）→ 按事件计算热度，24 小时减半。每一步都能单独换模型（默认 DeepSeek），提示词全部在 `industry/prompts/`。
- **输出与部署**：网站加后台；日报、周报、月报；RSS、API、MCP、`llms.txt`。Docker Compose，Node 24 + PostgreSQL 17。
- **借鉴**：信源类型插件化；预算熔断；后台可以试抓预览；提示词和门槛全部可改。

### 2. [Thysrael/Horizon](https://github.com/Thysrael/Horizon)　⭐15,615 · MIT · 推送 2026-12-03

- **信源**：`data/config.example.json`，用户自己配。支持 RSS、HN、Reddit（含评论）、Telegram 公开频道、X、GitHub、GDELT、Google News 等。
- **获取方式**：
  - RSS 用 feedparser，正文用 trafilatura；
  - HN、Reddit 走公开接口；Telegram 抓 `t.me/s` 网页；
  - **X 默认走 Apify 的付费 actor，另有一个可选实现：Playwright + stealth + cookie**；
  - 不支持公众号。
- **处理**：每条内容先路由到一个 profile（每个 profile 有自己的分析、补充、匹配提示词和阈值）→ LLM 打分 → 话题级去重 → 用网页搜索补充背景和社区讨论 → 中英双语输出。支持的模型很多，还能用 ChatGPT 订阅登录来调用。
- **输出与部署**：Markdown、GitHub Pages、邮件、飞书 webhook、微信推送；可用 CLI、Docker、GitHub Actions 运行（Actions 模板默认关闭）。
- **agent**：自带 Agent Skill 和 MCP，让 AI 助手来配置、分阶段运行流水线；采集本身仍然是 Python 脚本。
- **借鉴**：profile 机制；"脚本采集 + agent 编排"的分层。

### 3. [frankzch/ai-news-brief](https://github.com/frankzch/ai-news-brief)　⭐31 · MIT · 推送 2026-10-12　**← 采集方式和我们最接近**

- **信源**：线上版 370+ 个（16 个 RSS、HN、16 个 Reddit 源、约 320 个 X 账号、13 个 YouTube 频道、GitHub Trending）。开源版的信源表是空的，存在 Postgres 里，README 给了参考清单。
- **获取方式**：
  - **X 和 Reddit 都用 Playwright 加持久登录 profile（或导出的 cookie）来抓。** 开源版抓账号时间线和关键词搜索；线上版用 X List，把约 310 个账号合成一条时间线来读。
  - 正文抓取分层降级：curl_cffi（伪装 TLS 指纹）→ DrissionPage（真浏览器）→ httpx。
  - 这些都是写死的浏览器脚本，不是 LLM 在浏览。
- **处理**：
  - 按内容类别用不同提示词，做相关性筛选、中英摘要、标签、重要度评分；
  - **两段去重**：先用 SimHash 快筛，再用 pgvector 算余弦相似度；
  - 有互动量门槛，并且会延迟复扫，等发布一段时间后再看互动数据。

  默认模型 deepseek-v4-flash。
- **输出**：PostgreSQL；网站 inbrief.info；另有一个 [ai-news-skill](https://github.com/frankzch/ai-news-skill)，供 Claude Code、Codex、OpenClaw、Antigravity 查询。每 2 小时跑一次。
- **借鉴**：登录态浏览器抓 X 的完整做法（持久 profile、互动量门槛、延迟复扫）；两段去重。

### 4. [zarazhangrui/follow-builders](https://github.com/zarazhangrui/follow-builders)　⭐7,202 · **无许可证** · 推送 2026-12-03

- **信源**：`config/default-sources.json`，由作者集中维护，用户不能改。包括 26 个 X 账号、6 个播客、2 个官方博客。
- **获取方式**：GitHub Actions 每天跑一次 `generate-feed.js`，生成 `feed-x.json` 等文件并提交回仓库：
  - **X 用官方 X API v2**；
  - 播客用 RSS 加 pod2txt 转写；
  - 博客抓网页。
- **处理**：`state-feed.json` 记录已经见过的 ID 和 URL，据此去重。摘要和翻译交给用户自己的 agent 完成，所以用户侧不需要 API key。
- **输出**：用户侧装的是 Claude Code 或 OpenClaw 的 skill，负责把摘要推到 Telegram、邮件或者对话里。
- **借鉴**：**采集和 agent 分层**。中央产出 JSON feed，本地 agent 只拉取，再按个人偏好改写。ai-news-radar 就是直接读它生成的 feed 来覆盖 X 的。

### 5. [draco-agent/tech-news-digest](https://github.com/draco-agent/tech-news-digest)　⭐77 · MIT · 推送 2026-09-21

- **信源**：`config/defaults/sources.json` 共 216 个：93 个 RSS、76 个 X KOL、47 个 GitHub repo（看 Releases），另有 13 个 Reddit 源默认关闭；外加 4 个网页搜索主题。用户可以在工作区用 overlay 文件覆盖、新增、禁用信源。
- **获取方式**：
  - RSS 用 feedparser；
  - **X 有三个后端，按顺序自动回退：getxapi → twitterapi.io → 官方 X API v2**；
  - 网页搜索用 Tavily 或 Brave；
  - Reddit 必须走 OAuth，因为数据中心 IP 会被 403；
  - 不用浏览器。
- **处理**：**不用 LLM 做筛选**，而是用公式打分（优先源、跨源交叉、新近度、X 互动量、已报道过就扣分）。标题相似度去重，阈值 0.75。摘要由宿主 agent 来写。
- **部署**：以 OpenClaw / ClawHub skill 的形式安装，也能在命令行跑完整流水线（约 30 秒）；有 `validate-digest.py` 校验产出。
- **借鉴**：X 多后端自动回退；不依赖 LLM 的打分公式；overlay 配置合并。

### 6. [ginobefun/BestBlogs](https://github.com/ginobefun/BestBlogs)　⭐4,103 · **无许可证** · 推送 2026-07-08

- **开源的只有信源清单，后端是闭源 SaaS。**
- **信源**：仓库里公开了 OPML（`BestBlogs_RSS_ALL.opml`，以及文章、X、视频、播客几个分文件）。README 称共整理了 551 个源，其中公众号 375 个、播客 57 个、YouTube 119 个。
- **获取方式**：RSS 加无头浏览器提取全文。**X 走 xgo.ing 提供的推文 RSS，公众号走 Wechat2RSS。** 播客转写用通义听悟。
- **处理**：用 Dify 工作流做六维评分、摘要、金句、标签；翻译分四步：术语识别 → 初译 → 检查 → 意译。
- **输出**：网站、早报（含播客）、周刊、邮件、Telegram、RSS；有 CLI 和 Agent Skills，供 agent 读取成品。
- **借鉴**：OPML 可以直接当信源清单，里面的 X 和公众号已经是转好的 RSS 地址；多步翻译流程。

### 7. [justlovemaki/CloudFlare-AI-Insight-Daily](https://github.com/justlovemaki/CloudFlare-AI-Insight-Daily)　⭐1,826 · GPL-3.0 · 推送 2026-12-03

- **信源与获取**：**主要靠 Folo 聚合器。** Worker 带着事先保存的 Folo cookie 调 Folo 的接口读 list，X、Reddit、新闻、论文都作为 Folo 的订阅取回来。另有机器之心、新智元、量子位、aibase、HF papers、GitHub Trending 等抓取脚本。
- **处理**：Gemini 或 DeepSeek，多步提示词（摘要、翻译、日报分析、播客稿）。
- **部署**：Cloudflare Workers + KV，用 mdBook 发布到 GitHub Pages；也有 Docker 定时版。README 称后端已经迁到 PrismFlowAgent，这个仓库可能不再更新。
- **借鉴与风险**：借现成聚合器解决难抓的源很省事，但依赖 cookie 和私有接口，比较脆弱。

### 8. [sansan0/TrendRadar](https://github.com/sansan0/TrendRadar)　⭐64,050 · GPL-3.0 · 推送 2026-11-29

- **信源**：`config/config.yaml`。热榜来自 newsnow，默认 11 个平台（头条、百度、微博、知乎、华尔街见闻、澎湃、B 站、财联社等）；RSS 默认只有几个，用户自己加；可选 DeepSeek 联网搜索。**不做 X，也不做公众号。**
- **处理**：先按关键词规则过滤（`frequency_words.txt`），再可选 AI 筛选、分析、翻译；模型走 LiteLLM。
- **输出**：推送渠道最全，包括飞书、钉钉、企业微信、个人微信、Telegram、邮件、ntfy、Bark、Slack、webhook；有 MCP server。
- **借鉴**：配置、关键词、AI 筛选提示词分三层；推送渠道的实现。

### 9. [newsnext/newsnow](https://github.com/newsnext/newsnow)　⭐22,647 · MIT · 推送 2026-11-27

- **信源**：`server/sources/` 下约 45 个站点，每个站点一个适配器（微博、知乎、36kr、财联社、HN、GitHub、V2EX、Product Hunt 等）；还订阅了 AIHOT 的 feed。
- **获取方式**：cheerio 解析 HTML、直连 JSON 接口、RSS。**微博的 cookie 是写死在代码里的。** 不用 LLM。
- **机制**：缓存 30 分钟，抓取间隔自适应（最短 2 分钟）；有 MCP server。TrendRadar 就是它的下游。
- **借鉴**：一个站点一个适配器的轻量接口；自适应抓取间隔。

### 10. [LearnPrompt/ai-news-radar](https://github.com/LearnPrompt/ai-news-radar)　⭐1,830 · MIT · 推送 2026-12-02

- **信源**：OPML（`feeds/follow.opml`），加内置的官方节点（OpenAI、Anthropic、DeepMind、Google AI、HF、GitHub），再加自定义 Python fetcher。X 通过读 follow-builders 等项目公开生成的 feed 来覆盖；公众号默认不做。
- **获取方式**：RSS、Atom、JSON 和静态页面（requests + BeautifulSoup）；正文抓不到时回退到 r.jina.ai。**它的准入规则明确排除需要 cookie、登录态、浏览器自动化的源。**
- **处理**：AI 相关性过滤；同一事件被多家报道时合并显示（"多源 N"）；用 DeepSeek 写推荐理由；没配 API key 时降级成规则打分。
- **部署**：GitHub Actions + Pages；附带"伯乐 Skill"（让 agent 评估信源）和"雷达 Skill"（让 agent 读报）。
- **借鉴**：[信源策略文档](https://github.com/LearnPrompt/ai-news-radar/blob/main/docs/SOURCE_COVERAGE.md)值得通读；"让 agent 评估信源"的思路。

---

## 二、X 和公众号：各家怎么拿

| 方式 | X | 公众号 | 代价 |
|---|---|---|---|
| 官方 API | follow-builders、auto-news，以及 tech-news-digest 的最后一级回退 | —— | 稳定，但贵 |
| 第三方付费 API | AIHOT（SocialData）、tech-news-digest（getxapi、twitterapi.io）、Horizon（Apify） | AIHOT（「极致了」） | 按量计费，省心，依赖服务商 |
| 转 RSS 服务 | BestBlogs（xgo.ing） | BestBlogs（Wechat2RSS）；开源的有 [we-mp-rss](https://github.com/rachelos/we-mp-rss)，[wewe-rss](https://github.com/cooderl/wewe-rss) 已归档 | 依赖第三方存活 |
| 借聚合器 | CloudFlare-AI-Insight-Daily（Folo list + cookie） | 疑似同上 | 依赖私有接口，脆弱 |
| 读别人生成的公开 feed | ai-news-radar（读 follow-builders 的 `feed-x.json`） | —— | 零成本，但信源由上游决定 |
| 登录态浏览器脚本 | ai-news-brief（Playwright 持久 profile）、Horizon（可选 Playwright + cookie） | **没有项目这样做** | 免费，有封号风险，网站改版会坏 |
| **agent + 浏览器 MCP** | **没有项目这样做** | **没有项目这样做** | ← 我们的方向 |
| 不做 | TrendRadar、newsnow | 大多数项目 | —— |

---

## 三、用 agent harness 的竞品

| 项目 | ⭐ | 执行器 | agent 负责什么 | 怎么定时 | 启发 |
|---|---|---|---|---|---|
| [hoangsonww/AI-News-Briefing](https://github.com/hoangsonww/AI-News-Briefing) | 45 | Claude Code、Codex、Gemini、Copilot 四种 CLI，**按顺序自动降级** | 读 `prompt.md` 后以无头模式运行，用 WebSearch 搜 9 个主题，**没有固定信源** | macOS launchd，Windows 任务计划 | 多 harness 适配层的现成参考实现 |
| [DaiOwen/ai-pulse](https://github.com/DaiOwen/ai-pulse) | 5 | Claude Code | `/ai-digest` 斜杠命令，WebSearch + WebFetch | Claude Code 内置的 cron，**只在会话开着时才会触发** | 反面教材：要用系统级定时 |
| [zarazhangrui/follow-builders](https://github.com/zarazhangrui/follow-builders) | 7,202 | Claude Code、OpenClaw skill | 只负责读取中央 feed、改写、推送；采集由中央的 Actions 完成 | 中央 Actions 每天一次 | 采集和 agent 分层 |
| [Thysrael/Horizon](https://github.com/Thysrael/Horizon) | 15,615 | Agent Skill + MCP | 配置流水线、分阶段运行；采集是 Python 脚本 | CLI / Docker / Actions | 脚本采集 + agent 编排 |
| [draco-agent/tech-news-digest](https://github.com/draco-agent/tech-news-digest) | 77 | OpenClaw skill | 安装、调度、写摘要；采集是 Python 脚本 | agent 调度 | 同上 |
| [kevinho/clawfeed](https://github.com/kevinho/clawfeed) | 2,424 | OpenClaw、Zylos skill，也能独立部署 | 由 agent 的 cron 触发生成摘要 | agent 的 cron | 同一套代码既能作为 skill，也能作为独立服务；**Source Packs 社区信源包** |
| [LearnPrompt/ai-news-radar](https://github.com/LearnPrompt/ai-news-radar) | 1,830 | 通用 Skill | 评估信源（伯乐 Skill）、读报 | GitHub Actions | 让 agent 做"信源评估" |
| [frankzch/ai-news-skill](https://github.com/frankzch/ai-news-skill) | 25 | Claude Code、Codex、OpenClaw、Antigravity | 查询 inbrief 的数据 | —— | 一份 skill 跨 4 种 harness |
| [adongwanai/adong-skills](https://github.com/adongwanai/adong-skills) | 38 | Claude Code、Codex、Antigravity | 9 个 skill，包括 AI 日报和 HF 论文 | —— | 同上 |
| [geekjourneyx/ai-daily-skill](https://github.com/geekjourneyx/ai-daily-skill) | 240 | Claude Code skill | 读 smol.ai 的 RSS，由 Claude 自己做摘要 | 另有 Actions 版 | 用订阅额度做摘要，不需要 API key |
| [vigorX777/ai-daily-digest](https://github.com/vigorX777/ai-daily-digest) | 1,659 | OpenCode skill | 交互式引导 + 抓 Karpathy 推荐的 90 个博客，经 AI 评分后生成日报 | —— | —— |
| [eugeneyan/news-agents](https://github.com/eugeneyan/news-agents) | 334 | Amazon Q CLI + MCP | 在 tmux 里开多个 agent 并行读不同信源 | —— | 多 agent 并行分片 |

**观察**：agent 在这些项目里做的是**下游**的事：消费、改写、编排、写摘要，或者用 WebSearch/WebFetch 搜一圈。**没有一个项目让 agent 带着登录态浏览器去采集指定信源。**

12-15 补充：[Agent-Reach](https://github.com/Panniantong/Agent-Reach) 给 agent 配了带登录状态的专用浏览器，能按需读 X、Reddit、小红书。但它是通用的读取工具，不按信源清单定时采集，见 4.3。

---

## 四、其他可参考的竞品

### 4.1 综合类

| 项目 | ⭐ | 最近推送 | 说明 |
|---|---|---|---|
| [liyown/ai-trend-publish](https://github.com/liyown/ai-trend-publish)（TrendPublish） | 3,274 | 2026-12 | ReAct agent 调用 Tavily、Jina、Firecrawl 采集，写好后发到公众号。**"发布不是 Agent 工具"**：外部写操作由确定性的程序在校验之后执行，agent 碰不到 |
| [wuyoscar/AISafetyHot](https://github.com/wuyoscar/AISafetyHot) | 2,038 | 2026-12 | AI 安全方向的日报 |
| [liyupi/yupi-hot-monitor](https://github.com/liyupi/yupi-hot-monitor) | 728 | 2026-11 | AI 热点监控，覆盖 Twitter、Bing、HN、B 站 |
| [leiting-eric/DailyBrief](https://github.com/leiting-eric/DailyBrief) | 392 | 2026-12 | 23 个数据源（含 GitHub 热门、X 热门），生成中文摘要 |
| [SuYxh/ai-news-aggregator](https://github.com/SuYxh/ai-news-aggregator) | 356 | 2026-12 | 80+ 个源，双语标题，每 2 小时更新 |
| [Jackychen-12/AI-Search](https://github.com/Jackychen-12/AI-Search) | 116 | 2026-12 | 全静态 AI 资讯站 |
| [wildlifechorus/condenseit](https://github.com/wildlifechorus/condenseit) | 93 | 2026-11 | RSS、YouTube、**网页变更监控**、Google News 搜索混合采集 |
| [laolaoshiren/ai-hot](https://github.com/laolaoshiren/ai-hot) | 89 | 2026-12 | 中文 AI 热榜，每 6 小时更新 |

### 4.2 只做某一类信源的项目

按 `docs/sources/` 下的文档对应：

| 对应文档 | 项目 | ⭐ | 最近推送 | 说明 |
|---|---|---|---|---|
| papers.md | [TideDra/zotero-arxiv-daily](https://github.com/TideDra/zotero-arxiv-daily) | 6,189 | 2026-12 | 根据你的 Zotero 文献库，用 embedding 做个性化推荐 |
| papers.md | [dw-dengwei/daily-arXiv-ai-enhanced](https://github.com/dw-dengwei/daily-arXiv-ai-enhanced) | 3,051 | 2026-12 | 每日爬取 arXiv，AI 总结后发布到 Pages |
| communities.md | [polyrabbit/hacker-news-digest](https://github.com/polyrabbit/hacker-news-digest) | 754 | 2026-12 | LLM 总结 HN，有中文翻译和 RSS 输出 |
| communities.md | [liyedanpdx/reddit-ai-trends](https://github.com/liyedanpdx/reddit-ai-trends) | 880 | 2026-12 | 扫 AI 相关 subreddit 出趋势报告 |
| github-huggingface.md | [wenbochang888/github-trending-spider](https://github.com/wenbochang888/github-trending-spider) | 164 | 2026-11 | GitHub Trending 加 HN，生成中文摘要 |

### 4.3 给 agent 用的多平台读取工具（2026-12-15 补）

#### [Panniantong/Agent-Reach](https://github.com/Panniantong/Agent-Reach)　⭐120,744 · MIT · 推送 2026-12-12

不是 AI 资讯项目，是装给 agent 用的命令行工具：`agent-reach <渠道> <动作>`，让 Claude Code、Codex 这类 agent 能搜索和阅读自己够不着的平台。只读，按需调用，不定时采集，也不做筛选和合成。附一份 SKILL.md，链接到各家 agent 的 skill 目录。

**当前支持 14 个渠道**（v1.6.2。README 的表和 `agent_reach/channels/` 下的文件一一对应）：

| 渠道 | 等级 | 能做什么 | 怎么拿 | 要不要登录 |
|---|---|---|---|---|
| 网页 | 默认 | 搜索、读网页 | 搜索用 Exa 免费托管的 MCP，不要 key；读网页先用 Jina Reader，失败换 Exa | 不要 |
| GitHub | 默认 | 搜仓库，读仓库和 README，读 issue 和 PR（含评论） | `gh` 命令行，失败换 GitHub API | 不要 |
| V2EX | 默认 | 热门、节点、帖子和回复、用户 | V2EX 的公开 API | 不要 |
| YouTube | 默认 | 搜索、视频信息、字幕、语音转文字 | yt-dlp；转文字用 Groq 或 OpenAI 的接口 | 不要；转文字要 key |
| B 站 | 默认 | 搜索、视频信息、热门、字幕 | bili-cli，失败换 B 站公开接口 | 字幕要扫码登录 |
| 小红书 | 可选 | 搜笔记、读正文、看评论 | OpenCLI 加专用浏览器 | 要 |
| Reddit | 可选 | 搜帖子、读正文和评论、看版块最新帖 | OpenCLI 加专用浏览器；搜索和读帖先试公开网页 | 看走哪条路 |
| 雪球 | 可选 | 行情、搜股票、热帖、热股 | 行情用腾讯的公开行情接口；热帖热股用专用浏览器同步过来的登录 | 热帖热股要 |
| 小宇宙 | 可选 | 播客转文字 | Groq 的转写接口 | 要 Groq key |
| LinkedIn | 可选 | 搜职位、读职位详情 | 先试公开网页，站内搜索走 OpenCLI | 站内搜索要 |
| BOSS 直聘 | 可选 | 搜职位和 JD | boss-agent-cli 和 OpenCLI | 要 |
| X | 实验 | 搜推文、用户资料、用户最近推文、推文和回复 | OpenCLI 加专用浏览器 | 要 |
| Facebook | 实验 | 搜索、主页资料 | 同上 | 要 |
| Instagram | 实验 | 搜用户、主页资料、用户帖子 | 同上 | 要 |

"默认"是装好就能用，"可选"要用户说一声再装，"实验"是能用但平台反爬更严、随时可能失效。v1.6.2 发布前 40 个动作实测通过 25 个，X、小红书、Instagram、YouTube 读视频和字幕、Reddit 看版块等没在发布机上测通，经维护者批准照样发布。

**支持过、后来删掉的**（据更新日志和删除时的 PR）：

| 平台 | 删除时间 | 原因 |
|---|---|---|
| Discord | 2026-03-31（PR 234） | 没有 Bot Token 只能拿到服务器信息，拿不到消息 |
| 今日头条 | 2026-03-31（PR 234） | 靠解析 HTML，不稳定 |
| 公众号 | 2026-06-10（PR 347） | 实际读全文会被反爬拦住，却宣传成零配置 |
| 微博 | 2026-06-10（PR 347） | 依赖一个没人维护的个人分支 |
| 抖音 | 2026-06-10（PR 347） | 上游已归档，要手动配置 4 步，做不完 |
| RSS | v1.6.0（2026-10-23） | 理由是 agent 自己能读订阅，并入"网页" |

Instagram 在 v1.1.0 因上游 instaloader 被封删过一次，2026-06-29 改用 OpenCLI 加回。

**专用浏览器**：

- 所有要登录的平台共用一个专用浏览器配置（`~/.agent-reach/browser/profile`），和用户日常的 Chrome 分开，默认无头。
- 第一次用某个站时，通过 OpenCLI 的浏览器扩展，把用户日常 Chrome 里这一个站的 Cookie 复制过去。不复制其他站，不动原浏览器，不读密码库。
- 需要登录时打开窗口，由用户本人登录，从不代登。README 建议用小号。
- 限速：同一平台最多 2 个请求同时跑，所有平台合计 4 个；同一平台两次搜索至少隔 10 秒。
- 浏览器内核优先用 [CloakBrowser](https://github.com/CloakHQ/CloakBrowser)，装不上再用本机 Chrome。CloakBrowser 是反检测的 Chromium，首页自称能通过所有机器人检测，在源码层改了浏览器指纹。各网站怎么提取内容，全部交给 [OpenCLI](https://github.com/jackwener/opencli)。

**和我们对照**：

- 和我们的信源重叠的只有 X、Reddit、V2EX、GitHub 和普通网页。Hacker News、Product Hunt、Linux.do、即刻、Hugging Face、公众号、知乎都不支持。
- 动作都是"搜一下、读一下"，没有"读全站热门再按热度筛"：X 只有搜索、某个用户的最近推文、单条推文串，没有 List 和首页时间线；Reddit 的 `subreddit` 读版块最新帖，不是按热度排。
- 浏览器内核用的是反检测浏览器，属于绕过网站限制，按 AGENTS.md 的约定我们不照搬这一层。只复制单站 Cookie、不动日常浏览器、只读、由本人登录这几条，和我们的约定一致。
- 它删公众号，是因为读微信原文被反爬拦住。我们读的是 Wechat2RSS 和 BestBlogs 的订阅，订阅里自带全文，不打开微信原文，不是同一条路。
- 可以借鉴：每个动作配一串按顺序尝试的工具，失败自动换下一个；每次发布前按动作逐个实测，并写明哪些没测通。

---

## 五、待你决定

下面这些是我判断用处不大、或者和竞品无关的内容，先挪到这里，每项都写了理由，由你决定删不删。

### 5.1 已停更的竞品

理由：最近一次推送代码在 2026-10-03 之前，超过 2 个月。注意这里看的是代码仓库，不一定代表它的网站也停更了。

| 项目 | ⭐ | 最近推送 | 说明 |
|---|---|---|---|
| [finaldie/auto-news](https://github.com/finaldie/auto-news) | 916 | 2025-07 | 原来是重点拆解的第 10 个。X 用官方 API，Reddit 用 API，另有 RSS、网页、YouTube；LLM 按个人兴趣过滤，向量存在 Milvus；用 Airflow 分阶段编排；Notion 作阅读界面 |
| [iliane5/meridian](https://github.com/iliane5/meridian) | 2,441 | 2025-05 | 抓取数百个源后 AI 分析出简报 |
| [lcomplete/huntly](https://github.com/lcomplete/huntly) | 2,348 | 2026-05 | 个人 AI 信息中心，可通过浏览器插件采集 |
| [kaixindelele/ChatPaper](https://github.com/kaixindelele/ChatPaper) | 20,049 | 2026-03 | 论文总结、翻译、审稿 |
| [karpathy/arxiv-sanity-lite](https://github.com/karpathy/arxiv-sanity-lite) | 1,732 | 2023-06 | 论文推荐的经典项目 |
| [barretlee/agent-pulse](https://github.com/barretlee/agent-pulse) | 241 | 2026-08 | 有证据支撑的 AI 行业情报，日更加周报 |
| [comeonzhj/AutoContents](https://github.com/comeonzhj/AutoContents) | 362 | 2026-03 | 基于 RSS 的 AI 资讯聚合，加内容创作 |
| [YeeKal/ai-daily](https://github.com/YeeKal/ai-daily) | 112 | 2026-05 | AI 新闻聚合与推送 |
| [yinan-c/RSS-GPT](https://github.com/yinan-c/RSS-GPT) | 356 | 2025-09 | RSS 摘要的元老级项目 |
| [sparkorbit/sparkorbit](https://github.com/sparkorbit/sparkorbit) | 22 | 2026-04 | AI 动态看板，含 LMArena 榜单 |
| [theagenttimes/agent-news](https://github.com/theagenttimes/agent-news) | 38 | 2026-09 | 新闻 MCP server，带来源证明 |

### 5.2 不是 AI 资讯类的项目

理由：通用的 RSS 工具、开发者资讯，或者属于其他领域。

| 项目 | ⭐ | 说明 |
|---|---|---|
| [dailydotdev/daily](https://github.com/dailydotdev/daily) | 20,169 | daily.dev 开发者资讯流，不专注 AI |
| [rotemweiss57/gpt-newspaper](https://github.com/rotemweiss57/gpt-newspaper) | 1,485 | 多 agent 生成个性化报纸，不专注 AI |
| [Seanium/FeedMe](https://github.com/Seanium/FeedMe) | 748 | 通用的 AI 摘要 RSS 阅读器 |
| [versun/RSSBox](https://github.com/versun/RSSBox) | 685 | 原 RSS-Translator，通用的 RSS 翻译、摘要、过滤工具 |
| [Tiendil/feeds.fun](https://github.com/Tiendil/feeds.fun) | 401 | 通用新闻阅读器，用 LLM 打标签 |
| [Colin-XKL/FeedCraft](https://github.com/Colin-XKL/FeedCraft) | 314 | RSS 中间件：提取全文、翻译、摘要 |
| [yinan-c/RSSbrew](https://github.com/yinan-c/RSSbrew) | 301 | 通用 RSS 摘要工具（最近推送 2026-08，也超过 2 个月） |
| [shawnxie94/infinitum](https://github.com/shawnxie94/infinitum) | 294 | 通用 RSS 资讯工作台 |
| [666ghj/BettaFish](https://github.com/666ghj/BettaFish)（微舆） | 42,833 | 多 agent 舆情分析，不是资讯收集 |
| [imsyy/DailyHotApi](https://github.com/imsyy/DailyHotApi) | 4,115 | 中文热榜 API，属于工具 |

### 5.3 太小、做法也不独特的长尾项目

| 项目 | ⭐ | 说明 |
|---|---|---|
| [Alan-Houxj/ai-news-follow](https://github.com/Alan-Houxj/ai-news-follow) | 58 | 结果落地到飞书 |
| [alphap365/open-news](https://github.com/alphap365/open-news) | 52 | 可扩展的新闻处理引擎 |
| [flyryan/ai-news-aggregator](https://github.com/flyryan/ai-news-aggregator) | 39 | 多 agent 新闻流水线 |
| [giftedunicorn/ai-news-bot](https://github.com/giftedunicorn/ai-news-bot) | 29 | RSS 加 LLM 生成邮件日报 |
| [chengjialu8888/AI_News_Digest](https://github.com/chengjialu8888/AI_News_Digest) | 20 | 日报生成前过 5 道质量审核门 |
| [seho-dev/report](https://github.com/seho-dev/report) | 1 | 由 OpenClaw 抓 GitHub、HN、AI 推特 |
| [Pappet/ai_digest](https://github.com/Pappet/ai_digest) | 1 | 便宜模型初筛，强模型精写 |
| [SegoCode/NewsBucket](https://github.com/SegoCode/NewsBucket) | 0 | 用 LLM 聚类重复新闻 |

### 5.4 可复用的基础设施

理由：这些是做采集时能用的工具，不是竞品。

| 用途 | 项目 | ⭐ | 状态 | 备注 |
|---|---|---|---|---|
| 把网站转成 RSS | [DIYgod/RSSHub](https://github.com/DIYgod/RSSHub) | 47,507 | 活跃 | AGPL，作为独立服务部署 |
| 把网站转成 RSS | [RSS-Bridge/rss-bridge](https://github.com/RSS-Bridge/rss-bridge) | 9,390 | 活跃 | PHP，Unlicense |
| 发现网站的 RSS | [DIYgod/RSSHub-Radar](https://github.com/DIYgod/RSSHub-Radar) | 7,438 | 活跃 | 浏览器插件，接入新信源时用 |
| 没有 RSS 的站点 | [dgtlmoon/changedetection.io](https://github.com/dgtlmoon/changedetection.io) | 36,204 | 活跃 | 网页变更监控，可以输出 RSS |
| 没有 RSS 的站点 | Google News RSS 搜索 | —— | —— | `news.google.com/rss/search?q=site:example.com`，Kagi Kite 大量使用这个办法 |
| 公众号 | [rachelos/we-mp-rss](https://github.com/rachelos/we-mp-rss) | 5,305 | 活跃 | 公众号转 RSS，支持 API 和 Webhook |
| 公众号 | [wechat-article/wechat-article-exporter](https://github.com/wechat-article/wechat-article-exporter) | 13,202 | 活跃 | 批量导出公众号文章 |
| 公众号 | [cooderl/wewe-rss](https://github.com/cooderl/wewe-rss) | 9,616 | **已归档** | 基于微信读书 |
| X | [vladkens/twscrape](https://github.com/vladkens/twscrape) | 3,021 | 活跃 | 多账号轮换，有封号风险 |
| X | [d60/twikit](https://github.com/d60/twikit) | 4,796 | 2026-03 后少有更新 | 走 X 的内部 API |
| X | [zedeus/nitter](https://github.com/zedeus/nitter) | 14,456 | **已归档** | 镜像这条路已经断了 |
| 中文社媒 | [NanmiCoder/MediaCrawler](https://github.com/NanmiCoder/MediaCrawler) | 72,109 | 活跃 | 小红书、抖音、B 站、微博等；许可证限非商用 |
| 正文提取 | [jina-ai/reader](https://github.com/jina-ai/reader) | 12,302 | 活跃 | 链接前加 `r.jina.ai/` 即转成 Markdown |
| 正文提取 | [adbar/trafilatura](https://github.com/adbar/trafilatura) | 7,281 | 活跃 | 本地运行，Horizon 在用 |
| 正文提取 | [codelucas/newspaper](https://github.com/codelucas/newspaper) | 15,192 | 活跃 | newspaper3k |
| 反爬友好抓取 | curl_cffi、DrissionPage | —— | —— | ai-news-brief 的分层降级组合 |
| LLM 友好抓取 | [unclecode/crawl4ai](https://github.com/unclecode/crawl4ai) | 88,420 | 活跃 | |
| LLM 友好抓取 | [firecrawl/firecrawl](https://github.com/firecrawl/firecrawl) | 215,672 | 活跃 | AGPL |
| 浏览器 MCP | [ChromeDevTools/chrome-devtools-mcp](https://github.com/ChromeDevTools/chrome-devtools-mcp) | 60,256 | 活跃 | 我们选定的方案 |
| 浏览器 MCP | [microsoft/playwright-mcp](https://github.com/microsoft/playwright-mcp) | 40,453 | 活跃 | 备选 |
| 浏览器 agent | [browser-use/browser-use](https://github.com/browser-use/browser-use) | 122,635 | 活跃 | 不绑定特定模型的备选 |
| 监控自动化 | [huginn/huginn](https://github.com/huginn/huginn) | 50,687 | 活跃 | 老牌"监控 + 触发"agent |
| RSS 阅读器 | [RSSNext/Folo](https://github.com/RSSNext/Folo) | 39,413 | 活跃 | AI RSS 阅读器，AGPL |
| RSS 阅读器 | [glanceapp/glance](https://github.com/glanceapp/glance)、[FreshRSS](https://github.com/FreshRSS/FreshRSS)、[miniflux](https://github.com/miniflux/v2) | 38k / 17k / 10k | 活跃 | 可以作为最终的阅读端 |
| 播客化 | [souzatharsis/podcastfy](https://github.com/souzatharsis/podcastfy) | 6,877 | 活跃 | 日报转播客 |

### 5.5 可借用的信源清单

理由：这些是整理信源时能参考的清单，不是竞品分析。

| 清单 | 规模 | 位置 |
|---|---|---|
| [BestBlogs](https://github.com/ginobefun/BestBlogs) | README 称 551 个源（公众号 375）；OPML 含文章、X、视频、播客，X 和公众号已经是转好的 RSS 地址 | `BestBlogs_RSS_ALL.opml` 等 |
| [tech-news-digest](https://github.com/draco-agent/tech-news-digest) | 216 个：93 个 RSS、76 个 X KOL、47 个 GitHub repo，另有 13 个 Reddit | `config/defaults/sources.json` |
| [kagisearch/kite-public](https://github.com/kagisearch/kite-public) | AI 分类 91 个 feed，Computer Science 分类 27 个 | `kite_feeds.json`，附带 `validate-feeds` 校验脚本和社区贡献流程 |
| [vigorX777/ai-daily-digest](https://github.com/vigorX777/ai-daily-digest) | Karpathy 推荐的 90 个 HN 热门博客 | 代码内列表 |
| [follow-builders](https://github.com/zarazhangrui/follow-builders) | 26 个 X 账号、6 个播客、2 个博客 | `config/default-sources.json`（无许可证，只作参考） |
| [AIHOT](https://github.com/KKKKhazix/AIHOT) | 开源版 18 个示范源（官方博客，T1/T2/T3 分级），线上完整名单不公开 | `industry/sources.json` |
| [newsnow](https://github.com/newsnext/newsnow) | 约 45 个中文热榜站点适配器 | `server/sources/` |
| [frankzch/ai-news-brief](https://github.com/frankzch/ai-news-brief) | README 有参考清单；开源版信源表为空 | README |
| [plenaryapp/awesome-rss-feeds](https://github.com/plenaryapp/awesome-rss-feeds) | 通用 RSS 和 OPML | OPML |
| [tuan3w/awesome-tech-rss](https://github.com/tuan3w/awesome-tech-rss) | 科技类 RSS | 列表 |
| [alternbits/awesome-ai-newsletters](https://github.com/alternbits/awesome-ai-newsletters) | AI newsletter 清单 | 列表 |
| [dair-ai/AI-Papers-of-the-Week](https://github.com/dair-ai/AI-Papers-of-the-Week) | 每周精选论文 | 本身就可以当作信源 |
| [taielab/awesome-ai-news](https://github.com/taielab/awesome-ai-news) | AI 资讯类工具清单 | 列表（本次调研的补漏来源之一） |

### 5.6 12-03 写的"对我们的启示"

理由：这是我们自己的设计结论，不是竞品分析。其中有两条和现在的 AGENTS.md（默认收集网页，RSS 只是加分项）冲突：第 2 条写"日常的大批量抓取仍然交给脚本或 RSS"，第 4 条的接入流程是先找 RSS。下面保留原文。

1. **差异化定位成立。** "harness CLI + 浏览器 MCP + 登录态"作为采集层，在现有项目里是空白。它专门覆盖别人要付费才能拿到、或者干脆放弃的源（X、公众号、没有 RSS 的官方站）。RSS 那一层尽量复用现成的清单和工具，不重复造轮子。
2. **但要正视别人为什么不这么做。** 做登录态采集的项目（ai-news-brief、Horizon）都选了写死的脚本，因为每天都让 agent 去浏览，成本高、结果不稳定。我们可以混合着来：agent 负责接入新信源、在网站改版后自动修复，同时处理少量高价值、结构多变的源；日常的大批量抓取仍然交给脚本或 RSS。
3. **X 适配器设计成多后端回退**，参考 tech-news-digest 的思路：登录态浏览器（主力）→ 第三方付费 API（可选）→ 读别人公开生成的 feed（比如 follow-builders 的 `feed-x.json`，零成本兜底）。
4. **接入新信源的流程**：先用 RSSHub-Radar 或 agent 找 feed → 试 Google News 的 `site:` 搜索 → 试 changedetection → 都不行才交给 agent 带浏览器去抓。准入规则参考 ai-news-radar，同时在"登录态和浏览器"这一档上比它走得更远。
5. **信源配置**：类型插件化（参考 AIHOT 的 6 种类型）；支持 overlay 覆盖（tech-news-digest）；做成可共享的信源包（ClawFeed 的 Source Packs）；CI 自动校验（Kite 的 `validate-feeds`）。这样社区可以通过 PR 贡献信源。
6. **处理层**：流水线和提示词参考 AIHOT（预筛、两次打分、分级门槛、事件聚类、热度衰减）；Horizon 的 profile 机制；去重用 SimHash + 向量的两段式（ai-news-brief），再加按 ID 记录的状态文件（follow-builders）。
7. **适配层和安全**：多 CLI 降级参考 AI-News-Briefing，用系统级定时，不要像 ai-pulse 那样依赖会话内的 cron。借鉴 TrendPublish 的"发布不是 agent 工具"：agent 只产出数据，外部写操作都由确定性的程序在校验之后执行。
8. **避坑**：
   - X 和公众号的第三方桥接寿命很短，必须设计成可插拔、可降级的；
   - 不要把 cookie 写死在代码里（newsnow），也不要依赖别人的私有接口（Folo cookie）；
   - 许可证不明确的项目只学思路，不拷代码。
