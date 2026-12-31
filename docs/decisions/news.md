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
- **当时的数据**（2026-12-07，未登录，每家抽一两篇文章，逐站结果当时在方法文档的表里；12-14 那张表改成只按用户的 Chrome 能看到多少来写，12-07 的逐站结果在 git 历史里）：
  - 网站自己标了免费、或者没有收费标注并且能拿到全文的：Techmeme、The Guardian、NBC News、BBC、CNBC、Politico（欧洲版）。
  - 网站在文章页代码里标了收费的 11 家：Bloomberg、The Wall Street Journal、Reuters、Forbes、Fast Company、Nikkei Asia、Business Insider、Fortune、South China Morning Post、Scientific American、CNN。
  - 直接请求和内置浏览器都被拦的 5 家：Financial Times（人机验证）、The New York Times（判定为机器人）、The Washington Post（Access Denied）、The Atlantic 和 Axios（安全验证）。
  - Bloomberg 和 The Wall Street Journal 在内置浏览器里能打开，但只有开头一段。2026-12-06 Bloomberg 在内置浏览器里弹过人机验证，12-07 没弹。
  - 当天 Claude in Chrome 没连上，用户的 Chrome 没有实测。

## 2026-12-14 日常自动采集不依赖用户的 Chrome

- **定了什么**：日常自动采集只用程序自己能读到的入口。用户的 Chrome 只留作手动补充：某件事值得细看、正文又要订阅时，再让 agent 去读，读完只写摘要。12-12 定的打开页面三步顺序不变，第三步不进日常采集。（2026-12-19 起有 10 家例外，见"Bloomberg 改用本机 Chrome 读"和"另外 9 家也用本机 Chrome 读"两条。）
- **为什么**：
  - 操作用户的 Chrome 靠 Claude in Chrome，这是 Claude 专属的功能，换别的 agent 不一定能用。
  - 交不给系统的定时任务，电脑和 Chrome 要一直开着，遇到验证没人处理。
  - 项目开源后，别人没有同样的登录和订阅。
- **没选的**：让程序通过远程调试接口直接操控用户的 Chrome。技术上能定时，但上面后两条问题还在，网站还可能因为自动化操作限制用户的账号。
- **当时的数据**：
  - 2026-12-12 程序直接请求 26 家首页，15 家能读，11 家打不开：Reuters、The Wall Street Journal 返回 401；Financial Times、The New York Times、Axios、Politico、Forbes、The Atlantic、Fast Company 返回 403；The Guardian 要求稍后再试；The Washington Post 超时。
  - 2026-12-14 在用户的 Chrome 里把 26 家首页各打开一遍，没有打开文章。24 家正常显示标题列表，上面 11 家里有 9 家能打开。Financial Times 弹安全验证页（403）。Reuters 第一次能打开，连续打开三次后显示"访问暂时受限"。
  - 同一天后来，在用户的 Chrome 里给程序拿不到全文的 12 家各打开一篇文章，没登录，也没点页面上的任何东西：
    - 能看到全文的 9 家：The New York Times（约 1950 词）、Politico（约 1400 词）、NBC News 的订阅专享文章（约 1075 词，程序只拿到 23 词）、Forbes（约 1040 词）、Financial Times（约 910 词，网站标 896 词）、The Washington Post（约 610 词）、Reuters（约 600 词）、Fast Company（网站标了免费：页面先显示一部分，其余要点"展开"，网站在 JSON-LD 里标注的正文 851 词）、The Wall Street Journal（约 1230 词，但第一次打开只显示开头两段，两次结果不同）。
    - 看不到全文的 3 家，和程序拿到的一样：Bloomberg（开头两段约 90 词，其余模糊）、Nikkei Asia（只有第一段 50 词）、Tom's Hardware（其余 6 段要注册）。
    - Financial Times、Politico、Reuters 打开时先显示几秒自动检查（"Just a moment"、"Verifying the device"），页面上没有要点的东西，过一会儿自己通过。
    - 多数网站的页面上显示登录按钮。看起来全文靠的是网站给普通浏览器的免费篇数，不是订阅，读多了可能用完。
  - 同一天程序直接请求 Techmeme 的首页、订阅和全部标题页（/river），都能读。标题页有 216 条，覆盖 12-09 到 12-14，其中 136 条出自清单上的 20 家媒体，最多的是 Bloomberg 37、Financial Times 14、Reuters 12、The New York Times 11、Axios 11、The Wall Street Journal 10。

## 2026-12-14 另建一个只收新闻的项目，范围是全球综合含国内

- **定了什么**：
  - 用户提出另建一个独立项目，只收新闻，每天整理当天的大新闻、出一份简报。内容范围是全球综合，包括和中国有关的新闻，不只是 AI。
  - 信源沿用现在的 news.md，不另加国内新闻网站。中国相关的新闻从清单上的媒体里来。
  - my-ai-news 保持现状：新闻部分继续只收和 AI 有关的，news.md 和方法文档原样保留。新项目复制一份做起点。
- **为什么**：用户想每天看到当天的大事，不只是 AI。
- **没选的**：
  - 另加国内新闻网站。讨论时提过，用户明确不加。
  - 只收国际新闻，不含中国相关。
  - 只看国际、经济、科技等几个领域。
  - 把新闻部分从 my-ai-news 移到新项目。用户要求保持 my-ai-news 现状。
- **当时的数据**：news.md 的 26 家全是英文媒体，T1 是按"首发 AI 大新闻"挑的。

## 2026-12-14 和 AI 有关的报道都收，不按类别过滤

- **定了什么**：
  - news.md 里各家和 AI 有关的报道都收，包括报道官方发布的。
  - 融资并购、政策监管、诉讼、人事、芯片和供应链、调查报道、对官方发布的独立评价，是官网不会写、新闻独有的内容，但不拿来当过滤条件。
  - 每条只存标题、链接、发布时间、媒体名和页面上现成的导语，不存正文。（同一天后来改了：要拿正文，见下一条。）
  - 怎么判断一条和 AI 有没有关系，还没定，见待定。
- **为什么**：
  - 筛选会把媒体报道某次官方发布的文章和官网原文归成同一件事，`--cross-platform` 看的就是这种多渠道重合。采集时就去掉这类报道，这种对照就做不成了。
  - 官网清单现在只有 6 家公司，其他公司的发布，官网这条线收不到。
- **没选的**：只收官网不会写的那几类。这是 12-14 讨论时 agent 先提的，核对筛选程序后改了建议，原因见上。
- **当时的数据**：
  - 归成一件事的规则在 `src/my_ai_news/events.py` 的 `_attach_media`：发布方、产品要和官网一致，发布时间要和官网完全一致，标题目前只认"某公司 announces / launches / releases / introduces 某产品"这类句式。新闻目前只接了 The Verge 首页，它不分话题全收，是不是 AI 相关由筛选按规则判断。
  - 官网清单的 6 家：OpenAI、Anthropic、Google、DeepSeek、Meta、xAI。
  - 12-14 试读各家入口：直接请求打不开的 11 家里，9 家的官方 RSS 能读，其中只有 3 家是 AI 栏目，另外 6 家是科技栏目或全站；另有 11 家的 AI 栏目页能直接读。

## 2026-12-14 新闻要拿到正文，逐家实测了读法

- **定了什么**：
  - 用户要求按 news.md 逐家实际采集，解决正文的获取、提取和保存，给后面判断"是不是 AI、是不是同一件事、重不重要"打底。这一条改了上一条里"不存正文"那一点。
  - 正文只取网站公开给匿名访客看的部分：页面上显示的段落，或网站自己在 JSON-LD 里标注的正文。页面框架的数据块（如 `__NEXT_DATA__`）不读，标成隐藏的段落不读，网站只给订阅者看的区块不读。不登录、不注册，不换浏览器去开已经拒绝程序的网站，robots.txt 不允许的文章页不读。
  - 每家怎么找文章、正文从哪里来、按什么顺序提取，写在 `config/news-sites.toml`。程序是独立的试读命令 `./news news-text`，结果存进采集库的 `news_articles` 表，不动 gather、筛选和日报。
  - 网页另存一份去掉脚本和样式的副本，隐藏的和订阅专享的文字只留字数，默认保留 14 天。改了提取规则可以用 `--replay` 离线重新提取，不用再请求网站。
  - 每篇标一个完整度：全文、只有开头、只有导语、只有标题。正文只给后面的判断用，不进日报。
- **为什么**：
  - 只有标题和导语，判断是不是 AI 相关会漏。试读的文章里，卫报 16 篇中标题或导语带 AI 关键词的有 12 篇，加上正文是 16 篇；Business Insider 从 13 篇变成 16 篇，NBC News 的 8 篇报道从 5 篇变成 7 篇（不算购物推荐和视频页）。
  - 正文里的外链（官方公告、论文、别家报道）可以帮着把同一件事归到一起。
- **依赖 agent 专属功能**：没有。普通命令行程序加配置文件，换 agent 一样能跑。
- **没选的**：
  - 用 agent 自己的无界面浏览器去开直接请求返回 403 的网站（The New York Times、Politico、The Washington Post、Forbes、Fast Company）。12-14 准备试的时候，被 Claude Code 的权限检查拦下，理由是绕过网站的拦截。这类网站也随时可能加强拦截，做不成稳定的日常采集。
  - 读页面框架数据里的正文。日经亚洲把只给订阅者看的正文放在这里，读了就等于绕过付费墙。
  - 冒充搜索引擎的爬虫、借道存档网站、注册账号。
  - 存完整的原始网页。CNN 一页压缩后就有 1.2 MB。去掉脚本和样式后，104 页从 19.6 MB 降到 2.0 MB；用副本重新提取，103 页结果完全一致，另 1 页只差一个链接里 é 的写法。
- **当时的数据**（2026-12-14 试读两轮，每家最多 16 篇，共存 350 篇）：

| 网站 | 正文从哪来 | 结果 | 说明 |
|---|---|---|---|
| The Guardian、BBC、Wired | 文章页 | 全文 | 免费。卫报有 1 篇是漫画，只有导语 |
| CNBC | 文章页 | 16 篇里 15 篇全文 | 另 1 篇是 2023 年的股市展望追踪页 |
| The Verge、Business Insider、Fortune、Scientific American、CNN | 文章页 | 全文 | 网站标了收费，但对匿名访客给全文（按月计篇数的那种收费） |
| South China Morning Post | 文章页里的 JSON-LD | 全文 | 页面直接给的只有前几段，其余由脚本显示 |
| Axios、The Atlantic、MIT Technology Review | 订阅 | 全文 | 订阅里自带全文。Axios、The Atlantic 的文章页返回 403 |
| NBC News | 文章页 | 8 篇报道里，免费的 3 篇全文，订阅专享的 5 篇只有开头（21–42 词） | 和 AI 关系最直接的几篇都是订阅专享。另存了 8 篇购物推荐和视频页，是改入口规则之前读进来的，现在的规则不再收 |
| Nikkei Asia | 文章页 | 收费文章只有开头（第一段 26–86 词），免费文章全文 | |
| Tom's Hardware | 文章页 | 只有开头或只有导语 | 注册墙：其余段落标为隐藏，填邮箱注册后才显示 |
| The Wall Street Journal | 订阅 | 只有导语（约 20 词） | robots.txt 对不具名的程序写 Disallow: /，文章页返回 401 |
| Financial Times、The New York Times、Politico、Fast Company | 订阅 | 只有导语（5–33 词） | 文章页返回 403 |
| The Washington Post | 订阅 | 只有导语 | 文章页请求超时 |
| Bloomberg、Reuters、Forbes | Techmeme 首页 | 只有导语：Techmeme 写的标题，加原文第一句（18–32 词） | 入口和文章页都挡程序。当天首页上 Bloomberg 2 组、Reuters 3 组、Forbes 0 组 |

  - 全文的字数中位数：CNBC 736、Axios 553、The Verge 747、Wired 1031、Business Insider 410、Fortune 861、The Guardian 865、South China Morning Post 742、The Atlantic 1358、Scientific American 706、BBC 809、CNN 1099、NBC News 765（只算 3 篇报道，不算购物推荐）、MIT Technology Review 1063。
  - 和网站自己标的字数对照：CNN 1099 对 1075（JSON-LD 的 wordCount），MIT Technology Review 1175 对 1191；Business Insider、Wired、The Verge、NBC News 和各自 JSON-LD 里的正文相差在 1% 以内。
  - 第一轮用时 93 秒，第二轮 64 秒。第二轮只读没存过的文章，只读订阅的几家都是 0 条新的。
  - 发布时间和作者各家都有；关键词 BBC、Scientific American、The Atlantic、Tom's Hardware 没有；栏目 BBC、Scientific American 和只读订阅的几家没有。
  - 共享请求客户端（`src/my_ai_news/http.py`）把任何 Retry-After 响应头都当成停止信号。The Verge、Nikkei Asia、The Atlantic、Fast Company 的 robots.txt 正常返回时也带 Retry-After: 0，news-text 读 robots.txt 时绕开了这个客户端。

## 2026-12-14 清单不按收费评定，只看用户的 Chrome 能不能访问

- **定了什么**：
  - 方法文档里每家的清单，只写网站和对应的收集方法，不写收费还是免费。衡量一家网站，只看用户的 Chrome 里能看到多少。
  - [how-to-collect-news.md](../sources/news/how-to-collect-news.md) 的表改成四栏：名称、用户的 Chrome 里能看到、日常怎么收（程序）、程序拿到多少。"文章收费吗"和"agent 的浏览器"两栏去掉，12-07 的逐站结果在 git 历史里。
  - 待定里"标了收费、但对匿名访客给全文的网站，全文存不存"一条撤掉：不再按收费区分，这几家和别家一样，全文存在本地、只给判断用。
- **为什么**：用户要求的。12-14 的实测也显示，网站标没标收费，和实际能看到多少对不上：标了收费的多数能看到全文，没标的 Tom's Hardware 反而要注册。
- **没选的**：保留"文章收费吗"一栏。
- **没改的**：程序仍然记录网站在文章页上标的收费标记（`paid` 字段），提取时用它判断一篇是不是只有开头。清单和文档里不再拿它来分类。
- **当时的数据**（2026-12-14，在用户的 Chrome 里给之前没测的 14 家各打开一篇，没登录，没点页面上的东西）：
  - 能看到全文的 12 家：The Guardian、Wired、The Verge、BBC、CNBC、Business Insider、Fortune、Scientific American、CNN、Axios、The Atlantic、MIT Technology Review。Techmeme 首页能打开。
  - South China Morning Post 只显示开头几段（约 170 词，网站标注的正文 533 词），页面提示后面的内容被广告拦截、VPN 或隐私设置挡住。程序读这一篇能拿到全文。
  - 加上同一天先测的 12 家，26 家里用户的 Chrome 看不到全文的是 4 家：Bloomberg、Nikkei Asia、Tom's Hardware、South China Morning Post；The Wall Street Journal 两次结果不同。

## 2026-12-19 Bloomberg 改用本机 Chrome 读

> 这是当天最初的试采办法。后续扩大了栏目范围，现行步骤见 [Bloomberg 采集流程](../sources/news/how-to-collect-news.md#bloomberg-采集流程)。

- **定了什么**：
  - Bloomberg 改用本机 Mac 上用户的 Chrome 来读：打开 AI 栏目页 `https://www.bloomberg.com/ai` 拿文章列表，再打开文章读公开的开头。
  - 只能在这台 Mac 的 Chrome 里读。换别的电脑、放到服务器上都读不了。
  - 这是 12-14"日常自动采集不依赖用户的 Chrome"的例外，只对 Bloomberg。别的网站照旧。（同一天后来又加了 9 家，见下一条。）
  - 程序这边不变：程序仍然读不了 Bloomberg，Techmeme 首页上的 Bloomberg 报道照样补进来。
- **为什么**：程序请求 Bloomberg 的 AI 栏目页和文章页都返回 403，只能靠 Techmeme 首页，每次零到三条，每条只有一句摘录。用户的 Chrome 能打开 AI 栏目页，一次看到二十多篇近两天的文章，每篇还能读到一百词左右的开头。
- **依赖 agent 专属功能**：在 Claude Code 里，操作用户的 Chrome 靠 Claude in Chrome 扩展。换别的 agent 要用它自己操作本机 Chrome 的办法（见 AGENTS.md"本机浏览器采集"），没有的话 Bloomberg 只剩 Techmeme 的摘录。
- **没选的**：
  - 继续只靠 Techmeme。
  - 读 Bloomberg 的 RSS（`https://feeds.bloomberg.com/technology/news.rss`）。在用户的 Chrome 里打开会跳到主站，弹出要按住按钮的人机验证。
- **当时的数据**（2026-12-19 约 06:05 至 06:10 UTC，Bloomberg 没登录，逐页结果见[本机浏览器采集调研](../research/browser-collection.md)）：
  - AI 栏目页列了 28 篇文章，12-18 发的 19 篇，12-19 的 4 篇，其余是 11-09 到 12-17 的旧文，底部有 Load more。
  - 抽查 2 篇文章，分别显示 78 词和 130 词，后面模糊。网站标注的摘要 22 到 30 词。
  - 打开第 5 个页面（RSS 地址）时出现人机验证，按约定停下，没有操作。

## 2026-12-19 另外 9 家也用本机 Chrome 读，其余继续用程序

- **定了什么**：用户让 agent 把 `config/news-sites.toml` 里的网站都在他的 Chrome 里逐个看一遍，看完按下面的分法定：
  - **继续用程序的 13 家**：The Guardian、Wired、The Verge、BBC、CNBC、Business Insider、Fortune、Scientific American、CNN、South China Morning Post、Axios、The Atlantic、MIT Technology Review。程序已经拿到全文，Chrome 不读这几家。
  - **用 Chrome 读全文的 7 家**：The Wall Street Journal、Financial Times、Politico、The Washington Post、Fast Company、Forbes，以及 NBC News 的订阅专享文章。每天只读少量值得读的文章，不是把列表上的都读一遍。
  - **只用 Chrome 读列表的 2 家**：Reuters、The New York Times。起初打开 AI 栏目页拿标题和日期，文章页先不开。两家后来都扩大了栏目范围，见 [Reuters 采集流程](../sources/news/how-to-collect-news.md#reuters-采集流程)和 [NYT 采集流程](../sources/news/how-to-collect-news.md#nyt-采集流程)。
  - **不变的 3 家**：Bloomberg 按上一条办。Nikkei Asia、Tom's Hardware 在 Chrome 里也只有开头，继续用程序。
  - 程序这边不变：上面 9 家原来由程序读的订阅和 Techmeme 首页照旧读。Chrome 读是在这之外多读一份，不在 `./news news-text` 里。
  - Chrome 里的规矩照旧，见 [how-to-collect-news.md](../sources/news/how-to-collect-news.md)：不登录、不点验证，被拦下就停这一家；读到的正文只用来弄清事件、写摘要，不保存原文。新加一条：同一网站两次打开之间至少隔 10 秒。
  - 12-14"日常自动采集不依赖用户的 Chrome"的例外，从 Bloomberg 一家扩大到这 10 家。
- **为什么**：
  - 7 家在 Chrome 里能看到全文，程序只拿到导语，Forbes 连入口都没有。
  - 13 家程序已经有全文，Chrome 补不了什么，还会用掉用户在这些网站的免费篇数。
  - Reuters、The New York Times 的文章页把这个 Chrome 当成机器人拦了，栏目页还能打开。
- **依赖 agent 专属功能**：和上一条一样，在 Claude Code 里靠 Claude in Chrome 扩展。换别的 agent 要用它自己操作本机 Chrome 的办法，没有的话这 10 家只剩程序拿到的导语和 Techmeme 的摘录。
- **没选的**：
  - 26 家都改用 Chrome 读。Scientific American 12-14 在 Chrome 里还是全文，12-19 已经要订阅，程序读它一直是全文。
  - Reuters、The New York Times 也用 Chrome 读文章。
  - 只有 Bloomberg 用 Chrome，其余不变。
- **当时的数据**（2026-12-19 约 06:13 至 06:50 UTC，各网站都没登录，每家开栏目页和一篇文章，同一网站两次打开之间隔 10 秒以上，全程约 55 个页面。逐站结果见[本机浏览器采集调研](../research/browser-collection.md)）：
  - 26 家的列表页都能打开。Financial Times 先过了约 24 秒的自动检查。Politico 没有 AI 栏目页，CNN 没找到，这两家用的是科技栏目。
  - 抽查的文章里，全文的 18 家：上面 13 家里除 Scientific American、South China Morning Post 以外的 11 家，加上用 Chrome 读全文的 7 家。字数从 The Verge 的 194 词到 The Atlantic 的约 1760 词；The Wall Street Journal 789 词，Financial Times 827 词，The Washington Post 约 1200 词，Forbes 约 1290 词，NBC News 的订阅专享文章 939 词。
  - South China Morning Post 页面只显示约 160 词，网站标注的正文 672 词能读到。
  - 只有开头的 4 家：Bloomberg（78 和 130 词）、Nikkei Asia（40 词）、Tom's Hardware（约 200 词）、Scientific American（约 100 词，免费篇数用完）。
  - 被拦的 2 家：Reuters 文章页显示"访问暂时受限"，The New York Times 显示"怀疑你是机器人"。加上 Bloomberg 的 RSS 地址，这一轮有 3 家拦了这个 Chrome。Reuters 列出的可能原因里有"使用开发者或检查工具"，是不是扩展被识别了，没能核实。
  - 栏目页上混着别的内容：Forbes 的 59 个链接里约 15 个是付费推广、企业专栏或视频，抽到的一篇讲的是学生贷款；Politico 科技栏目 30 篇里 18 篇和 AI 有关；Fast Company、Business Insider、CNBC、South China Morning Post 也混着专题或侧栏新闻。

## 2026-12-19 新闻站需要手动验证时保留页面

- **定了什么**　新闻采集按[跨平台约定](general.md#2026-12-19-浏览器需要手动验证时请用户操作其他工作继续)执行。遇到手动验证，保留标签页，请用户在本机 Chrome 操作。等待时先做其他工作，恢复后从中断的栏目或文章继续。没有验证入口的明确拒绝仍然停止。
- **为什么**　用户希望自己接手验证，同时继续采集。只靠聚合站会漏掉彭博 AI 栏目里的报道。
- **没选的做法**　关掉待验证页面，直接结束这家网站的试采，或重复打开同一个页面。
- **当时的数据**　[两次试采](../research/browser-collection.md)中，先在彭博 AI 栏目遇到手动验证，后来直接从已打开的栏目采到 28 篇报道和专题。对照前一轮 Techmeme River 的 53 个彭博链接，按原文地址相同的有 3 篇。两次入口的时间范围不同，不能据此推算覆盖率。

## 2026-12-19 Bloomberg 正文淡出时等原页显示稳定再判断

- **定了什么**　补充当天的 Bloomberg 采集约定。刚打开时正文淡出，先在原页稍等，再按实际可见的内容记录完整度。手动验证和明确的订阅限制仍按原约定处理。
- **为什么**　用户在同一篇文章上看到正文先淡出，稍后恢复可读。只看刚打开时的画面会低估可读范围。
- **没选的做法**　不凭第一次显示就记为只有开头，也不预设等几秒就一定能读到全文。
- **当时的数据**　[本机复测](../research/browser-collection.md)中，王毅谈 AI 治理的报道一次只读到 64 个英文词，另一次能看到文末，约 176 词。未测得从淡出到恢复所需的时间。

## 2026-12-19 Bloomberg 收 AI 和 Technology，筛选 Markets，最后用 Google News 查漏

- **定了什么**　在用户本机 Chrome 中收全 AI 和 Technology 两个栏目的文章列表。Markets 先收标题、链接和时间，筛选后再核实。最后用 Google News 限定彭博域名和同一时段查漏。程序仍从 Techmeme 首页补充线索。具体做法见[采集流程](../sources/news/how-to-collect-news.md#bloomberg-采集流程)。
- **为什么**　Technology 补到了 [Oracle 为 OpenAI 建设的数据中心供气管道延期](https://www.bloomberg.com/news/articles/2026-12-18/oracle-openai-data-center-gas-pipeline-delayed-for-three-months)和 [Black Box 得州数据中心追加订单](https://www.bloomberg.com/news/articles/2026-12-18/black-box-extends-rally-on-140-million-texas-data-center-order)。后者标题侧重股价，[公司公告](https://cdn.blackbox.com/cms/docs/investors/outcome-announcements/press-release-18122026.pdf#page=2)确认订单用于 AI 和云计算。Google News 还找到了三个栏目这次都没列出的[用 AI 与已故亲人对话的专题](https://www.bloomberg.com/news/features/2026-12-18/ai-chatbots-are-letting-people-talk-to-their-dead-loved-ones)。
- **没选的做法**　只看 AI 栏目或只看首批链接都会漏稿。Markets 逐篇打开又会花大量时间在普通行情上。[美光展望与美股行情的滚动报道](https://www.bloomberg.com/news/articles/2026-12-18/us-stock-futures-slip-as-micron-outlook-tempers-ai-enthusiasm)在 Markets 第 6 次展开后才出现，标题随行情变化，原文链接没变。
- **当时的数据**　用户完成手动验证后，按网址日期对照 12 月 18–19 日的普通报道和专题。AI 有 34 篇。Technology 的 26 篇中有 8 篇在 AI 未见，建议补收 2 篇。Markets 的 86 篇中有 79 篇在 AI 未见，初筛没有新增的 AI 要闻。后两个栏目各自多出的链接有 1 篇重合，三个栏目合计 120 个不同链接。这是一次列表抽样，未逐篇阅读全文。

## 2026-12-19 Reuters 收 AI 和 Technology，筛选 Legal 和 Business，最后用 Google News 查漏

- **定了什么**　在用户本机 Chrome 中收全 AI 和 Technology 的文章列表。Legal 和 Business 先收标题再筛选。最后用 Google News 限定路透域名和同一时段查漏。暂不开路透文章页，程序照旧从 Techmeme 首页补充线索。见[采集流程](../sources/news/how-to-collect-news.md#reuters-采集流程)。
- **为什么**　只看 AI 会漏掉 [日本的数据中心选址计划](https://www.reuters.com/technology/japan-unveils-data-centre-action-plan-activists-stress-follow-through-2026-12-18/)和[微软 AI 芯片专利诉讼](https://www.reuters.com/legal/legalindustry/microsoft-sued-over-technology-used-ai-processing-chips-2026-12-18/)等报道。Business 能补充行业线索，但也有大量普通财经消息，适合先筛标题。
- **没选的做法**　Markets、World、China 暂按需补看。本次它们没有在上述四个栏目之外再补到优先候选。[美司法部就英伟达芯片走私调查寻求问询官员的报道](https://www.reuters.com/world/us/us-justice-department-sought-question-lutnick-lieutenant-over-role-nvidia-chip-2026-12-18/)在 Legal、Business、World 和 China 都出现，只计一次。
- **当时的数据**　按原文网址日期对照 12 月 18–19 日的报道。七个栏目去重后共 100 篇。AI 栏目有 14 篇，初筛优先收 6 篇。Technology 补到 4 篇，Legal 再补 2 篇。Google News 按标题找到这 6 篇中的 5 篇，Techmeme River 未见这 6 篇。Business 只展开两次，Legal、Markets、World 和 China 只看首批，结果仅代表本次抽样。

## 2026-12-19 仅新闻渠道扩大收录范围

- **定了什么**　[news.md](../sources/news/news.md) 中各家媒体的报道，在采集和逐条判断时都按[七类新增范围](../sources/news/how-to-collect-news.md#新闻收录范围)收录。涵盖 AI 公司的融资并购与 IPO、财报股权等财务数据、高管变动与组织调整、自动驾驶监管与商业新闻、AI 相关行情与市场分析、全球资金因 AI 调整配置、AI 对其他行业的影响。收录后再判断重要性。
- **适用范围**　这次只调整新闻渠道。[12 月 15 日的跨平台决定](general.md#2026-12-15-ai-范围包括算力不包括-ai-公司的资本和人事)在其他渠道继续适用。统一判断标准升至第 3 版，其他渠道的第 2 版判断仍然有效。人工修正照旧保留。
- **为什么**　用户指出彭博关于全球基金转向印度的报道也值得收。资金转向其他市场以及 AI 对其他行业的影响，容易因标题主角是基金或其他行业而被略过。
- **没选的做法**　继续把相关行情、融资和人事报道只当背景，或把这次调整扩大到所有渠道。
- **当时的数据**　12 月 19 日彭博 AI 栏目试采的 40 条里，15 条标为“这期跳过”。其中 10 条是普通报道，9 条只看了栏目标题。[全球基金在印度寻找 AI 以外的增长机会](https://www.bloomberg.com/news/articles/2026-12-19/global-funds-bet-on-new-india-in-search-of-growth-beyond-ai)在 AI 和 Technology 首批列表都出现过，当时只凭标题按资金配置跳过。按新标准应收录并标明待补材料。只读核对本机第 2 版的 693 条判断，12 条新闻需要重判，其余 681 条继续有效。

## 2026-12-19 WSJ 收五个栏目，用 News Archive 扫全站，最后用 Google News 查漏

- **定了什么**　在用户本机 Chrome 收全 AI 和 Tech 的文章列表。Business、Markets & Finance 和 Politics 先收标题，按[新闻收录范围](../sources/news/how-to-collect-news.md#新闻收录范围)筛选。然后按纽约日期逐日扫 News Archive，最后用 Google News 查漏。程序照旧读科技订阅和 Techmeme 首页。见 [WSJ 采集流程](../sources/news/how-to-collect-news.md#wsj-采集流程)。
- **为什么**　[亚马逊配送眼镜](https://www.wsj.com/tech/amazon-smart-glasses-delivery-packages-christmas-748b00e1)在 AI 和 Tech 都出现，标题和导语没写 AI，程序筛掉了，正文确认用到了 AI。Business 第二页补到了[埃森哲的 AI 业务需求](https://www.wsj.com/business/earnings/accenture-posts-higher-revenue-as-bookings-climb-a143cd9b)，金融和政治栏目分别补到了 [AI 建设融资对公司债的影响](https://www.wsj.com/finance/investing/the-year-that-ai-tanked-the-corporate-bond-market-27a56491)和[打击芯片走私的备忘录](https://www.wsj.com/politics/national-security/rubios-national-security-council-wrote-memo-to-crack-down-on-chip-smuggling-19bdf668)。[美国多州失业保险系统遭疑似 AI 辅助攻击](https://www.wsj.com/tech/cybersecurity/cyberattacks-affect-nearly-40-state-unemployment-offices-6566163f)在七个栏目列表均未见，从 [12 月 17 日档案](https://www.wsj.com/news/archive/2026/12/17)补到。
- **没选的做法**　只看 AI 或只靠 Google News 都会漏稿。World 和 U.S. 在这次对照中没有另外补到优先候选，暂由全站档案覆盖，不单独逐栏翻页。
- **当时的数据**　纽约时间 12 月 17 日至 19 日上午，日档案剔除视频后共 278 条，七个栏目去重后共 159 条。当时优先挑出的 20 篇里，AI 主列表覆盖 9 篇，按顺序从 Tech、Business、Markets & Finance、Politics 和档案分别补到 1、4、3、2、1 篇。Google News 按标题匹配到其中 17 篇，程序试跑命中 8 篇。本机 Chrome 抽读 3 篇均能看到文末。20 篇仅用于比较入口，日常按扩大后的新闻范围收录，AI 相关行情等也收。

## 2026-12-20 FT 收五个栏目，用 News Feed 扫全站，最后用 Google News 查漏

- **定了什么**　在用户本机 Chrome 收全《金融时报》AI 和 Technology 的文章列表。Companies、Markets 和 US politics & policy 先收标题和导语，按[新闻收录范围](../sources/news/how-to-collect-news.md#新闻收录范围)筛选。然后用 News Feed 扫全站，最后用 Google News 查漏。各入口按伦敦时间对齐。程序照旧读 AI 订阅和 Techmeme 首页。见 [FT 采集流程](../sources/news/how-to-collect-news.md#ft-采集流程)。
- **为什么**　Technology 第二页补到[英国电网接入延误影响数据中心建设](https://www.ft.com/content/265a0e68-8330-4d88-839a-99dd73fff373)，Companies 补到 [Anthropic 估值分析](https://www.ft.com/content/238a4ffc-f479-4e30-ad72-9981c53b6369)，US politics & policy 补到[议员追问司法部如何处理黄仁勋相关案件](https://www.ft.com/content/b236bcdf-80b3-4f05-9e0c-9e54a0e0f125)。Markets 的[市场回调评论](https://www.ft.com/content/4ee03488-a81c-4dad-91e3-bf3e5d8b79a3)和[投资策略分析](https://www.ft.com/content/78e73d8c-1ef8-4301-9bc1-616503642dfa)标题与导语都没写 AI，正文分别讨论英伟达股价回调和数据中心融资方式的变化。
- **没选的做法**　只看 AI、只按标题和导语搜关键词都会漏稿。Technology sector、Lex、Semiconductors、Energy、Equities、Work & Careers、Driverless vehicles 和 Alphaville 本次在五个栏目之外没有新增主要候选，暂由 News Feed 覆盖，按需补看。
- **当时的数据**　按伦敦时间对照 12 月 17–19 日三个完整日期。AI 网页与程序读取的 AI 订阅均有 25 条，链接一致，含 1 个访谈合集，程序只拿到导语。按上述顺序去重，后四个栏目分别补到 6、3、2、1 条，主清单共 37 条。News Feed 翻了 12 页，同期去重后有 275 个链接，覆盖主清单，另留 2 封来信和 1 期同题播客。Google News 按标题匹配到主清单中的 32 条。本机 Chrome 抽读的 5 篇都能看到文末。以上按链接计数，同一事件可能有多篇报道。

## 2026-12-20 NYT 收五个栏目，用 Site Map 扫全站，最后用 Google News 查漏

- **定了什么**　在用户本机 Chrome 收全《纽约时报》AI 和 Technology 的文章列表。Business、Politics 和 New York 先收标题、导语和主题标签，再按[新闻收录范围](../sources/news/how-to-collect-news.md#新闻收录范围)筛选。列表缺少导语或标签时用官方订阅补充。然后用 Site Map 扫全站，最后用 Google News 查漏。各入口按纽约时间对齐，暂不开文章页。程序照旧读 Technology 订阅和 Techmeme 首页。见 [NYT 采集流程](../sources/news/how-to-collect-news.md#nyt-采集流程)。
- **为什么**　Technology 补到[参议员要求英伟达董事会作证](https://www.nytimes.com/2026/12/17/technology/nvidia-board-testify-senate.html)。Business 里，[Warby Parker 智能眼镜](https://www.nytimes.com/2026/12/18/business/dealbook/warby-parker-smart-glasses.html)的栏目标题只提科技，导语才点明产品。[卢特尼克听证会后的责任争议](https://www.nytimes.com/2026/12/18/business/dealbook/lutnick-senate-testimony-blame.html)要看订阅标签才能确认涉及英伟达和芯片。Politics 补到[英伟达风波引发国会加强监督](https://www.nytimes.com/2026/12/18/us/politics/nvidia-congress-power.html)，New York 补到 [Waymo 推动纽约州允许无人出租车运营](https://www.nytimes.com/2026/12/18/nyregion/waymo-robotaxis-new-york.html)。
- **没选的做法**　只看 AI 首页、只翻最新列表或只按关键词过滤都会漏稿。[美股反弹](https://www.nytimes.com/2026/12/17/business/stock-market-tech-ai.html)的标题和导语没写 AI，但有人工智能主题标签。DealBook 和 Economy 这次补到的三条在 Business 订阅中都有，不另设两轮固定采集。其他栏目先由 Site Map 覆盖，按需补看。
- **当时的数据**　按原文网址日期对照 12 月 17–19 日，Site Map 的 Articles 去掉西语路径后有 422 个主站链接。AI 首页对上 11 条，翻完三页累计 34 条，其中 2 条来自 ChatGPT 卡片。按上述顺序去重，Technology、Business、Politics 和 New York 分别补到 4、3、1、1 条。Google News 按标题或别名匹配到这 9 条，现有程序命中其中 4 条。另有 5 条待核实。Business 第 5 页遇到手动验证，按前 4 页和订阅核对。Politics 只测了订阅，New York 看了前 2 页和订阅。以上按链接计数，未逐篇核实正文。

## 2026-12-20 CNBC 收七个栏目，用 Site Map 扫全站，最后用 Google News 查漏

- **定了什么**　收全 CNBC 的 AI 和 Tech 文章列表。Investing、Stocks、Markets、Economy 和 Politics 每轮都先收标题、导语和主题标签，再按[新闻收录范围](../sources/news/how-to-collect-news.md#新闻收录范围)筛选。然后用 Site Map 扫全站，最后用 Google News 查漏。公开页面优先直接请求，动态列表和目录用独立的未登录浏览器补齐。见 [CNBC 采集流程](../sources/news/how-to-collect-news.md#cnbc-采集流程)。
- **为什么**　[摩根大通为财富顾问配备 AI 助手](https://www.cnbc.com/2026/12/17/jpmorgan-wealth-management-ai-agents.html)要展开 AI 列表才能看到。Tech 补到[美光财报对科技股反弹的影响](https://www.cnbc.com/2026/12/18/micron-earnings-tech-stock-market.html)，Investing 补到 [Anthropic 纳入纳斯达克 100 指数后的股票需求](https://www.cnbc.com/2026/12/18/anthropic-is-set-to-join-the-nasdaq-100-the-shares-should-be-in-demand-next-week.html)。Economy 的[新加坡出口报道](https://www.cnbc.com/2026/12/17/singapore-nodx-exports-trade.html)要读到正文才知道 AI 需求仍在支撑电子产品出口。Site Map 补到[数据中心用铜需求](https://www.cnbc.com/2026/12/18/copper-price-forecast.html)和[美股直播中的 Gemini 发布消息](https://www.cnbc.com/2026/12/17/stock-market-today-live-updates.html)。路透供稿的 [Claude 研究安全措施调整](https://www.cnbc.com/2026/12/19/anthropic-expands-claude-safeguards-on-ai-research.html)只从 Google News 找到。
- **没选的做法**　只看 AI、只按标题里的 AI 关键词筛选或只扫全站目录都会漏稿。Markets 和 Politics 这次的相关稿件与前面栏目重合，仍固定收这两个栏目，覆盖跨市场资金流向、出口管制和听证会。其他栏目先由 Site Map 覆盖。
- **当时的数据**　按原文网址日期对照 12 月 17–19 日。AI 主列表从首批 16 条展开到 28 条，Tech 从 33 条展开到 35 条，其他栏目取当时可见列表。按上述顺序去重，Tech、Investing、Stocks、Markets、Economy、Politics 分别补到 6、5、1、0、1、0 条，Site Map 再补 8 条，Google News 再补 1 条。合计 50 个候选链接，未按事件合并。AI 以外的 22 条中，13 条读到全文、5 条付费稿只见标题和导语、4 条直播核对了导语和公开分条标题。Google News 的 8 组检索有 1 组失败。

## 2026-12-20 Axios 收六个栏目，补 Pro Deals 和 Local，用 National 和 All 扫全站，最后用 Google News 查漏

- **定了什么**　收全 Axios 的 AI 和 Technology 文章列表。Business、Economy、Politics & Policy 和 Energy & Climate 结合标题、导语、Why it matters 和正文，按[新闻收录范围](../sources/news/how-to-collect-news.md#新闻收录范围)筛选。补收 Axios Pro Deals 和 Local，再用 National 和 All 官方订阅扫全站、补正文，最后用 Google News 查漏。见 [Axios 采集流程](../sources/news/how-to-collect-news.md#axios-采集流程)。
- **为什么**　Technology 的 [Dragos 访谈](https://www.axios.com/2026/12/17/dragos-canaan-partners-rob-lee-cybersecurity)在正文谈到用智能体做安全防御。Business 补到 [Suno 首次任命公共政策负责人](https://www.axios.com/2026/12/17/suno-suzana-carlos-public-policy-government-affairs)。[美债收益率曲线报道](https://www.axios.com/2026/12/17/treasury-yield-curve-recession)的标题、导语和 Why it matters 都没提 AI，正文才交代投资者因担忧 AI 交易降温而转向美债。Pro Deals 补到 [Ellipsis Health 融资](https://www.axios.com/pro/health-tech-deals/2026/12/17/ellipsis-70m-series-b)，Google News 找到[盐湖城拟限制大型数据中心](https://www.axios.com/local/salt-lake-city/2026/12/17/slc-proposed-ban-large-data-centers-new-regulations-rules)，城市订阅核实了正文。
- **没选的做法**　只看 AI、只用精选订阅或仅按标签和关键词筛选都会漏稿。National 同期 66 条里，32 条只有 `top` 标记，其余没有标签。现有关键词会漏掉[前沿模型投资热潮带动其他行业融资](https://www.axios.com/2026/12/17/ramp-coatue-venture-capital)的报道。Health、Science 和 World 这次没有额外补到候选，按议题补看。
- **当时的数据**　按原文网址日期对照 12 月 17–19 日。AI 首批 10 条，展开两次并逐屏滚动后，时段内共 18 条，含 4 条地方稿。Technology 的 28 条覆盖这 18 条。按上述顺序去重，Technology、Business、Economy、Politics & Policy、Energy & Climate 依次新增 3、3、3、2、1 条，Pro Deals 和 Local 分别补 5、3 条，Google News 再补 3 条地方稿。合计 41 个候选链接，含周报和年度回顾，未按事件合并。36 条有订阅正文，5 条 Pro 只核到公开开头。
- **订阅覆盖**　程序[现有入口](https://api.axios.com/feed/)与 [Top](https://api.axios.com/feed/top/) 返回的 100 个链接和顺序一致，时段内只有 32 条。程序粗筛后同期存下 13 条，命中上述候选中的 11 条。[National](https://api.axios.com/feed/audience/national) 覆盖全部 26 条全国版候选。[All](https://api.axios.com/feed/all/) 的 100 条中有 78 条地方稿，最早只到 18 日 11:15 UTC，17 日的地方稿需另查。这次没有逐城扫描。

## 2026-12-20 The Verge 收七个栏目，保留短讯和滚动专题，用 Archives 扫全站，最后用 Google News 查漏

- **定了什么**　收全 The Verge 的 AI 和 Tech 列表，包括短讯。Transportation 先收全，再按[新闻收录范围](../sources/news/how-to-collect-news.md#新闻收录范围)筛选。Policy 和 Gadgets 结合标题、导语、短讯和正文筛选。Business 和 Energy 补收相关新闻和持续更新的专题。然后用 Archives 扫全站，最后用 Google News 查漏。见 [The Verge 采集流程](../sources/news/how-to-collect-news.md#the-verge-采集流程)。
- **为什么**　[Google Finance 登陆 iOS](https://www.theverge.com/tech/1058055/google-finance-mobile-app-iphone-ios-now-available) 的短讯正文才提到 AI 金融问答，[Snap Specs 眼镜评测](https://www.theverge.com/tech/1058099/snap-specs-review-ar-smart-glasses)要读到正文才能看到 AI 助手的实测。Transportation 的 [Rivian 自动驾驶计划](https://www.theverge.com/transportation/1057518/rivian-tesla-autonomous-driving-lidar-uber-d2-robotaxi-ai-day)和[特斯拉在得州朗德罗克暂停 Cybercab 运营](https://www.theverge.com/transportation/1057968/tesla-cybercabs-suspended-in-round-rock-texas-following-highway-crash)在 AI 和 Tech 都没出现。Business 的[英伟达调查专题](https://www.theverge.com/ai-artificial-intelligence/1030422/nvidia-jensen-huang-ai-china-alice-huang)和 Energy 的[数据中心专题](https://www.theverge.com/ai-artificial-intelligence/902546/data-centers-ai-energy-power-grids-controversy)都在 12 月 18 日更新，同期 Archives 没列出这两个专题页。数据中心专题只核到开头。
- **没选的做法**　只读 AI 订阅会漏掉全部 17 条短讯和 2 篇较早的独立报道。只看 Tech 会漏掉 AI 栏目的 9 条，仅读 Tech 首页还会漏掉该栏目补到的 6 条中的 3 条。抽查 8 条短讯，程序都标为“只有开头”，但提取的段落与卡片公开正文相符，因此短讯单独核对，保留站内链接和引用出处。
- **当时的数据**　按网页列表时间对照 12 月 17–19 日三个 UTC 自然日。AI 有 29 条，含 12 篇独立文章或节目和 17 条短讯。Tech 的 86 条覆盖其中 20 条，另补 6 条。Transportation 的 5 条再补 2 条。主清单合计 37 个候选链接，尚未按事件合并。AI 已有[芯片出口听证会报道](https://www.theverge.com/policy/1058656/commerce-secretary-howard-lutnick-senate-hearing)，Tech 和 Policy 还收录了同一批 26 条现场短讯，单独保留出处，按同一事件整理。两个滚动专题也单列。
- **全站和程序覆盖**　Archives 扫到第 9 页，时段内共 118 个不同链接，含 43 篇独立文章或节目和 75 条短讯，覆盖主清单全部 37 条。Google News 查了 7 组，未核实到独立新增。现有 `news-text` 从 AI 订阅读到 10 条，默认存下 5 篇全文。`gather` 从首页收下 38 条标题。两条命令的结果合并去重后命中主清单 16 条。

## 2026-12-20 Wired 收全 AI 标签页和 Business，补采其他栏目与访谈，用 Most Recent 和 Site Map 扫全站，最后用 Google News 查漏并补视频文字稿

- **定了什么**　收全 Wired 的 AI 标签页和 Business。Gear News and Trends 先收全再筛选。Politics、Security、Science、Culture 和 Reviews 结合标题、导语、主题标签和正文，按[新闻收录范围](../sources/news/how-to-collect-news.md#新闻收录范围)筛选。补收 The Big Story 和 The Big Interview，然后用 Most Recent 和 Site Map 扫全站，最后用 Google News 查漏，补收有公开文字稿的视频。见 [Wired 采集流程](../sources/news/how-to-collect-news.md#wired-采集流程)。
- **为什么**　Politics 补到[英伟达芯片出口听证会专稿](https://www.wired.com/story/howard-lutnick-tells-senators-the-nvidia-scandal-is-everyones-fault-but-his-own/)，Security 的[美国情报法报道](https://www.wired.com/story/kash-patel-can-thank-democrats-if-congress-renews-the-fbis-warrantless-spying-powers/)在正文补充了黄仁勋复职前的沟通细节。[Ro CEO 访谈](https://www.wired.com/story/the-big-interview-podcast-zach-reitano-ro-ceo/)标题和导语都在谈减重药广告，文字稿才详谈医疗智能体。[视频版](https://www.wired.com/video/watch/big-interview-zach-reitano)与文章合并。Business 和 Culture 这次没有独立新增，仍保留前者跟踪公司资本和人事变化、后者核对内容产业和用户反应。
- **没选的做法**　只看 Business 下的 [Artificial Intelligence 栏目](https://www.wired.com/category/artificial-intelligence/)会漏掉跨栏目报道。本周该页的 7 篇都在 [AI 标签页](https://www.wired.com/tag/artificial-intelligence/)里。Transportation 和 Energy 首页这次都没命中候选，[特斯拉辅助驾驶在欧洲获批](https://www.wired.com/story/tesla-driver-assistance-gets-the-green-light-in-europe-with-a-more-honest-name/)出现在 Gear，[太空数据中心能耗分析](https://www.wired.com/story/elon-musk-space-data-center-energy-math/)出现在 Science，因此这两个行业栏目按需补看。
- **当时的数据**　对照 12 月 13–19 日七个完整 UTC 日。AI 标签页同期 21 个链接，含 20 篇新稿和 1 篇书单更新。按流程去重，Politics、Security、Gear News and Trends、Science 分别补 2、3、1、2 篇，The Big Story 和 The Big Interview 共同补到 1 篇访谈。合计 29 个当周首发的候选链接，尚未按事件合并。另列 2 条智能硬件线索和 3 篇旧文更新，含上述书单。
- **全站和程序覆盖**　Site Map 七张日表共 113 个不同链接。Most Recent 翻到第 5 页覆盖其中 79 个，余下 34 个是优惠码和折扣页。两个入口都覆盖了主清单的 29 篇。现有程序从 AI 订阅读到 10 条，命中主清单 8 篇，默认保存的 5 篇中有 4 篇在主清单。另用项目提取规则核对全部 79 个链接，4 个图集页虽标为“全文”却只提取到 70–138 个英文词，其中[电子笔记本评测](https://www.wired.com/gallery/best-smart-notebooks-and-smart-pens/)的摘要和转写功能在后续卡片中。
- **查漏结果**　Google News 返回 14 组结果，29 篇候选都能按标题和时间匹配到分钟。另核到[数学教授核查 AI 生成内容的视频文字稿](https://www.wired.com/video/watch/fact-check-math)，未出现在同期文章档案。追加查询时收到 HTTP 429，已停止请求，未核实到其他独立文字新稿。

## 2026-12-20 新闻 T2 从 16 家精简到 8 家

- **定了什么**　[T2 清单](../sources/news/news.md#t2常报道-ai或有别家替代不了的角度)按以下顺序保留 Business Insider、Fortune、MIT Technology Review、Nikkei Asia、South China Morning Post、Politico、Tom's Hardware 和 The Washington Post。T1 的 9 家媒体和聚合站 Techmeme 不变。同步更新[采集配置](../../config/news-sites.toml)和[各站采集方法](../sources/news/how-to-collect-news.md#每家的收集方法)，保留历史采集记录。
- **为什么**　把日常跟踪集中在公司内部消息和人事、融资和经营、技术研究、亚洲芯片供应链、中国 AI 产业、美国政策、算力硬件和调查报道。各家侧重点用于选择信源，单篇报道仍按统一的[新闻收录范围](../sources/news/how-to-collect-news.md#新闻收录范围)判断。
- **没选的做法**　移出 The Guardian（卫报）、Forbes、The Atlantic、Scientific American、Fast Company、BBC、CNN 和 NBC News。讨论过单独保留卫报补充英国和欧洲的政策、版权和行业影响，用户明确不保留。
- **当时的数据**　新闻信源合计从 26 个减到 18 个，日常需要用户 Chrome 补采的从 10 家减到 7 家。原名单中的 Fast Company、Forbes 和 NBC News 不再安排 Chrome 补采。

## 2026-12-20 Business Insider 分开收 AI 栏目和两个同名标签，用最新站点地图找跨行业稿

- **定了什么**　全收 AI 栏目、两个 AI 标签、Tech 及 Tech 标签。筛投资、创投、就业、交通和行业栏目，再核首页、最新站点地图和 Google News。见[采集流程](../sources/news/how-to-collect-news.md#business-insider-采集流程)。
- **为什么**　[毕业生求职跟踪](https://www.businessinsider.com/computer-science-graduates-job-market-ai-era-2026-12)的 Careers 卡片只写 Too junior for the future。正文才交代 AI 如何改变入行路径。[OpenAI 二级市场交易](https://www.businessinsider.com/vc-insider-openai-secondary-shares-skydive-anthropic-ipo)的原址没有年月后缀。[美银的市场分析](https://www.businessinsider.com/bank-of-america-stock-market-technical-signals-2027-outlook-2026-12)要看正文才知道涉及 AI 相关债券利差。
- **没选的做法**　不以域名首页或月度档案代替全站核对。12 月网页档案的 637 个链接最晚到 13 日，全站订阅仅保留 20 条。Enterprise、Strategy、Education、Data Centers 和 Self-Driving Cars 的本轮首屏没有新增主候选，按需补查。节目介绍不当成文字稿。
- **当时的数据**　12 月 20 日取栏目首批列表，用 12 月 17–19 日 UTC 首发时间对照。按上文顺序，AI 栏目有 15 个主候选，两个 AI 标签再补 8、1 个，Tech 及其标签补 4、2 个，Investing 和 Tech Stocks 补 3、1 个，Careers、Transportation、Politics 补 2、1、1 个，首页补 1 个，最新站点地图再补 5 个。共 44 个不同链接，含观点和周报，另有 3 条待核实。
- **交叉核对**　最新站点地图 346 个链接中 135 个在窗口内修改，覆盖 44 个候选中的 42 个。另两篇是[议员与硅谷](https://www.businessinsider.com/sam-liccardo-wants-to-be-silicon-valley-whisperer-democrats-2026-12)和 [Fitbit 的 Gemini 健康助手评测](https://www.businessinsider.com/guides/tech/google-fitbit-edge-review)。原站试读 67 页，44 个主候选均由提取器标为全文。默认试跑列出 45 条，存 5 篇，4 篇在主清单。Google News 四组检索按栏目或原页标题规范化匹配 29 篇，改题可能少计。

## 2026-12-20 Fortune 逐条检查商业简报和评论，用每日档案补齐无日期链接

- **定了什么**　全收 AI 和 Tech，按导语和正文筛公司、市场、行业与政策，单看 Commentary 和 Newsletters，按日核对档案后查 Google News。见[采集流程](../sources/news/how-to-collect-news.md#fortune-采集流程)。
- **为什么**　[eBay 转型](https://fortune.com/2026/12/18/jamie-iannone-worked-out-how-to-save-ebay-stop-trying-to-fight-amazon)要读到卖家工具才见 AI。[中国汽车禁令报道](https://fortune.com/2026/12/17/congress-ban-chinese-cars-us-automakers-detroit)涉及 Waymo 和特斯拉的无人车业务。[Target 高管访谈](https://fortune.com/2026/12/18/target-coo-lisa-roath-interview-frontline-workers-operations)的简报还写了 Thinking Machines Lab 的模型预览。[英伟达股权授予](https://fortune.com/2026/12/17/nvidia-one-time-equity-grants-rsu-executives-stock-decline)和[儿童账户里的赠股承诺](https://fortune.com/2026/12/17/trump-accounts-10-billion-kids-unclaimed-full-benefit)来自评论，核对事件时间和进度后再用。
- **没选的做法**　不重复轮询同名 AI 标签，样本与 AI 栏目相同。Auto 和 AIQ 在窗口内没有新链接，按需查。Latest 前三页只找到 77 个不同链接，没找到当期 24 篇 Commentary 中的任何一篇。全站订阅的 10 条已换到 20 日。[新闻站点地图](https://fortune.com/feed/googlenews/articles.xml)有 88 条，只覆盖对照期内 74 个链接。
- **当时的数据**　12 月 20 日按网站 12 月 17–19 日的每日档案核对，共 56、52、24 个链接，合计 132 个，[月度文章表](https://fortune.com/articles-2026-12.xml)的 956 条覆盖这 132 个。AI 和 Tech 各看两页，其余分栏看首批列表。AI 23 条，Tech 共 39 条，新增 9 个主候选。Finance 再补 9 个、Leadership 4 个、Asia 和 Environment 各 1 个。Commentary 的 24 篇补 16 个，Newsletters 的 10 篇补 4 个。共 67 个主候选，另有 4 条待核实。
- **程序和查漏**　档案中有 30 个 `/article/` 链接，日期路径规则会漏掉其中的 [Instinct 融资](https://fortune.com/article/meet-noah-shinn-the-24-year-old-college-dropout-whose-viral-ai-assistant-is-emerging-as-a-new-challenger-to-mark-zuckerberg-meta)和[薪酬透明度报道](https://fortune.com/article/pay-transparency-exposing-a-bigger-problem-most-companies-cant-explain-why-they-pay-what-they-pay)。默认试跑列出 38 个链接，存 5 篇，前 3 条来自热榜，另 2 条首发在 20 日，仅 1 篇命中主清单。共核对 100 个文章页，其中 98 个在档案内，67 个主候选均由提取器标为全文。Google News 四组检索按栏目或原文标题规范化匹配 33 个主候选。

## 2026-12-20 MIT Technology Review 以 AI 栏目为主，核对跨行业主题和每日简报，用全站订阅翻页

- **定了什么**　收 AI 编辑稿，筛气候能源、医疗、企业和社会影响。全站逐页检查 The Download 和没有出现在主题页的稿件，分开记赞助与编辑内容。见[采集流程](../sources/news/how-to-collect-news.md#mit-technology-review-采集流程)。
- **为什么**　[数据中心发电排放](https://www.technologyreview.com/2026/12/18/1154010/the-shocking-methane-math-of-the-data-center-development-boom/)与[芯片所需的关键材料](https://www.technologyreview.com/2026/12/17/1153529/rare-earth-metals-china/)在气候能源栏。[医疗 AI 工具评估](https://www.technologyreview.com/2026/12/11/1152260/ai-is-infiltrating-ivf-we-dont-know-if-its-actually-helping/)出自健康栏，[复古设备消费变化](https://www.technologyreview.com/2026/12/08/1150606/nostalgia-retro-tech-mainstream/)出自 Humans and technology。标题只写[好莱坞与长寿](https://www.technologyreview.com/2026/12/18/1154095/the-download-longevity-image-anthropic-claude-biology/)的简报还链接了 Fortune 的 AI 科研资助报道。
- **没选的做法**　不把 Computing、Policy、Space 当固定的第二个主入口。三页首批列表均早于本轮起点，随全站核对。The Download 的[同名标签订阅](https://www.technologyreview.com/tag/the-download/feed)只到 2024 年 12 月。最新的[文章分表](https://www.technologyreview.com/sitemap-36.xml)止于 12 月 15 日，覆盖对照期的 22 条，新闻地图只有 1 条，不能独自用来追新。
- **当时的数据**　12 月 20 日取 12 月 7–19 日 UTC 的样本。直接读 AI 网页只有栏目框架。独立未登录浏览器实测 9 个主题，AI 页追加一次后有 11 个窗口内链接，9 篇编辑稿。AI 订阅两页在窗口内有 13 个链接，新增的两条均为赞助。Climate & energy 3 条补 2 篇，Biotech & health 3 条补 1 篇，Humans and technology 补 1 篇。Business 本期是[新栏目介绍](https://www.technologyreview.com/2026/12/16/1153290/introducing-ai-work/)，Culture 的自主飞行另待核实。
- **全站和程序**　全站订阅读 5 页，前 4 页覆盖窗口的 34 条。主候选 23 个链接，含上面的 13 篇和 10 期简报，另列 4 条赞助、3 条排除对照、1 条栏目动态、1 条节目说明和 2 条待核实。默认试跑保存 10 条，含 6 篇编辑稿和 4 条赞助。另核 8 个文章页，7 个提取到正文，1 个只有导语。Google News 四组检索按规范化标题匹配 20 个主候选。

## 2026-12-20 Nikkei Asia 收 AI 和 Tech，以日本时间的每日头条核对产业和政策

- **定了什么**　收全 AI、Tech。芯片和区域栏目核对缺口，筛汽车、交易、市场、能源、贸易和政策。用 Latest Headlines 按日检查，再查 Google News。见[采集流程](../sources/news/how-to-collect-news.md#nikkei-asia-采集流程)。
- **为什么**　[韩国投资得州电厂](https://asia.nikkei.com/politics/international-relations/south-korea-approves-7.6bn-for-texas-power-plant-ahead-of-lee-trump-talks)到第一段才说要为 AI 数据中心供电。[亚洲周前瞻](https://asia.nikkei.com/spotlight/your-week-in-asia/asia-s-policy-rate-decisions-g20-in-miami-sara-duterte-s-verdict)的利率与峰会标题下还有韩国智能体服务。[JX 金属的投资](https://asia.nikkei.com/business/companies/japan-s-jx-advanced-metals-wants-to-escape-copper-price-trap-with-chip-investment)到副题才明确 AI 估值。
- **交叉核对**　[马来西亚出口](https://asia.nikkei.com/economy/trade/malaysia-s-november-exports-rise-75.4-largest-gain-in-decades)用[官方统计解读](https://www.matrade.gov.my/en/about-matrade/press-release/november-2026-trade-performance)核对电子产品的需求来源。[瑞萨收购 Aras](https://asia.nikkei.com/business/business-deals/japan-s-renesas-to-buy-us-chip-software-developer-aras-in-2.25bn-deal)由[公司公告](https://www.renesas.com/en/about/newsroom/regarding-acquisition-aras-corporation)补到智能体用途。[SK 海力士日本设厂](https://asia.nikkei.com/business/tech/semiconductors/south-korea-s-sk-hynix-to-build-first-ever-japan-chip-fab)在 [12 月 17 日公司披露](https://www.sec.gov/Archives/edgar/data/2120882/000119312526500255/d376945d6k.htm)时仍未敲定。汽车禁令的三篇按[提案文本](https://www.govinfo.gov/content/pkg/BILLS-119hr8730pcs/xhtml/BILLS-119hr8730pcs.html)关联自动驾驶，后续核最终版本。
- **没选的做法**　不以同站的 [Technology](https://asia.nikkei.com/business/technology) 替代 Tech。前者首批在窗口内有 28 条，Tech 两页覆盖 52 条。芯片 17 条、China tech 7 条、Electronics 8 条均在 Tech 内。新闻地图索引只有两个日期。[RSS 说明页](https://info.asia.nikkei.com/rss)限定个人阅读，试读的 50 条也不足以覆盖一周，不作为全站入口。
- **当时的数据**　12 月 20 日核对 12 月 13–19 日 JST，日表依次 13、24、29、35、37、34、23 个链接，共 195 个，193 个能配到栏目副题。AI 列表 26 条，含 25 个主候选和 1 个节目说明。Tech 补 14 个，Automobiles 补 3 个，Equities 补 2 个，Energy 补 1 个，Trade war、Economy、Politics 分别补 2、4、2 个。共 53 个主候选，另有 18 条待核实。
- **可读范围**　程序列出 29 条，存 5 篇，主清单命中 2 篇，另有 2 篇关联旧稿和 1 篇次日稿。含补采共试读 86 页，Tech 的 52 条都核过。53 个主候选中 11 个标为全文，40 个只有开头，2 个的开头仅含作者介绍。[台积电播客](https://asia.nikkei.com/spotlight/podcasts/podcast-tech-latest/tsmc-s-265bn-bet-on-america)虽标为全文，实际是节目说明。Google News 四组检索按日本日期和规范化标题匹配 50 个主候选。

## 2026-12-20 从 T2 移除南华早报

- **定了什么**　从 [T2 清单](../sources/news/news.md#t2常报道-ai或有别家替代不了的角度)、[采集配置](../../config/news-sites.toml)和[日常采集方法](../sources/news/how-to-collect-news.md#每家的收集方法)中移除 South China Morning Post（南华早报），结束该站试采，保留历史记录。
- **为什么**　用户确认将南华早报从跟踪名单中移除。其他媒体的新闻收录范围不变。
- **没选的做法**　不再将该站列为等待验证或恢复后补采的信源。
- **当时的数据**　T2 从 8 家减至 7 家，连同 T1 的 9 家和 Techmeme 共 17 个信源。需要用户 Chrome 补采的仍为 7 家。

## 2026-12-20 从 T2 移除 Politico 和 Tom's Hardware

- **定了什么**　[T2 清单](../sources/news/news.md#t2常报道-ai或有别家替代不了的角度)保留 Business Insider、Fortune、MIT Technology Review、Nikkei Asia 和 The Washington Post。同步从[采集配置](../../config/news-sites.toml)和日常流程中移除 Politico 和 Tom's Hardware。
- **为什么**　用户决定沿用前四家的试采成果，剩余媒体只完成 The Washington Post。美国政策、芯片和算力硬件仍按[新闻收录范围](../sources/news/how-to-collect-news.md#新闻收录范围)筛选。
- **没选的做法**　不再单独试采这两家，也不保留它们的订阅或 Chrome 补采任务。历史试读记录保留。
- **当时的数据**　T2 从 7 家减至 5 家，连同 T1 的 9 家和 Techmeme 共 15 个信源。需要用户 Chrome 补采的媒体从 7 家减至 6 家。

## 2026-12-20 The Washington Post 收全 AI 和 Technology，按日核对全站，再补通讯社稿件

- **定了什么**　在用户 Chrome 中收全 AI、Technology 两个栏目列表。重点筛 Business、Politics、National Security、World、U.S. News 和 Opinions。按日扫 Site Map，最后用 Google News 找漏掉的原站链接。正文只抽读少量有必要核实的文章。见[采集流程](../sources/news/how-to-collect-news.md#the-washington-post-采集流程)。
- **为什么**　只看 AI 会漏掉[英伟达出口许可审批](https://www.washingtonpost.com/business/2026/12/16/inside-commerce-dept-it-fast-tracked-nvidia-while-delaying-others/)、[纽约州的调查](https://www.washingtonpost.com/business/2026/12/16/new-yorks-attorney-general-opens-investigation-into-nvidia/)和[特斯拉欧洲辅助驾驶许可](https://www.washingtonpost.com/business/2026/12/15/tesla-autonomous-full-self-driving-regulators-europe-musk/4cbd5eaa-f8bf-11f1-bec4-04625276562d_story.html)。[休假报道](https://www.washingtonpost.com/business/2026/12/16/americans-are-already-bad-taking-time-off-will-this-holiday-season-be-worse/)的标题和导语没有写 AI，第 4、5 段才谈 AI 和岗位焦虑。[国会假期议程](https://www.washingtonpost.com/politics/2026/12/18/congress-planned-be-holiday-break-its-to-do-list-isnt-done/)里有 AI 立法和数据中心用电，[中美元首会晤回顾](https://www.washingtonpost.com/world/2026/12/15/trump-xi-have-spent-year-meetings-settled-little/)里有 AI 事故热线提议。
- **当时的数据**　12 月 20 日按美东 12 月 14–20 日取样，20 日只到上午。按原址去重后有 63 个主候选，含分析、评论和同一事件的不同报道，另留 6 条待核实。AI 两页的 33 个时段内链接均列为主候选。Technology 首页 15 个链接中命中 11 个，与 AI 重合 8 个，新增 3 个。按流程顺序，Business 新增 4 个、Politics 6 个、National Security、World 和 U.S. News 各 1 个、Opinions 2 个、Site Map 2 个、Google News 10 个。只取 AI 会漏掉样本中的 30 个。
- **取样和取舍**　Politics 取 6 页，World、Opinions 各 2 页，其余补充栏目各取首页。下列数字只反映取样页。Business、Politics、National Security、World、U.S. News、Opinions 分别比对 26、119、12、40、20、54 个链接。Tech Policy、Economy、Future of Work、Media、Science 命中的主候选均已出现。地方、Climate、Education 分别比对 35、10、7 个，未单独补到主候选，保留按线索回查。[教育与就业访谈](https://www.washingtonpost.com/washington-post-live/2026/12/17/ai-education-future-work/)只核实到节目介绍。
- **全站核对**　[七天日期页](https://www.washingtonpost.com/sitemap/2026/12/)依次取到 83、89、102、97、97、57、32 个带日期的内容链接，共 557 个，命中 53 个主候选。新增的是[犹他州数据中心用水](https://www.washingtonpost.com/opinions/2026/12/14/utah-data-center-debate-misses-point/)和[AI 辅助诈骗](https://www.washingtonpost.com/opinions/2026/12/14/fighting-fraud-scams-means-adopting-national-strategy/)两篇评论。前者用[同站早前报道](https://www.washingtonpost.com/technology/2026/05/29/shark-tank-kevin-oleary-claims-china-stirred-data-center-protests/)核对投资人、选址和 AI 建设背景。Latest 首页样本的 34 个链接均已在日期页出现。另查了 13 日的日期页，没补到窗口内的新链接。
- **没选的做法**　不把日期页或搜索结果当作完整清单。Google News 四组返回 400 条，按美东日期筛后有 382 条，去掉媒体名并统一标点和大小写后有 257 个不同标题。计入栏目字样和同址改题后，匹配 59 个主候选。回到原站补到 10 个日期页未见的链接，均以 `_story.html` 结尾，含[海上风电供应算力](https://www.washingtonpost.com/business/2026/12/18/climate-floating-offshore-wind-data-center-aikido/b5197956-faeb-11f1-bec4-04625276562d_story.html)和[AI 芯片股带动指数反弹](https://www.washingtonpost.com/business/2026/12/15/stock-markets-ai-earnings-oil/2ccbcde4-f909-11f1-bec4-04625276562d_story.html)。[WP Intelligence 的美光访谈](https://wpintelligence.washingtonpost.com/topics/2026/12/15/wpi-conversation-how-memory-chips-stay-front-center-ai/)另列。[标普下跌稿](https://www.washingtonpost.com/business/2026/12/13/stocks-markets-rates-ai-oil/943e3ca4-f775-11f1-bec4-04625276562d_story.html)原址写 13 日，页面显示 14 日，Google News 是美东 15 日，不能只用网址日期截断。
- **可读范围**　程序试跑拿到 4 条科技订阅，粗筛后保存 2 条导语。63 个主候选中，Chrome 抽读休假、特斯拉和标普 3 篇均到文末，后两篇署名为美联社。其余 34 条有标题和导语，17 条核过原站公开片段，8 条只有原站检索摘要，1 条凭标题、栏目和链接保留。试采未写入正式库。

## 2026-12-23 六家媒体共用 Chrome 补采和入库命令

- **定了什么**　Bloomberg、Reuters、WSJ、FT、纽约时报、华盛顿邮报按[共享流程](../sources/news/chrome.md)执行。Codex 和 Claude Code 都从 `./news news-chrome plan` 开始，使用同一套栏目、日期、只读脚本和断点。采集、初筛、复核可以分别执行。核对入库后才更新相应栏目的进度。遇到手动验证只暂停该站。
- **为什么**　同一报道可能来自多个列表、日期页、订阅或 Techmeme。按现有 `article_key` 规范化原文地址，在 `news_articles` 中只留一篇，另记可追溯的发现入口。保留更完整的材料、首次发现和人工判断。不同报道留到事件处理阶段。日期没有依据就保留待核文件，不用网址或发现日代替。
- **正文怎么读**　先看标题和可见导语。重点和待核对项才进一步核实，普通收录可直接跳转原文。六家都按实际访问结果记录范围，不预设哪家一定可读。Chrome 正文只供当场理解，保存文末依据、限制原因和自己写的概括或解读。未读全不作深度解读。初筛只用选定的一个客户端。
- **没选的做法**　不让两个客户端分别维护名单和数据库，不将所有文章逐篇打开，不让常规 HTTP 采集器自动请求这六家的正文。保留 `news-text` 的订阅和聚合入口。浏览器权限、网站验证和订阅限制可能变化，不能承诺无人值守。
- **当时的数据**　12 月 20 日至 23 日的 301 个候选链接中，25 个日期待核、4 个旧链接排除。726 条发现记录对应 272 篇新报道，正式库六家从 136 篇增至 408 篇。187 篇有导语，85 篇只有标题。重放同一批新增 0 篇。15 篇抽读中，12 篇可见文末，2 篇仅开头，1 篇正文未核实。路透与纽约时报[各抽 3 篇读到文末](../research/browser-collection.md#2026-12-23-reuters-与纽约时报正文复测)。栏目试读和正文抽查都不代表全站覆盖。

## 2026-12-23 新闻初筛调整资本、人事、自动驾驶和补读规则

- **范围**　这次讨论的是新闻初筛的取舍。原始采集和已有记录保留。以下是下一版规则的依据，尚未改动运行中的通用筛选。
- **社会影响列为重点关注**　优先读清 AI 怎样改变教育、医疗、就业、文化、娱乐等领域中人们的实际处境。判断时看报道给出的数据、调查或具体案例。只提到某个行业开始使用 AI，仍按普通应用案例处理。
- **政策监管和商业竞争列为普通收录**　包括重要法律、监管措施、反垄断调查、版权诉讼，以及商业模式变化、重要合作和竞争格局变化。
- **这三项调整的理由**　按读者偏好，把原方案中社会影响和另外两类的优先级对调。报道同时涉及多类时，看它具体揭示了什么。例如平台调整授权条款归普通收录，调查揭示新条款如何实际改变创作者收入归重点关注。
- **普通收录**　重要融资、并购、IPO 和重大股权变化归普通收录。AI 相关个股、板块、指数、市场分析和资金流向也归普通收录。单靠金额、涨跌、媒体名气或“独家”字样都不升为重点。
- **略过**　一般创业公司融资、小额收购、常规估值变化，以及日常任命、人员流动、招聘和团队调整不单独收录。自动驾驶从重点和普通两档移除，单纯的技术、运营、监管和事故消息都略过。复合报道按其中独立成立的其他 AI 事实判断。
- **重点的依据**　来源可信、内容具体、影响重要的独家或爆料可以入选，保留消息归属和进展阶段。对其他行业的影响适当提高优先级，考察数据、调查方法、影响范围和实际后果。普通采用案例不自动升级。对原方案中重大人事的理解是仅在有具体证据表明公司战略或产品路线发生重要变化时，按该变化判断。
- **收录后补读**　有具体线索或明确阅读价值的调查、公司内幕、重大调整、综合市场分析和标题含蓄的深度报道，先收录再看内容。建议将“需要补读”与重要程度分开。读到关键发现可升为重点，确认无关或没有实质信息再略过。读不到时保留原文链接并标明可读范围。
- **为什么及没选的做法**　让读者了解重要的行业变化，减少例行融资、人事和行情反复占据重点。标题没交代结论的报道中可能有值得展开的调查，不能全放在收录列表之外。也不把所有新闻都列为重点去读全文。
- **当时的数据**　这批 272 篇中有 85 篇只有标题。[《华尔街日报》的 CEO 调查](https://www.wsj.com/cio-journal/ai-m-a-the-economy-what-more-than-400-ceos-expect-in-2027-511a0230)入库时只有标题。补读至文末后看到，Teneo 调查的 400 多位 CEO 中，95% 认为 AI 会改变自己的企业，7% 认为已经发生这种变化。这是受访者的判断，不能推算实际盈利比例。

## 2026-12-23 新闻专用初筛提示词 V1 定稿并单独试跑

- **定了什么**　采用[新闻初筛 V1](../sources/news/screening-v1.txt)。每篇分为重点关注、普通收录或略过，用 `need_more` 单独标出是否需要进一步阅读，并在 `check_points` 列出问题。标题、介绍、理由、原文依据和分档一次生成。
- **为什么**　希望保留有阅读价值但标题没有交代结论的报道，同时让材料已充分的普通消息直接展示。新闻的分档和补读逻辑与官网、论文不同，限新闻渠道使用。
- **没选的做法**　不单列待核对档，不用旧的通用 `label` 代替新闻分档。这次先单独检验提示词，不修改正式筛选结果、不在正式库上调用 `judge run`。正式接入时还需适配 `decision`、补读问题、入库和展示。
- **试跑范围**　取 12 月 13 日至 23 日库内 14 家媒体的 30 篇，避开提示词中的示例，按题材和材料完整度选样，打乱顺序。8 篇只有标题，12 篇有导语，1 篇有开头，7 篇取正文前 2,000 字，2 篇提供完整正文。这是边界样本，不能推算日常入选率。
- **调用方式**　这次按用户指定用仓库外配置的私人 API 调用 `gpt-6-luna`，推理强度 `high`。不把密钥、原始批次或模型逐条结果写入仓库。提示词可供不同客户端使用，现有 `news-chrome screen` 仍走通用筛选。
- **试跑结果**　API 返回的模型和推理强度与请求一致，一批耗时约 125 秒。30 篇全部返回，7 篇重点关注，20 篇普通收录（13 篇需补读，7 篇可直接展示），3 篇略过。共 20 篇标记后续阅读，本次未执行补读或正式入库。
- **校验和复核**　编号、顺序、字段和补读标记符合约定。30 条判断引文均能逐字匹配，46 条事实引文中 44 条匹配，另有一次改写和一次改动标点。引文匹配不能保证覆盖整条事实。试跑中一条普通融资和一条单家公司招聘被普通收录，27 篇入选介绍中有 12 篇含“现有材料”。保留模型原判和 V1 原文供对照。

## 2026-12-23 新闻初筛 V2 对照试跑

- **定了什么**　另存[新闻初筛 V2](../sources/news/screening-v2.txt)，保留 [V1](../sources/news/screening-v1.txt) 作为基准。三档、补读标记和输出字段不变。一般融资和招聘缺少其他独立信息时略过，重大资本动态及股市行情仍普通收录，能体现 AI 对就业等实际影响的调查或案例仍可重点关注。
- **为什么**　首批出现普通融资、扩招被收录的情况。V2 加了区分这两类消息和行业变化的例子。读者看到的介绍只讲能确认的新闻和报道本身的限定，重要的材料缺口留给补读问题。事实先取连续原文再概括，避免改写引文或让一条引文承担多项没有依据的结论。
- **没选的做法**　不按融资额或招聘人数划线，不按关键词一刀切，不为了减少补读而砍掉标题含蓄的报道。先做独立对比，不改通用筛选命令和正式库。
- **怎么比**　私人 API 调用 `gpt-6-luna`，推理强度 `high`。原 30 篇复用 V1 的输入和完整回包，只重跑 V2。另取 12 月 9 日至 23 日 14 家媒体的 30 篇，两版分别调用一次。每组两版使用相同的条目、顺序和输出结构，避开提示词中的示例。新增样本包括 5 篇仅标题、16 篇有导语、1 篇有开头、5 篇正文节选和 3 篇完整正文。两组分别看，前一组用于检查已知问题，后一组用于检验新例子。每组每版只跑一次，样本按题材选取，不能据此估算日常入选率或模型波动。

- **实跑结果**　原 30 篇的重点、普通、略过从 7 / 20 / 3 变为 7 / 19 / 4，需补读均为 20 篇。新 30 篇从 9 / 16 / 5 变为 7 / 17 / 6，需补读从 21 变为 19 篇。合计 13 篇变档，另有 1 篇只变更补读标记。V2 略过了 Pickle 融资和 Black Box 扩招，仍重点保留有招聘数据支持的软件开发者薪酬报道。
- **介绍与校验**　两版共同入选的 48 篇中，写出“材料没有说明”“标题没有说明”等资料缺口的介绍从 23 篇降到 0 篇，其中直接含“现有材料”的从 15 篇降到 0 篇。分档及事实引文逐字匹配从 142 / 145 到 144 / 144，逐字匹配不保证引文能证明整条事实。标为一手却没在 `points_to` 中列入当前报道网址的条数从 1 增至 12，V2 全在新样本（11 条为空，1 条只给了外链）。采集记录的 60 条原文链接均保留。

## 2026-12-23 新闻 V2 接入正式流程，程序关联一手出处

- **定了什么**　采用[新闻 V2](../sources/news/screening-v2.txt) 的分档和写作规则。新增 [news-review](../sources/news/review.md)，通用运行入口、采集后可选的初筛和六家 Chrome 补采共用这套逻辑。采集本身不调用模型。仅把重点和明确需要补读的普通收录送入后续阅读，其他普通收录直接展示。入库保留三档、原文引文、理由、事实和问题，人工判断优先。
- **为什么**　60 条对照中 V2 改善了介绍和引文，但 27 条标为一手的报道中有 12 条未返回自身链接。原文由采集记录按编号关联。一手报道自动指向原文，转述和讨论仅允许选择本条已有的外链编号。程序排除自引、无效地址和重复编号，空角色不挂出处。该校验不能替代对“是否真为一手”的判断。
- **没有采用**　没有继续让模型复制网址，没有把所有外链自动列为出处，也没有把需补读单列为第四档。通用旧结果保留用于回查，不覆盖新闻 V2。按现有需要开放一个本机 API 入口，显式选客户端，不同时运行两种订阅或把凭证放入项目。
- **回放**　在独立副本上将上次 60 条 V2 回包的链接转换成新编号后回放，保留 14 条重点、36 条普通、10 条略过和 39 条需补读。27 条一手均关联原文，3 条转述保留已有外链，一条讨论中的自引被排除。重复执行未再次请求模型。
- **实测**　在副本上用私人 API 的 Luna high 筛最新 5 条，再从原样本挑 5 条带外链的新闻重测。共 1 条重点、7 条普通、2 条略过。带外链的一组有 1 条一手关联自身原文，4 条转述或讨论关联已有外链。1 条事实引文首次校验失败，已记原因，只补跑该条后通过。上述验证均未写入正式库。
- **后续观察**　继续看缺少 AI 关联的就业消息、拟议估值等边界是否容易被高估。

## 2026-12-23 分别安排新闻列表、正文复核和浏览器补采

按[统一日常运行流程](general.md#2026-12-23-统一日常运行流程)，Techmeme 首页每 30 分钟查一次，常规媒体每 2 小时查一次，重点和需补读的正文每 12 小时复核一次，六家 Chrome 补采每天一次。Techmeme 首页一次只有十几组，等到每天补采时再看容易漏。常规入口先保存候选，原来每站默认只新读 5 篇文章页的限制只用于分批取正文。六家仍按可见范围操作，浏览器未完成的栏目单独列出。不同报道按[事件合并决定](general.md#2026-12-23-跨平台事件合并先通读标题再看卡片定案)处理。

## 2026-12-23 常规入口先存全部候选，再分批读文章页

- **定了什么**　按[上一条的安排](#2026-12-23-分别安排新闻列表正文复核和浏览器补采)实现。`news-text` 读一家的入口后，先把符合范围的新候选全部按栏目页上的标题、导语和时间存下来，再读文章页，每家每次最多 5 篇，先读新的。没读的留到下次，入口后来不再列出它们也照样读。
- **为什么**　原来每家每次只处理前 5 条新链接，后面的不存。入口往前滚动以后，这些链接就再也看不到了。12-23 试跑时 Business Insider 的入口有 40 条新候选，原来的做法只会留下 5 条。
- **跟着定的几件事**，都是 Claude Code 定的：
  - 文章页还没读到的报道先不初筛，读到后再筛，免得同一篇筛两遍。阅读页照常显示它，标“待判断”。
  - 一篇文章页读 3 次没读到，或者栏目页列出后 7 天还没读到，就不再等，按栏目页上的信息初筛。
  - 文章页被挡以后，这一家 6 小时内只读入口、不读文章页。入口被挡，这一家 6 小时内不请求。
  - 每家每次读取在采集库的 `news_listings` 表里记一行：读到几条、新的几条、读了几篇文章页、还有几篇在等，以及这次的列表和上次有没有重合。`./news daily status` 从这里看各家的情况和列表断档。
- **没选的**　把每次的上限调大。候选多的时候一次要请求几十个文章页，对网站不客气，也拖慢别的渠道。

## 2026-12-24 六家媒体补采完保留标签页

> 已由[只保留仍需手动人机验证的页面](#2026-12-28-只保留仍需手动人机验证的页面)取代。

- **定了什么**　Bloomberg、Reuters、WSJ、FT、纽约时报、华盛顿邮报的标签页，补采完不关。[方法文档](../sources/news/how-to-collect-news.md#用用户自己的-chrome)里“做完只关自己新开的页”对这六家不再适用，其他网站照旧。
- **依据**　用户在当天补采途中说：“news.md这几个收集完不要关掉”。没有说原因，也没有说是不是只这一次，先按以后都这样记。方法文档还没有改。

## 2026-12-24 仅新闻网站在 Chrome 受阻时转用 Firefox

- **定了什么**　补充[六家媒体共用的补采流程](#2026-12-23-六家媒体共用-chrome-补采和入库命令)。按用户要求，Codex 和 Claude Code 在新闻网站先用本机 Chrome。连接或页面加载出问题时，按[浏览器约定](../browser-rules.md#仅新闻网站在-chrome-受阻时转用-firefox)用本机 Firefox 接着读未完成的列表或原文，共用原来的断点和去重入库命令。[手动验证](#2026-12-19-新闻站需要手动验证时保留页面)和网站访问限制照旧。
- **为什么**　不同浏览器实际能读到的范围可能不同。[当天 Chrome 补采](../research/browser-collection.md#2026-12-24-claude-code-补采六家新闻媒体)时路透第 2 页提示访问暂时受限。[稍后单独复测 Firefox](../research/browser-collection.md#2026-12-24-firefox-复测路透科技栏目)时科技栏目可读，抽查的 3 篇都能看到末段和采编署名。两次的时间和页面不同，无法据此判断原因。
- **没选的做法**　不把 Firefox 设成所有渠道的备用浏览器，不用两个浏览器重复采同一批，也不改日常调度。当前 agent 必须能读到获准使用的 Firefox 窗口，只有 Chrome 工具时保留未完成项。

## 2026-12-24 Claude Code 用 Firefox DevTools MCP 操作本机 Firefox

- **定了什么**　Claude Code 通过 Mozilla 的 Firefox DevTools MCP 连接用户日常使用的 Firefox，沿用现有配置、登录状态和扩展，不另开独立浏览器或临时配置。什么时候转用 Firefox 仍按[上一条](#2026-12-24-仅新闻网站在-chrome-受阻时转用-firefox)。
- **为什么**　用户要求 Claude Code 能直接控制现有的 Firefox。桌面操作工具对浏览器只给只读权限，打不开网页，也不能滚动。接上后，打开网页、读正文和滚动都测通了，见[测试记录](../research/browser-collection.md#2026-12-24-claude-code-连接本机-firefox)。
- **没选的做法**　Firefox 只交给 Codex 操作，或由用户翻页、Claude Code 看屏幕读。Mozilla 建议给 agent 单独建一份配置，免得它接触日常的 Cookie 和登录状态。用户要求沿用现有配置，所以只开放打开和读取网页、输入、截图、执行脚本这几组功能。
- **换 agent 时**　MCP 是通用的，其他支持 MCP 的 agent 也能接，但要各自添加配置。这次的配置只存在本机的 Claude Code 里，只对本项目生效。

## 2026-12-25 自动补采和原文复核也保留六家媒体的标签页

> 已由[只保留仍需手动人机验证的页面](#2026-12-28-只保留仍需手动人机验证的页面)取代。

- **定了什么**　按[六家媒体补采完保留标签页](#2026-12-24-六家媒体补采完保留标签页)执行。六家媒体在 Chrome 和 Firefox 里的标签页都保留，其他网站只关自己新开的非验证页。
- **为什么**　内置 Codex 任务原来要求结束时关闭自己打开的非验证页，与采集方法冲突。用户要求修复。只改方法文档仍会留下这条相反的指令。
- **验证**　离线检查了列表补采和原文复核发给 Codex 的两份指令，未启动真实浏览器。其他 agent 继续按[采集方法](../sources/news/how-to-collect-news.md#用用户自己的-chrome)执行。

## 2026-12-26 常规新闻用 webxtract 对照正文，按网页核对标题和表格

- **定了什么**　用户同意保留站点正文，webxtract 用同一份网页检查漏段，明显差异交给 AI 离线核对。标题优先用可见主标题，单独保留数据表。这次只用已存的 89 份缓存重新提取并更新对应记录。
- **为什么**　89 篇中，原程序标了 76 篇全文、13 篇开头。webxtract 找回 Fortune 的 51 行数据，但另有一篇图文报道漏掉或截短了 8 段，33 篇混入订阅提示。它无法补齐网页没有提供的 13 篇正文。
- **没选的做法**　整体替换、按字数选较长正文、遇到差异就重访网站。保留原始链接、发布时间和完整度依据，采集不自动重跑初筛。见[两轮提取对比](../research/news-webxtract-2026-12-26.md)。

## 2026-12-26 同一篇新闻的标题优先于图片链接上的跳转路径

- **定了什么**　同地址有新闻标题时优先使用。列表中再次出现同一地址时，只补正尚未读文章页的路径标题，原日期与尝试次数不动。
- **为什么**　[Fortune 栏目对照](../research/quality-replay-2026-12-26.md)里，38 个地址中 11 个按钮文字比标题长，按长度选会显示路径，修正后为 0。历史 11 条中仍有依据的 10 条在副本补正。
- **没选的**　完全丢弃图片链接会漏掉只有图片的发现，改写所有历史标题也会干扰已有判断。

## 2026-12-26 分开报告新闻入口和待补的文章页

日常运行说清这次读了多少入口，另记当时有多少篇文章页留到下次。状态和汇总再从初筛用的同一个队列查现在的数、各站数量和最早一批期限。三次旧记录都写读全 12 家，同时四站各轮共留下 95、79、89 篇。没把正常分批当作采集失败，避免日常流程立即重试。也不用最后一次的库存冒充当前数。见[期限回放](../research/quality-replay-2026-12-26.md#读全入口仍有多少文章页没读)。

## 2026-12-26 新闻详情分开标明入库材料和复核范围

沿用原有的“读到文末后才以复核为准”，让详情页首、筛选列表和事件用同一份有效概括。只读开头的内容仍放在新闻复核里。事件出处也标明复核范围或补读需要。副本中 116 条已读到文末，原来页首 31 条只标标题、85 条只标导语，另有 1 条只读到开头的概括盖过初筛。不把文末复核改记成入库时就有全文，也不删除仅开头的材料。见[展示对照](../research/quality-replay-2026-12-26.md#新闻详情里的阅读范围)。

## 2026-12-26 自动初筛也读还在等文章页的新闻

- **定了什么**　取代 12 月 23 日「常规入口先存全部候选，再分批读文章页」中自动初筛要等文章页的部分。保留原采集频率、每家每次 5 篇、重试上限、访问受限时的暂停和手动命令默认行为。自动任务先筛当时能读到的材料，没变就沿用。首次判断优先于复核。六家媒体分批交回、同一条后来补到导语也会触发增量检查。
- **展示**　同一地址、同一标题补到更完整的材料，原入选保留到复核完成。已有的人工判断和同一版读到文末的结论仍优先。更换标题或地址不借用旧判断。
- **依据和取舍**　当时 317 篇有文章页记录的报道中，115 篇的文章页读取晚于首次入库，最长约 47.8 小时。继续等会推迟可见时间，提高每家上限又会多请求网站。改用已有材料，允许少量初判随后被撤回，也接受材料变多时多读一次。12 条隔离样本首轮由 5 条增加到 12 条，同样是 3 批，合计多处理 7 条短材料。见[对照记录](../research/incremental-2026-12-26.md)。

## 2026-12-26 不从复核概括自动补一手角色

新闻 V2 允许材料不足时留空。读到文末不自动升级，媒体等级和“采访”“披露”等词也不作自动回填依据。若以后想补角色，优先核对记者如何得到消息及对应原句。

[116 条文末复核回放](../research/competitive-evidence-2026-12-26.md#第七十三轮读到文末能不能自动补出一手角色)中，43 条空白若全改为一手，会改变 10 件事的主出处。用采访等词补 9 条，仍会错把评估机构访谈当记者采访。限定主语后只找到原有 21 条一手中的 6 条，另命中 1 条已标讨论的稿件。没有调整已有判断。

## 2026-12-26 按报道引用的完整网址查回新闻和事件

只索引有效的新闻 V2 入选判断在转述和讨论中选出的链接，原文、讨论等直接匹配排在前面。事件标出引用并可定位第一处，报道里用已存链接打开。未选链接、一般关键词、来源角色和事件归属照旧。

[45 次新闻引用回放](../research/competitive-links-2026-12-26.md#第七十四轮用报道引用的网址查回新闻)中，原始数据找到的引用从 0 到 45，关联展开后事件与地址从 7 对到 42 对。与原文并列会让 10 个能查到原文的地址中 9 个优先显示引用。仍按原规则折叠关联，默认找到 39 对。同一份报告可同时用于报道、后续和评论。

## 2026-12-26 纽约时报补采识别带日期和栏目的互动报道

列表提取与入库校验同时识别 `/interactive/年/月/日/栏目/稿名.html`，可有多层栏目。日期仍需列表、档案或原文等独立证据。未放开 `/article/` 和直播路径，不因标题相似就补历史数据。

[四份 Radar 归档回放](../research/competitive-media-2026-12-26.md#第七十五轮纽约时报的互动报道在哪一步被排除)中，两处校验都能认出的路径从 613 到 629。补上的 16 个里包括一条与 24 日待核标题很像的黄仁勋报道。没有发现 `/article/` 实例，直接按前缀全收还会误收 40 个构造的反例。

## 2026-12-26 彭博在栏目后用新闻地图补漏和日期

补充 19 日的栏目流程。站点允许访问时，栏目看完后在同一浏览器核对近期新闻地图，再查漏。地图属于手工辅助，和前次未定日期的同址材料一起预览。保留原栏目、翻页和搜索，不增必做断点，也不让后台请求地图。

[24 日材料回放](../research/competitive-media-2026-12-26.md#第七十六轮彭博新闻地图能补到哪些稿)中，按纽约时间 23 至 24 日，给栏目组补齐日期再比，加地图后新增稿从 12 到 26，入选从 11 到 23。先放地图会让完整样本中 15 篇的主栏目变成地图。额外候选多半只有标题，复核开销和长期稳定性仍需观察。

## 2026-12-26 补采列表按完整地址显示一次，同名入口区分页码和订阅栏目

同一篇新闻的同一列表地址只显示一次，保留原始来源记录和按钮提示。只有同名时才在按钮上写出明确页码，单独的分页入口在提示和无障碍名称里保留数字。纽约时报订阅按已知的文件名标明栏目，不折叠不同页码或不同订阅。

[411 篇补采稿回放](../research/competitive-media-2026-12-26.md#第七十七轮同名的来源按钮指向哪一页)中，52 个同名按钮能分清，少了 19 个重复入口，1,051 个按篇计算的目标都保留。没有只按名称去重，也没给所有入口加长标签，后者会挤掉窄栏中原先可见的后续标题。

## 2026-12-27 核对标题和提取表格前先排除内联样式隐藏的内容

常规新闻的正文、缓存和标题对照沿用同一套可见性判断。先排除内联样式隐藏的元素和子树，再把表格移出配图容器。只在最后清理文字会让隐藏的标题参与核对，也无法恢复表格原来所在容器的状态。离线样例中，6 词开头加一张隐藏表格曾被判为 129 词全文，修复后只计 6 词，显示同一张表格时仍能读到数据行。未改动历史缓存。

## 2026-12-27 纽约时报单独核对四个官方订阅，区分订阅和浏览器补采

常规入口和信源清单不变。补采时可用[四个官方订阅](../sources/news/how-to-collect-news.md#nyt-采集流程)按原文地址查漏。只有订阅证据的新记录标为订阅摘要，网页和订阅同时发现时保留两种入口。订阅和截图都不能证明专栏已翻完，工具不能读页也不能据此判为网站要求验证。

新闻粗筛原来在 `A.I.` 末尾的点后要求单词边界，漏掉后接空格、引号或行尾的写法，反而会匹配 `A.I.B.`。修正后同批科技订阅 20 条中通过粗筛的从 13 条变为 14 条。四个订阅共 110 条、101 个原文地址，按本次范围选取后新增 3 条，补齐 1 条。没有把四个订阅全部设为日常入口，也没有改初筛标准。

## 2026-12-27 六家新闻正文遇到人工验证按媒体暂停

正文复核沿用[只停需要验证的网站](general.md#2026-12-19-浏览器需要手动验证时请用户操作其他工作继续)。按原文主机名登记，交接时只列仍可读的媒体，每家恢复时核对自己的验证地址。旧记录可能把多站情况写在一段备注里，不能只凭一个网址自动恢复其余站。保留原来的整项暂停，等核实后处理。

12 月 27 日正式库有 159 篇待复核，其中纽约时报 31 篇。12 月 25 日一条整项暂停同时提到了多家媒体。取消全部暂停会重试尚未验证的网站，继续按整项暂停又会拦住其他媒体。正文复核和栏目补采仍分开，官方订阅的导语不算全文。

## 2026-12-28 只保留仍需手动人机验证的页面

取代 [12 月 24 日的补采约定](#2026-12-24-六家媒体补采完保留标签页)和 [12 月 25 日的自动补采与复核约定](#2026-12-25-自动补采和原文复核也保留六家媒体的标签页)。用户明确只需留下等待本人验证的页面，取消六家媒体一律留页的例外。补采或原文复核结束时，关闭本次任务在 Chrome 和 Firefox 新开的其他标签页，用户原有的标签页不动。

## 2026-12-29 直播只记可见开头，判断与正文复核沿用原始字串

CNBC 直播页面只取特定模板可见的首段和预览正文，标为开头。56 份留存页中 5 份直播可取约 3100 个英文词，其余 51 份提取结果不变。放弃按长度判全文，避免把仍在更新或只给预览的稿子算读完。

本机 Codex 输出时先约束现行 V2 中决定、补读、问题和概括的允许组合。其他客户端沿用原校验。仅可还原同篇空格旁的指定排版符，再核对连续原文字串，不放宽数字和词中字符。两份相同输出从一份通过到两份，另三份结构通过仍有一个统计分母须按原文纠正。校验不代替核实。

## 2026-12-29 列表更新按可见文字比较，旧稿实改仍要检查事件

入库比较忽略普通空格旁的指定零宽字符，避免仅排版改动触发重判。浏览器实际改到窗口外稿件时也检查最近读取与浏览记录，包括先由聚合入口发现的报道。35 条超窗失效记录有 33 条只是排版，另两条重判并读了新版。放弃每轮重判全部历史或全部沿用旧判断。

`events status --changed-title` 只列线索。12 条改题中仅两条需调整归属，分别是上一阶段的表态和后来改变的决定。自动拆分会误伤其余改写。

见[本轮实测与限制](../research/coverage-and-latency-2026-12-29.md)。

## 2026-12-30 分站验证记录独立保存

定时采集和人工复核可能使用不同版本。用正式库副本和本机已安装的上一版刷新正文待办，原有两家暂停记录变为零，只留下一条备注。把分站验证页面与备注单独保存在日常任务库，暂停和恢复与待办同时提交。旧程序再更新数量，两家记录仍在。单独恢复一家后另一家仍停。仅有旧版整项备注时不猜测涉及哪些站点。

查看待办时按当前正文队列计算数量。一次补读后旧记录为 160，实有 159。缺库时沿用原有记录。沿用同一字段无法抵抗整份替换，全部暂停又会耽误可读媒体。独立表由新版本读写，不改变定时周期，也不能让旧版本自动理解分站规则。见[实测](../research/coverage-and-latency-2026-12-29.md)。

## 2026-12-30 FT 原页正文不全时先看同篇 App 链接

FT 原页加载完仍缺正文时，先用同一浏览器核对 FT 官方 App 中的同一篇报道，再按原有约定决定是否换浏览器。访问限制和手动验证仍按原规矩处理。见[FT 原文复核](../sources/news/chrome.md#ft-原文复核)。

原页只出现插件提示时就记为未核实，会漏掉 App 能读到的文章。App 同时加载相邻稿件，按整页字数判断也会误判，还可能重复入库。因此核对文章编号、标题和文末，沿用原任务写回复核结果。首次重查的 11 篇旧记录全部读到文末，见[复测记录](../research/browser-collection.md#2026-12-30-ft-原文复测)。

## 2026-12-31 旧版关闭复核待办后仍显示未解除的分站验证

沿用 12 月 30 日的分站记录。旧版把整项标成完成时，新版仍按保存的验证页面和当前队列列出待办，人工查看和自动交接只给出可继续的媒体。测试中，模拟旧版关闭待办后，两站仍在等待验证，恢复一家后另一家仍暂停。直接隐藏完成项会漏掉验证记录，给出全站命令又会把暂停的媒体带回复核队列。这里只在读取时还原待办，验证完成后按原页面单独恢复。

## 待定

- **常规媒体积压时每轮读多少篇**　四家三轮留下 89 篇文章页，见[容量回放](../research/quality-replay-2026-12-26.md)。待选择固定上限或按间隔补读，暂不增加真实请求。

- **受控的 Firefox 要不要用于新闻补采**　12-24 用 Firefox DevTools MCP 试读六家，4 家出现人机验证，只有华盛顿邮报的列表和文章都能读，见[测试记录](../research/browser-collection.md#2026-12-24-claude-code-连接本机-firefox)。建议不用：Claude Code 继续用 Chrome，受阻时由 Codex 或用户在普通模式的 Firefox 里接着读。也可以留着这个 MCP，只用在不拦自动控制的网站上。
- 纽约时报 `/article/` 暂无真实样本。24 日查漏的两篇均待核实原站列表和日期，Artex 一篇还缺能对应的原站链接。

- **另建的新闻项目**：2026-12-14 已建在 `~/Desktop/github 学习/my-daily-news`。之后关于它的决定和待定事项记在那个项目的 `docs/decisions.md`，这里不再更新。

- 是否以 Techmeme 全部标题页打底，再读各站栏目页，直接请求打不开的先试官方 RSS，尚未定。以下是 2026-12-14 对精简前名单的试读记录，Reuters 当天没试。
  - 直接请求打不开的 11 家里，9 家的官方 RSS 能读：Financial Times（AI 栏目）、The Guardian（AI 栏目）、Fast Company（AI 栏目）、The Wall Street Journal、The New York Times、Politico、The Washington Post、The Atlantic（这 5 家是科技栏目）、Axios（12 月 20 日核实为精选订阅）。Forbes 试的地址返回 404，没找到可用的 RSS。
  - AI 栏目页能直接读的 11 家：CNBC、The Verge、Wired、Business Insider、Fortune、Nikkei Asia、South China Morning Post、Scientific American、BBC、NBC News、Tom's Hardware。CNN 只找到科技栏目页。MIT Technology Review 的栏目页直接请求读不到文章列表，它的 AI 栏目 RSS 能读。
  - Bloomberg 的 AI 栏目页返回 403，试的 RSS 地址跳到别的域名，程序按规则停了，没核实。
  - 各家 AI 栏目页的地址是按经验猜的，能打开的都返回了对应栏目的标题；有没有更合适的栏目没核实。
- 用户的 Chrome 里每家能连着看几篇、免费篇数多久恢复，还没测。12-14 和 12-19 逐站试读时每家只开了一篇文章。WSJ 12-14 两次结果不同，12-19 逐站试读和后续 3 篇抽查都能读到文末，原因没查。
- 六家媒体用 Chrome 补采的跨日稳定性。12 月 19 日试读 3 家遇到访问限制，12 月 23 日路透和纽约时报恢复可读。12 月 24 日这两家都在打开第 2 页时被拦，见[当天的记录](../research/browser-collection.md#2026-12-24-claude-code-补采六家新闻媒体)。仍需继续观察。
- 除了 Techmeme 首页，要不要为 Reuters 等也读全部标题页（/river，只有标题没有摘录）。
- `./news news-text` 要不要接进 gather，其他媒体的正文要不要增加专项复核。
- 共享请求客户端把 Retry-After: 0 当停止信号，别的渠道要不要改。
- 要不要"Techmeme 打底、各家 AI 栏目补漏"。2026-12-07 提过，没定。当时的测试：Financial Times、The New York Times、The Wall Street Journal 在 12-04 到 12-07 发的 AI 相关报道，上了 Techmeme 头条的分别是 25 篇里 8 篇、10 篇里 2 篇、19 篇里 3 篇；没上的里面，大的公司和资本新闻 Techmeme 多数用了别家的报道，政策、政治和特稿它没有。
- 怎么判断一条和 AI 有没有关系。科技栏目、全站入口和 Techmeme 读进来的，都要再判断。
