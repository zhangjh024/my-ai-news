# 决定记录：榜单

## 2026-12-12 复核 Arena 公开入口

- 使用未登录的 Chrome 打开清单中的 Arena 榜单地址，返回 HTTP 403 和 Cloudflare 验证页。看到验证就停止，没有继续请求子榜。
- 没能核实榜单正文、子榜名称和最近更新时间。这次结果只能说明本次访问受限，不能判断榜单是否停更。

## 2026-12-12 试读 skills.sh 的 Trending

- **怎么试的**：直接打开[榜单](https://www.skills.sh/trending)，选中的是 Trending (24h)。第一条标为第 1 名，下方提示同仓库另有 3 项，下一个展开的名次是第 5。只数初始页面上的详情链接会漏掉折叠项，用行号推算名次也会出错。
- **同名对照**：第 6 名和第 57 名都叫 agent-browser。分别从[前者](https://www.skills.sh/vercel-labs/agent-browser/agent-browser)和[后者](https://www.skills.sh/beltsh/superpowers/agent-browser)打开仓库，确认是 [vercel-labs/agent-browser](https://github.com/vercel-labs/agent-browser) 和 [beltsh/superpowers](https://github.com/beltsh/superpowers)。只按名称会误合并。本次没能核实安装量是否真实。

## 2026-12-12 试读 Terminal-Bench 榜单

- **入口**：[旧地址](https://www.tbench.ai/leaderboard)返回 HTTP 308，转向[首页](https://www.tbench.ai/)。首页标为 4.1 版，清单备注仍成立。
- **怎么试的**：直接请求首页，按表头核对每行的名次、模型、agent 和解决率。第一张表有 10 行占位，没有成绩。另一张表有 59 行实值，多了发布日期列，费用和 token 的顺序也不同。按第一张表或固定列号取值会误报空榜或读错列。
- **并列**：有两行同为第 3 名，解决率都为 65.8%，agent 都是 Claude Code，模型不同。下一行已经是第 5 名。按名次或 agent 去重都会漏一行。按模型栏完整值和 agent 配对，本次得到 59 个不同组合。

## 2026-12-12 展开 skills.sh 折叠项时复核名次

- **怎么试的**：用未登录的 Chrome 打开 [Trending](https://www.skills.sh/trending)，仅展开榜首仓库，向下滚动后回到顶部。没有安装或运行任何 skill。
- **结果**：初始页面有 174 个详情链接，动态列表加载后，顶部能读取 28 个。首页同一仓库有两处折叠，分别标出另有 3 项和 4 项。只点第一处，第 2 至 4 名和第 68 至 71 名同时出现，顶部仍是 28 个链接。滚动后可读范围改变，回到顶部后内容与展开时一致。
- **影响**：只取最后一屏会丢掉前面的项目。同仓库可以占据不连续的名次，不能把两段折叠数加到同一个名次后。此次只核对局部展开和滚动，没能核实全榜覆盖。

## 2026-12-12 skills.sh 上的网站来源

- **怎么试的**：上一轮的初始页面里，174 个详情链接有 6 个以 `/site/` 开头，来自 5 个不同域名。没有把折叠项计算在内。
- **核对**：[lark-shared](https://www.skills.sh/site/open.feishu.cn/lark-shared) 的 Source 指向飞书开放平台，[anti-prose-slop](https://www.skills.sh/site/proseify.xyz/anti-prose-slop) 指向 Proseify。此前核过的两份 agent-browser 详情直接指向 GitHub 仓库。清单已改正“都对应 GitHub 仓库”。没能核实网站背后是否另有仓库。

## 2026-12-12 核对 skills.sh 的时间窗口

- **Trending**：再次打开[榜单](https://www.skills.sh/trending)，页签为 Trending (24h)，网页标题和简介都写本周。两者不一致。没能核实实际窗口，不能直接用页面读数计算一天新增安装量。
- **Hot**：[页面](https://www.skills.sh/hot)简介写明把最近一小时与昨天同一小时作比较。初始页面读取 174 个未折叠条目，带加号的数值依次持平或下降。第 17 名两列为 18 和 +16，第 18 名为 39 和 +15。只看前一列会把这两行顺序排反。
- **边界**：[官方说明](https://www.skills.sh/docs)提到统计依据是命令行工具的匿名安装数据。此处只核对页面指标和本次已显示的名次，未核实折叠项或真实安装行为。

## 待定

- 对只标网站的 skill，可以先按完整详情地址保留，也可在核实仓库后才计入项目数。建议榜单保留详情地址，同 GitHub 对照时只合并有明确仓库依据的项。同一网站也有多个不同的 skill。

- 可在提取榜单时直接合并仓库，或先保留仓库、skill 名和页面名次，和 GitHub 对照时再按仓库合并。建议后者，同仓库可能有多个包，同名包也能来自不同仓库。
