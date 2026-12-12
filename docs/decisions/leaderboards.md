# 决定记录：榜单

## 2026-12-12 复核 Arena 公开入口

- 使用未登录的 Chrome 打开清单中的 Arena 榜单地址，返回 HTTP 403 和 Cloudflare 验证页。看到验证就停止，没有继续请求子榜。
- 没能核实榜单正文、子榜名称和最近更新时间。这次结果只能说明本次访问受限，不能判断榜单是否停更。

## 2026-12-12 试读 skills.sh 的 Trending

- **怎么试的**：直接打开[榜单](https://www.skills.sh/trending)，选中的是 Trending (24h)。第一条标为第 1 名，下方提示同仓库另有 3 项，下一个展开的名次是第 5。只数初始页面上的详情链接会漏掉折叠项，用行号推算名次也会出错。
- **同名对照**：第 6 名和第 57 名都叫 agent-browser。分别从[前者](https://www.skills.sh/vercel-labs/agent-browser/agent-browser)和[后者](https://www.skills.sh/beltsh/superpowers/agent-browser)打开仓库，确认是 [vercel-labs/agent-browser](https://github.com/vercel-labs/agent-browser) 和 [beltsh/superpowers](https://github.com/beltsh/superpowers)。只按名称会误合并。本次没能核实安装量是否真实。

## 待定

- 可在提取榜单时直接合并仓库，或先保留仓库、skill 名和页面名次，和 GitHub 对照时再按仓库合并。建议后者，同仓库可能有多个包，同名包也能来自不同仓库。
