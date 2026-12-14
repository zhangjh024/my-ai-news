# 决定记录：新闻

> 2026-12-12 之前的讨论没有补记，比如 T1、T2 是怎么分的、聚合站为什么只收 Techmeme。

## 2026-12-12 付费网站可以用用户自己的 Chrome 看

- **定了什么**：收集 [news.md](../sources/news/news.md) 里的网站时，打开页面按三步试：直接请求、agent 自己的浏览器（不登录）、用户自己的 Chrome。第三步用在前两步都拿不到的网站上，或者正文要订阅才能看的时候。做法和规矩写在 [how-to-collect-news.md](../sources/news/how-to-collect-news.md)。
- **为什么**：用户说 news.md 里有些付费网站，只有在他自己的 Chrome 上能看。2026-12-07 的测试也显示，不登录时有 5 家前两步都打不开，另有几家只能看到开头。
- **依赖 agent 专属功能**：在 Claude Code 里，操作用户的 Chrome 靠 Claude in Chrome 扩展。换别的 agent 要用它自己的办法，比如 chrome-devtools MCP；没有的话走不了第三步。
- **没选的**：
  - 把用户的扩展装进 Claude 的内置浏览器。Claude 没有安装扩展的工具，也不确定内置浏览器支不支持。
  - 用绕付费墙的扩展读全文。Claude 不做：这违反这些网站的条款，开源项目还会把内容转出去。第三步靠的是用户正常的登录和订阅。
  - 付费网站一律只收标题和导语。前两步拿得到的仍然这样收；第三步是在这之外多一条路。
- **当时的数据**（2026-12-07，未登录，每家抽一两篇文章，逐站结果在方法文档的表里）：
  - 网站自己标了免费、或者没有收费标注并且能拿到全文的：Techmeme、The Guardian、NBC News、BBC、CNBC、Politico（欧洲版）。
  - 网站在文章页代码里标了收费的 11 家：Bloomberg、The Wall Street Journal、Reuters、Forbes、Fast Company、Nikkei Asia、Business Insider、Fortune、South China Morning Post、Scientific American、CNN。
  - 直接请求和内置浏览器都被拦的 5 家：Financial Times（人机验证）、The New York Times（判定为机器人）、The Washington Post（Access Denied）、The Atlantic 和 Axios（安全验证）。
  - Bloomberg 和 The Wall Street Journal 在内置浏览器里能打开，但只有开头一段。2026-12-06 Bloomberg 在内置浏览器里弹过人机验证，12-07 没弹。
  - 当天 Claude in Chrome 没连上，用户的 Chrome 没有实测。

## 待定

- 用户的 Chrome 还没实测：哪些网站在里面确实能看全文、会不会遇到人机验证。
- The Verge、Wired、MIT Technology Review、Tom's Hardware 的收费和访问情况没测。
- 每家收哪个栏目。
- 要不要"Techmeme 打底、各家 AI 栏目补漏"。2026-12-07 提过，没定。当时的测试：Financial Times、The New York Times、The Wall Street Journal 在 12-04 到 12-07 发的 AI 相关报道，上了 Techmeme 头条的分别是 25 篇里 8 篇、10 篇里 2 篇、19 篇里 3 篇；没上的里面，大的公司和资本新闻 Techmeme 多数用了别家的报道，政策、政治和特稿它没有。
- 多久收一次、怎么过滤出 AI 相关的、怎么按事件合并。
