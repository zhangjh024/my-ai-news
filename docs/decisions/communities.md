# 决定记录：社区

## 2026-12-12 试跑从 Hacker News 讨论提取 GitHub 链接

- **怎么试的**：从 [Hacker News 首页](https://news.ycombinator.com/)选了 [Crush v1.0](https://news.ycombinator.com/item?id=50856699)。帖子标注时间为 2026-12-11T18:05:42，打开时 213 分、129 条评论。只核对这页里属于主帖仓库的链接。
- **结果**：主帖指向 [v1.0.0 发布页](https://github.com/charmbracelet/crush/releases/tag/v1.0.0)，评论里有[仓库首页](https://github.com/charmbracelet/crush)和 [issue 928](https://github.com/charmbracelet/crush/issues/928)。逐个打开后确认都属于编程 agent `charmbracelet/crush`。按仓库能合成一个项目，发布和 issue 仍是不同事件。同一帖中出现多次，不能算多处独立讨论。
- **对照**：当天看过的 GitHub 日榜和新仓库搜索首页都没有这个仓库。评论里提到的 issue 是否有新进展没能核实，不能把发帖时间当作事件发生时间。

## 2026-12-12 复核还未打开的社区首页

- 分别用未登录的 Chrome 打开清单中的 Linux.do 和 Reddit 首页。Linux.do 返回 HTTP 403 和验证页，Reddit 返回 HTTP 403。两个入口都在第一次受阻时停止。
- 没能核实首页内容和发帖频率，没有通过其他入口继续取帖。清单保留未核实状态，不能把受限当成没有新帖。

## 待定

- 这页的 129 条评论都没有显示得分，没能核实哪些是高赞。可只取主帖，也可保留评论中的线索并注明来源。建议保留，评论分数留空，帖子热度只计一次。仅取主帖会漏掉本次的 issue。
