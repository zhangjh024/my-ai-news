# 社区

> 地址和数据在 2026-12-07 核对过。

## T1

| 名称 | 地址 | 获取方式 | 备注 |
|---|---|---|---|
| Hacker News | https://news.ycombinator.com/ | 直接请求；有官方 API 和搜索接口 hn.algolia.com | 全站按分数取。2026-12-13 06:35 UTC 抽查，过去 24 小时发布且查询时至少 50 分的主帖有 33 个 |
| V2EX | https://www.v2ex.com/ | 直接请求；最新主题 JSON 可匿名读，API 2.0 使用个人访问令牌 | 全站按回复数取。2026-12-12 至 13 日相隔一天，首页累计主题数净增 173，实际新发帖数没能核实。少数节点要登录才能看，比如 aislop |
| Linux.do | https://linux.do/ | `Computer Use`（本机 Chrome） | 一小时约 70 个新帖。已有登录会话下可读最新主题和正文，匿名访问未核实。备用：新帖转发频道 https://t.me/s/LinuxDoNew ，只有标题、分类和摘要 |
| Product Hunt | https://www.producthunt.com/ | `Computer Use`（本机 Chrome）；官方 feed：https://www.producthunt.com/feed | 等待 Cloudflare 自动检查后可读首页和产品详情。feed 能直接读，50 条，没有票数 |
| Reddit | https://www.reddit.com/ | 程序读第三方归档 Arctic Shift 的接口；备用：`Computer Use`（本机 Chrome） | 2026-12-09 加入。直接请求返回 403，RSS 已关闭，Claude 的 Chrome 扩展不允许访问。归档接口只能按版块查，读下面“Reddit 版块”里的名单。已有登录会话下，本机 Chrome 可读 r/LocalLLaMA 最新帖子列表和正文 |

### Reddit 版块

> 2026-12-15 整理。数据是 12-09（周三）和 12-11（周五，GPT-6.3 Astra 发布日）两个 UTC 日的全天发帖数和其中至少 50 分的帖数，12-15 从 Arctic Shift 读到。

| 名称 | 地址 | 获取方式 | 备注 |
|---|---|---|---|
| r/LocalLLaMA | https://www.reddit.com/r/LocalLLaMA/ | Arctic Shift 接口 | 本地模型和开源模型，发布、实测和工具都有。12-09 发 152 帖，29 帖过线；12-11 发 126 帖，29 帖过线 |
| r/singularity | https://www.reddit.com/r/singularity/ | Arctic Shift 接口 | 综合 AI 新闻、研究和政策，夹有玩笑帖。12-09 发 78 帖，25 帖过线；12-11 发 85 帖，34 帖过线 |
| r/OpenAI | https://www.reddit.com/r/OpenAI/ | Arctic Shift 接口 | OpenAI 的发布和公司消息的讨论。12-09 发 78 帖，5 帖过线；12-11 发 102 帖，11 帖过线 |
| r/ClaudeAI | https://www.reddit.com/r/ClaudeAI/ | Arctic Shift 接口 | Claude 的产品、用法和用户做的项目，夹有闲聊。12-09 发 362 帖，19 帖过线；12-11 发 374 帖，22 帖过线 |
| r/GeminiAI | https://www.reddit.com/r/GeminiAI/ | Arctic Shift 接口 | Gemini 的产品变化和模型对比，夹有玩笑图。12-09 发 180 帖，18 帖过线；12-11 发 143 帖，9 帖过线 |
| r/StableDiffusion | https://www.reddit.com/r/StableDiffusion/ | Arctic Shift 接口 | 开源图像和视频模型、LoRA 和工具。12-09 发 110 帖，21 帖过线；12-11 发 82 帖，17 帖过线 |
| r/ClaudeCode | https://www.reddit.com/r/ClaudeCode/ | Arctic Shift 接口 | Claude Code 的使用反馈和故障讨论，抱怨帖多。12-09 发 191 帖，14 帖过线；12-11 发 157 帖，9 帖过线 |
| r/codex | https://www.reddit.com/r/codex/ | Arctic Shift 接口 | Codex 的使用反馈和模型对比。12-09 发 69 帖，3 帖过线；12-11 发 109 帖，19 帖过线 |
| r/opencode | https://www.reddit.com/r/opencode/ | Arctic Shift 接口 | OpenCode 的插件、配置和模型对比。12-09 发 58 帖，12 帖过线；12-11 发 33 帖，3 帖过线 |

## T2

### 即刻圈子

> 2026-12-12 复核。日期按 UTC 计，首页样本未按发布时间倒序排列。

| 名称 | 地址 | 获取方式 | 备注 |
|---|---|---|---|
| AI探索站 | https://m.okjike.com/topics/63579abb6724cc583b9bba9a | 直接请求，读手机版页面（网页版要登录） | 页面显示 122136 人加入。首页 10 帖的日期从 2026-12-07 到 2026-12-11 |
| 科技圈大小事 | https://m.okjike.com/topics/597ae4ac096cde0012cf6c06 | 直接请求，读手机版页面（网页版要登录） | 页面显示 100 万以上用户加入。首页 10 帖的日期从 2026-11-23 到 2026-12-11 |
| 产品安利社 | https://m.okjike.com/topics/564c2ce508987312006e2326 | 直接请求，读手机版页面（网页版要登录） | 页面显示 934368 人加入。首页 10 帖的日期从 2026-11-20 到 2026-12-11。没能核实“产品发布会”榜单是否每天发布 |
| 人工智能讨论组 | https://m.okjike.com/topics/55fadac08cc2e30e00e2e42a | 直接请求，读手机版页面（网页版要登录） | 页面显示 478094 人加入。首页 10 帖的日期从 2026-12-05 到 2026-12-12 |
| JitHub程序员 | https://m.okjike.com/topics/55e02198dcef9f0e00d7b3c3 | 直接请求，读手机版页面（网页版要登录） | 页面显示 393318 人加入。首页 10 帖的日期从 2026-12-05 到 2026-12-11 |

### 官方产品论坛

| 名称 | 地址 | 获取方式 | 备注 |
|---|---|---|---|
| OpenAI 开发者社区 | https://community.openai.com/ | 直接请求；有公开 JSON 接口 | 2026-12-12 站点统计显示近 7 天 1426 个新主题。公开分类中 ChatGPT 最多。公告区已在官网清单中收集 |
| Grok 社区论坛（原 Cursor 论坛） | https://forum.cursor.com/ | 直接请求，读 Announcements、Discussions、Guides、Showcase 四个栏目的订阅；被拦时用 `Computer Use`（本机 Chrome） | 2026-12-12 站点统计显示近 7 天 420 个新主题。Support 也收配置和使用问题。官方公告在这里收，官网清单不再单列。公告区 RSS 也含 Release Discussions：https://forum.cursor.com/c/announcements/11.rss |
| Google AI 开发者论坛 | https://discuss.ai.google.dev/ | 直接请求；有公开 JSON 接口 | 2026-12-12 站点统计显示近 7 天 1487 个新主题。首页有 12 个分类，周主题数最多的是 Google Antigravity、Gemini API、Google AI Studio |
