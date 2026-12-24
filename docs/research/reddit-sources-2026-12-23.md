# Reddit 归档停摆后，免费公开来源的实测

2026-12-23，请求发生在 12:38 至 13:05 UTC · my-ai-news · 独立试跑

没有登录 Reddit，没有调用模型，没有改采集程序。正式库和以前的试跑库只读，用来当对照。试跑文件在本机 `~/.local/share/my-ai-news/trials/reddit-alternatives-20261223/`。现行采法见[社区决定记录](../decisions/communities.md)，要不要按这里的建议换还没有定。

## 结论

1. **建议把公开数据集 [flyryan/ai-news-aggregator](https://github.com/flyryan/ai-news-aggregator) 接进 `reddit` 渠道，和 Arctic Shift 一起用，按帖子编号合并。** 它每天约 08:15 UTC 提交前一天的 Reddit 帖子，带编号、标题、发帖时间、分数和评论数。Apache-2.0 许可，普通 HTTP 请求就能读，不依赖某个 agent。
2. **它覆盖我们 9 个版块里的 5 个**：LocalLLaMA、singularity、OpenAI、ClaudeAI、StableDiffusion。归档停摆的 12-18 和 12-19，这 5 个版块的 181 个过线帖全部列出。再往前的 12-12 至 12-16 是 85%。
3. **它自己也会漏，发布后不补。** 查了 49 天，有 4 次整个版块一条都没有。所以不能拿它换掉 Arctic Shift，要两边互相补。
4. **另外 4 个版块没有同样好的免费来源**：GeminiAI、ClaudeCode、codex、opencode。Google News 的搜索订阅能补标题，停摆那两天合起来能找到 9 个版块 90% 的过线帖。但它没有分数和正文，使用说明只允许个人阅读器。建议先等 Arctic Shift 恢复，等不及再接。
5. **没有哪个免费来源能保证 2027-03 之后还在。** Reddit 剩余的公开 API 那时结束，到时要重新核对一遍。

## Arctic Shift 现在什么情况

- 最后一批帖子停在 12-17 18:07 UTC。维护者 12-18 说 [Reddit 开始拦截](https://github.com/ArthurHeitmann/arctic_shift/issues/99)，12-21 说人在旅行、碰不到服务器，大概会恢复，但说不出时间。
- 12-23 带日期的查询全部返回 500，换别的接口也一样，后端整体停了。
- **返回 200 不等于恢复。** `limit=100&sort=desc` 还能拿到数据，但响应头是 `cf-cache-status: STALE`，是 Cloudflare 约 44 小时前的旧缓存。把 `limit` 改成 7 就是 500。判断恢复要看最新一帖的时间。
- 10-09 以来，它的 issue 里有 11 条停摆或停更报告。
- 程序只自动补最近 7 天没读到的日子。12-18 最晚到 12-25 还会自动补，之后要用 `--reddit-date` 手动补。

## 怎么测的

用两套已有的数据当对照，看每个来源能找到其中多少。过线指至少 50 分。

| 对照 | 范围 | 怎么来的 |
|---|---|---|
| 停摆前 | 12-12 至 12-16，9 个版块共 665 个过线帖 | 正式库，来自 Arctic Shift 的完整日 |
| 停摆后 | 12-18 和 12-19，9 个版块共 265 个过线帖，其中 118 个被 AI 初选选中 | 12-20 的社区试跑，agent 在已登录的本机 Chrome 里逐版块往回翻读到的 |

停摆后的这套更能说明现在的情况。它的记录写明不保证收全。AI 初选是当时用 Luna 只看标题判的，不是定稿。

## 停摆两天的对比

| 来源 | 过线帖 265 | AI 初选 118 | 分数 | 正文 | 新鲜度 |
|---|---:|---:|---|---|---|
| 公开数据集，按 20 分筛 | 178，67% | 88，75% | 有 | 每个版块分数最高的 12 帖有 | 每天约 08:15 UTC，帖子已发出 3 到 27 小时 |
| 公开数据集，只看它覆盖的 5 个版块 | 181 个里 178，98% | 89 个里 88，99% | 同上 | 同上 | 同上 |
| Google News 搜索订阅 | 181，68% | 82，69% | 没有 | 没有 | 最新一条发出十几分钟到两小时，有的要 20 小时以上才出现 |
| 数据集，加 Google News 补另外 4 个版块 | 238，90% | 110，93% | 5 个版块有 | 同数据集 | 同上 |
| [reddit-ai-trends](https://github.com/liyedanpdx/reddit-ai-trends) | 25，9% | 13，11% | 有 | 没有 | 每天约 11:05 UTC |
| [AINews](https://latent.space/feed)（Latent Space） | 5，2% | 4，3% | 有热度数 | 约 1,900 字符的英文摘要 | 工作日一期 |
| Arctic Shift | 0 | 0 | | | 停在 12-17 |

## 公开数据集

由 TrendAI 的一个团队维护，用来生成他们自己的 AI 新闻站。上游用付费的 ScrapeCreators 接口采 Reddit，费用是他们付的。性质和 Arctic Shift 类似，都不是 Reddit 授权的渠道。仓库许可是 Apache-2.0，帖子文字的权利仍属发帖人。

每天两个文件，在仓库的 `web/data/日期/` 下：

- `reddit.json`：帖子编号、标题、版块、发帖时间、正文，约 0.8 到 1.6 MB。
- `replay-prompts.json.gz`：他们发给模型的原始输入，每帖带 `score` 和 `num_comments`。解压后最大 7.1 MB，只保留最近约 31 天。

**覆盖**

- 停摆前五天，5 个版块的 460 个过线帖找到 390 个。漏的集中在两处：r/singularity 12-15 只有 7/35，r/LocalLLaMA 12-14 只有 9/22，原因没核实。
- 停摆后两天 181 个全部找到，标题和 Reddit 上的逐字相同。

**分数**

- 读取时帖子才发出 3 到 27 小时，分数偏低。按 50 分筛，181 个里只剩 158 个。按 20 分筛能留 178 个，每天约 141 帖，比按 50 分多约 47 帖。
- 分数文件万一没了，可以改用 `reddit.json` 里模型打的 `importance_score`。取 40 以上能留 96% 的过线帖，每天约 242 帖。

**正文和外链**

- 有正文的都是原文。拿 11 篇和 Arctic Shift、浏览器读到的对照，10 篇一致，1 篇是它那边更长。
- 只有高分帖有。停摆两天的 61 个文字帖里 26 个带正文：300 分以上 9/9，100 到 299 分 11/26，50 到 99 分 6/26。另外 94 个过线帖只发图片或视频，本来就没有正文。
- 外链帖不给指向的地址。181 个过线帖里有 26 个是外链帖，都没有。

**稳定性**

- 最近 100 天只有 09-18 没有自动发布，后来补上了。7 天晚于 12:00 UTC。再早几天的 09-11，文件是空的。
- 11-05 至 12-23 的 49 天、5 个版块共 245 个版块日，整个版块缺失的有 4 次：r/ClaudeAI 在 11-30、12-07、12-10，r/LocalLLaMA 在 11-21。另有几次不到平时的一半。抽查的文件发布后都没有再改过。
- 这次一共读了它 70 多个文件，全部成功。

**在独立目录里跑通了一次**：用项目自己的请求客户端读 5 天，10 次请求没有重试，约 70 秒。列出 2,399 帖，按 50 分入库 474 帖，50 帖带正文，`./news shortlist` 能直接读。试跑前后正式库的编号和条数没有变化。

## Google News 搜索订阅

地址是 `https://news.google.com/rss/search?q=site:reddit.com/r/版块 after:日期 before:日期`，一个版块一天查一次。

- **能拿到**：标题和发帖时间，时间和 Reddit 的记录一秒不差。没有分数、正文和帖子编号，链接是 Google 的跳转地址。
- **覆盖**：停摆前后两次分别是 71% 和 68%，高分帖和低分帖差不多，4,000 多分的帖子也会漏。缺的 4 个版块里，GeminiAI 28/35，ClaudeCode 16/22，codex 13/24，opencode 3/3，每天共约 227 个标题要过一遍。
- **限流**：间隔 1.2 秒时第 12 次返回 429，间隔 6 秒时第 14 次，间隔 20 秒的 5 次都成功。每天只查几次够用。一次最多给 100 条，ClaudeAI 四次都碰到上限，GeminiAI 四次里有两次。
- **能不能用要用户定**：订阅里的版权说明只允许个人、非商业的阅读器使用，`robots.txt` 不允许一般程序读这个地址。
- **长处**：Google 在 [2024-02 的公告](https://blog.google/inside-google/company-announcements/expanded-reddit-partnership/)里说拿到了 Reddit 数据接口的使用权，所以它不靠即将关闭的公开 API。

## 看过但不建议的

| 来源 | 实测 | 不用的原因 |
|---|---|---|
| Reddit 的 `.json`、旧版页面、版块页、API 域名 | 都是 403，`.rss` 是 404 | 页面写明要登录或用开发者令牌 |
| Reddit 嵌入页和 oEmbed | 各读 1 次，返回 200。嵌入页有分数和评论数 | 两个域名的 `robots.txt` 都不允许程序读，按项目规矩没有继续测 |
| Reddit 网页的内部列表接口 | 没有请求。[last30days-skill](https://github.com/mvanhorn/last30days-skill) 和 [SurfSense](https://github.com/MODSetter/SurfSense) 在用 | 版块页已经拒绝程序，再走内部接口属于绕过限制。SurfSense 还要配代理和浏览器伪装 |
| 官方 API | [登记页](https://developers.reddit.com/app-registration)写明 2027-01-12 起停掉未登记的应用，2027-03 全部结束 | 据 [reddit-mcp-buddy 的说明](https://github.com/karanb192/reddit-mcp-buddy)，10-31 起不收新申请 |
| 官方 Devvit 平台 | 只读了文档 | 给在 Reddit 里运行的应用用，文档让外部程序去走上面的 API |
| PullPush | 每次都超时 | 不可用 |
| [Redlib 公共实例](https://github.com/redlib-org/redlib-instances) | 7 个里 5 个要过人机验证，另有 1 个 `robots.txt` 不允许 | 只剩 1 个志愿者维护的，不适合每天采 |
| [Open RSS](https://openrss.org/) | 能读，每个版块只有 10 条，没有分数 | 条款不允许未经许可保存内容，`robots.txt` 也不允许读订阅地址 |
| RSS-Bridge 公共实例 | 429 | 不可用 |
| Buzzing 的 Reddit 热门 | 停在 2026-02-06 | 已停更 |
| Bing 搜索订阅 | 7 条，都是旧帖 | 没有新内容 |
| Bluesky、Telegram、Lemmy 镜像，Hugging Face 数据集 | 没找到覆盖这些版块又每天更新的 | |
| 其他每天提交 Reddit 帖子的 GitHub 仓库 | [mzhao.me](https://github.com/cptidiot/mzhao.me) 每版块每期最多 5 帖，没有许可证。[daily-news](https://github.com/hellomypastor/daily-news) 每天只有几条 | 量太小 |

已登录的本机 Chrome 仍是现有的备用方法，12-20 那次 9 个版块都翻到了 12-18 之前。它要账号，也要能操作 Chrome 的 agent，不算公开来源，这次没有重测。

## 接入时要注意的

- **分数线单独设**：建议 20 分。它读得早，沿用 50 分会少一成多。
- **时区**：`reddit.json` 的发帖时间没写时区，实际是美东时间。对照的 571 帖全部正好差 5 小时，夏令时要按 4 小时算，所以用时区名换算，不要写死。
- **一期跨两个 UTC 日**：D 日的文件覆盖美东 D-1 日，即 UTC 05:00 到次日 05:00。
- **不能让它标记“这天读过了”**：补读逻辑按版块和日期判断哪天读成功。数据集的读取要分开记，否则 Arctic Shift 恢复后不会再回来补这几天。
- **不能盖掉更全的记录**：同一帖后写的会覆盖先写的。数据集没有外链地址，两边都有时应保留 Arctic Shift 的外链。
- **正文从 `reddit.json` 取**：`replay-prompts` 里的正文截到 500 字符。`reddit.json` 的正文后面可能接着热门评论摘要，要去掉。用户名不保存。
- **每次核对每个版块的帖数**：0 帖记为缺口。只按“少于平时一半”判断会有误报和漏报，周末本来就少。

## 还没核实的

- 上游能付费多久。它用的抓取服务也可能哪天被 Reddit 挡住。
- 停摆后的对照只有两天，一天周五，一天周六。
- Arctic Shift 恢复后会不会补上 12-17 18:07 之后的帖子。
- 能不能请数据集的维护者加上 4 个缺的版块，并公开外链地址。他们内部已经有外链字段，没有写进公开文件。提 issue 要用用户的 GitHub 账号，没有做。

## 试跑文件

| 文件 | 做什么 |
|---|---|
| `trial_import.py`、`data/` | 读数据集并写进试跑库 |
| `compare_all.py` | 停摆两天各来源的对比 |
| `fly_cover.py`、`fly_scores.py`、`body_check.py`、`board_gaps.py` | 数据集的覆盖、分数、正文和缺版块 |
| `gnews_fetch.py`、`cover3.py` | Google News 的查询和覆盖 |
| `monitor.py`、`monitor/log.jsonl` | 16 分钟里隔 5 分钟测了 4 轮：Google News、reddit-ai-trends、AINews 每轮都成功，Arctic Shift 每轮 500，PullPush 每轮超时。数据集是后来才找到的，不在里面 |
| `truth/` | 两套对照数据 |
