# 竞品做法：按问题整理

> 和 [同类项目调研](similar-projects.md) 互补：那份按项目讲，这份按我们遇到的问题讲，每次讨论到一个问题就补一节。

## 官网：现成的抓取规则能复用多少（2026-12-09）

**背景**：官网的日常收集定了用抓取规则（见 [决定记录](../decisions/official-sites.md)）。官网清单的 54 个来源里，20 个有 RSS，不用写规则；剩下 34 个，查了竞品有没有现成的规则。

| 情况 | 个数 | 来源 |
|---|---|---|
| RSSHub 有规则 | 7 | ChatGPT 版本说明；Anthropic Newsroom、Research；DeepSeek News、Change Log；Cursor Blog、Changelog |
| Olshansk/rss-feeds 有规则 | 1 | Claude 的 Changelog（claude.com/changelog）。它也有 Anthropic Newsroom、Research 和 Cursor Blog 的规则，和上一行重复 |
| 官方自己有 RSS，只是不在总页上 | 1 | Grok Release notes：Grok、Grok Bot、Grok Build、API 四个分页各有一个 RSS |
| 有规则，但已经坏了 | 1 | SpaceXSI News：Olshansk 还按 x.ai/news 抓，x.ai 已经跳到 spacexsi.com，它发布的 feed 停在 2026-09-28，官网 10-22 还有新文章 |
| 没人写过 | 24 | OpenAI 3 个、Anthropic 5 个、Google 9 个、Meta 5 个、xAI 2 个 |

**两个可借的项目**：

- [RSSHub](https://github.com/DIYgod/RSSHub)：规则最多，2026-11 还在更新。许可证是 AGPL-3.0：把代码抄进来，我们的项目也得用 AGPL；只把它当成一个单独的服务跑，读它输出的 RSS，就没有这个问题。
- [Olshansk/rss-feeds](https://github.com/Olshansk/rss-feeds)：764 星，2026-12-10 还有推送，许可证 MIT，可以借代码。除了每个网站的规则，还有一套通用的辅助代码：卡片式列表、页面里嵌的数据、日期解析、feed 检查。它的 Anthropic Newsroom、Research 规则要开浏览器（Selenium）。

**其他竞品帮不上**：AIHOT 开源版的 18 个示范来源都是 RSS；ai-news-radar 只做了有 RSS 的几家官方博客。

**试跑时实际用上的**（2026-12-09，只读了规则，自己重写，没有运行别人的代码）：

- 用上了：Olshansk 的 `anthropic_listing.py`（读 Next.js 页面里嵌的 `initialPage.posts`），几乎原样用在 Anthropic 的 Newsroom、Research、Institute 三个来源；`claude_changelog.py` 用在 Claude 的 Changelog；`cursor_blog.py` 的选择器当天还能匹配 18 篇里的 17 篇。
- 坏了：Olshansk 的 `xainews_blog.py`，x.ai/news 对普通请求返回 403，它的选择器在 spacexsi.com/news 上一个都匹配不到。
- 没用上：RSSHub 的规则。

**结论**：竞品规则能省一部分工夫，但大头（24 个）还是要自己写；借来的规则也会悄悄失效，所以不管借不借，都要有自己的自检。
