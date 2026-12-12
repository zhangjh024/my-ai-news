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

## 待定

- 可在提取榜单时直接合并仓库，或先保留仓库、skill 名和页面名次，和 GitHub 对照时再按仓库合并。建议后者，同仓库可能有多个包，同名包也能来自不同仓库。
