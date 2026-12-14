# 怎么收集新闻

> 什么时候用：每次收集 [news.md](news.md) 里的网站时。
> 范围：目前只写了"怎么打开页面"这一部分。收哪些栏目、多久收一次、怎么过滤和合并，都还没定。
> 原因和当时的数据见 [决定记录](../../decisions/news.md)。

## 怎么打开页面

按顺序试，前一种拿得到，就不用后一种：

1. **直接请求**：普通的网页请求。有 RSS 的也算这一种。
2. **agent 自己的浏览器**：不登录。用在直接请求被挡、但浏览器能打开的网站上。
3. **用户自己的 Chrome**：用在前两种都拿不到的网站上，或者正文要订阅才能看的时候。做法见下一节。

## 用用户自己的 Chrome

有些付费网站，只有在用户自己的 Chrome 里才能看：那里有用户的登录状态和订阅。

**前提**

- 用户的电脑开着，Chrome 开着。
- agent 能操作这个 Chrome。
  - 在 Claude Code 里，靠的是 Claude in Chrome 扩展，这是 Claude 专属的功能。
  - 换别的 agent，要用它自己操作本机 Chrome 的办法，比如 chrome-devtools MCP。没有这类办法的 agent 走不了这一步，这些网站就只能收到前两种方式拿得到的内容。

**规矩**

- 靠的是用户在 Chrome 里已有的登录和订阅。agent 不登录、不输密码、不过人机验证，遇到就停下报告。
- 只读。不点订阅、不改账号设置、不退出登录。
- 在新标签页里做，做完关掉，不动用户自己开着的标签页。
- 读到的付费正文只用来弄清事件、写摘要。不保存原文，也不把原文转出去。对外只给标题、自己写的摘要和原文链接。
- 每家只打开需要的页面，不连续快速翻页。

**限制**

- 只能在用户自己的电脑上跑，不能放到服务器上无人值守。
- 别人没有同样的订阅，用这个项目时拿不到同样的内容。

## 各站的情况

2026-12-07 在没登录的情况下测的，每家抽了一两篇文章。"收费"指网站在文章页的代码里自己标了不免费。用户的 Chrome 还没实测过。

| 名称 | 文章收费吗 | 直接请求 | agent 的浏览器（未登录） |
|---|---|---|---|
| Techmeme | 免费 | 能拿到 | 没试 |
| The Guardian | 免费 | 能拿到全文 | 没试 |
| NBC News | 免费 | 能拿到全文 | 没试 |
| BBC | 没有收费标注 | 能拿到全文 | 没试 |
| CNBC | 新闻没有收费标注，CNBC Pro 收费 | 能拿到全文 | 没试 |
| Politico | 欧洲版抽查的一篇没有收费标注，Politico Pro 收费 | 欧洲版能拿到，美国版被挡 | 没试 |
| Bloomberg | 收费 | 被挡 | 能打开，只有开头一段 |
| The Wall Street Journal | 收费 | 被挡 | 能打开，只有开头一段 |
| Reuters | 收费 | 被挡 | 能打开，这次看到了全文 |
| Forbes | 收费 | 被挡 | 能打开，这次看到了全文 |
| Fast Company | 收费 | 被挡 | 能打开 |
| Nikkei Asia | 收费 | 能拿到，只有开头部分 | 没试 |
| Business Insider | 收费 | 能拿到 | 没试 |
| Fortune | 收费 | 能拿到 | 没试 |
| South China Morning Post | 收费 | 能拿到 | 没试 |
| Scientific American | 收费 | 能拿到 | 没试 |
| CNN | 收费 | 能拿到 | 没试 |
| Financial Times | 没验证到 | 被挡 | 弹人机验证 |
| The New York Times | 没验证到 | 被挡 | 被判定为机器人 |
| The Washington Post | 没验证到 | 请求失败 | Access Denied |
| The Atlantic | 没验证到 | 被挡 | 卡在安全验证 |
| Axios | 没验证到 | 被挡 | 卡在安全验证 |
| The Verge、Wired、MIT Technology Review、Tom's Hardware | 没测 | 没测 | 没测 |

按这张表，最可能要用到用户 Chrome 的是两类：

- 前两种方式都打不开的：Financial Times、The New York Times、The Washington Post、The Atlantic、Axios。
- 打得开、但没登录只有开头的：Bloomberg、The Wall Street Journal、Nikkei Asia。
