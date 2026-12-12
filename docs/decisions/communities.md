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
- **交叉核对**：其中 DS-Bot 也出现在本次核过的 [HelloGitHub 第 128 期](https://hellogithub.com/en/periodical/volume/128)，两个入口指向同一仓库。一个来自回复，一个来自人工精选，不能说是多个社区独立发帖，也不能把主帖的热度算给回复里提到的项目。

## 2026-12-12 核对 Product Hunt 订阅的日期含义

- **订阅**：先读取清单中的[公开订阅](https://www.producthunt.com/feed)，50 条都有各自的帖子 ID，没有票数字段。按原文的时区取日期，updated 都在 2026-12-11，published 则分布在 10 个日期，最早为 2026-11-05，最晚为 2026-12-10。两种时间不能互换。
- **网页**：用未登录的 Chrome 打开清单中的首页时返回 HTTP 403 和验证页，已停。没能核实页面上的实际发布日、票数或排名。订阅仍能用于发现候选，不能据其顺序推断产品日榜。

## 待定

- 这页的 129 条评论都没有显示得分，没能核实哪些是高赞。可只取主帖，也可保留评论中的线索并注明来源。建议保留，评论分数留空，帖子热度只计一次。仅取主帖会漏掉本次的 issue。
