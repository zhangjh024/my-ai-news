# my-ai-news

从官网、GitHub、公众号、社区和论文榜等公开渠道采集 AI 生态动态。用 `./news gather` 统一采集，用 [`./news daily run`](#日常运行) 按各渠道的频率把采集、筛选和事件合并连起来跑。原有的本地 Markdown 日报仍只覆盖[官网清单](docs/sources/official-sites/official-sites.md)。

官网不收更新日志和版本说明。新闻和博客中独立发表的产品报道、Gemma 模型发布年表、Claude 系统提示词和 Anthropic 政策页仍在范围内。沿用旧库即可，新日报与按发布日期回看会排除停收的内容。已保存的日报保留出报时的原文，`report --saved` 和 `report --restore` 仍返回历史原版。

## 先试一个来源

在项目根目录使用 Python 3.11 或更新版本。程序使用 Unix 文件锁，已在 macOS 上验证。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
./news doctor
trial="$(mktemp -d)"
./news collect --source anthropic-news --data-dir "$trial"
./news report --data-dir "$trial"
```

首次成功时只建基线，预览里的历史文章不计入新增。再运行同一采集命令，程序会检查新增和修订。试跑目录仅供测试，日常使用要固定数据目录。

## 检查环境

`./news doctor` 逐项检查本机环境、AI 客户端、可选工具和信源配置。刚装好、换了电脑，或者某个渠道突然不能用时，先运行它。它只读，不采集，不调用模型，也不改数据。检查其他数据目录时加 `--data-dir`。

| 标记 | 意思 |
|---|---|
| ✓ | 可以用 |
| ✗ | 要先处理，否则不能正常采集。这一行会写明原因，命令以非零状态退出 |
| - | 可选项没有安装、登录或配置，只影响用到它的功能，不影响退出状态 |

装好 `requirements.txt` 就能采集默认渠道。下面几项按需要再装：

| 可选项 | 用在哪里 | 怎么准备 |
|---|---|---|
| Codex | GitHub 筛选、论文和中文提炼默认用它，其他 AI 命令加 `--client codex` 切换。社区每次都要用 `--client` 指定 | 安装后运行 `codex login`，用 ChatGPT 订阅登录 |
| Claude Code | 通用筛选和官网初筛默认用它，其他 AI 命令加 `--client claude` 切换 | 安装后运行 `claude auth login`，用 Claude 订阅登录 |
| Chrome 浏览器 | 由 agent 读取 Linux.do、Product Hunt 和部分新闻网站 | 安装在系统默认位置 |
| Playwright | 命令里的 `--browser` | 见[可选的 Chrome 读取](#可选的-chrome-读取) |
| 本地翻译模型 | 阅读页把英文标题和导语译成中文 | 见[中文阅读](#中文阅读) |
| Grok Build | 用 `x-discover` 搜 X 名单外的动态，或在 FxTwitter 用不了时用 `--x-build` 采固定名单 | 见[怎么收集 X](docs/sources/x/how-to-collect-x.md#从项目根目录用-grok-build-cli) |
| Grok Bot（Webhook） | 用 `x-discover` 搜 X 名单外的动态 | 见[一次性配置](docs/sources/x/x-discover.md#一次性配置) |
| 公众号本机处理程序 | `wechat-review --client local`，用你自己的接口读公众号全文 | 见[本机程序](docs/sources/wechat/review.md#本机程序) |

有几件事它不检查：

- 网络和各网站能否访问，要实际采集才知道。
- Grok Build 的登录和额度，以及 `--x-bot` 需要的 Grok Bot 桌面窗口和辅助功能权限。
- 数据库的完整性。只看能不能打开，避免影响正在运行的采集。
- GitHub、Hugging Face 和论文的来源写在程序里，没有配置可查，只检查提示词文件。

## 在本机浏览采集和筛选结果

普通入口首次打开默认看今天。「原始数据」和「筛选结果」都按本机时区的首次入库日期筛选。昨天发布、今天首次采到的文章归入今天，重复采集不重算。悬停卡片和详情保留原文发布时间。相对日期随本机日历更新，自定义日期保持固定。

刷新或在同一浏览器重开时，恢复上次的日期、信源、视图、排序、筛选和列表密度。搜索词不保存。AI 提炼预览单独记忆这些设置。

在项目根目录运行 `./news web`，打开 [本地阅读页](http://127.0.0.1:8765/)。若要查看前面的试跑目录，运行 `./news web --data-dir "$trial"`。端口被占用时可以加 `--port 8766`，按终端显示的地址打开。按 Ctrl+C 停止。

同一个服务也提供 [新版阅读页](http://127.0.0.1:8765/v2) 和独立的 [今日概览](http://127.0.0.1:8765/v2/overview)。两版共用本机数据，界面和阅读设置分开。已在运行的旧进程需要重启才能提供新路径，也可换端口并行启动。加 `--no-translate` 只用已有译文。

新版在宽屏上默认分栏阅读，窄屏先显示列表。按 `⌘ K` 或 `Ctrl K` 搜新闻，按 `/` 搜信源，按 `J` 和 `K` 翻阅，按 `F` 专注阅读，按 `S` 加入或移出稍后阅读。书签只保存在当前浏览器和端口下。概览按首次入库日统计，待合并消息单列。采集提示按当天的实际检查时间列出未完成的记录，未运行的信源没有检查结果。

- 打开后默认显示全宽列表。点左上角的信源名称打开侧栏，自动定位到当前信源。点箭头展开或收起分类，点名称切换列表。「仅看有内容」只隐藏当前条件下没有消息的信源，不改变列表。
- 在侧栏里按 `/` 搜索信源，可以一起输入上级和栏目名，比如 `OpenAI 安全`。按 ↓ 定位匹配项，按 Enter 选择。Esc 先清空信源搜索，再关闭侧栏。
- 切换「原始数据」和「筛选结果」时保留所选信源、日期和关键词。切到「原始数据」时清除判断标签和 GitHub README 复核条件，地址栏同步移除 `label` 和 `readme`。带时区的时间按本机时区显示，只有日期的原文保留信源标注的日期。
- 「原始数据」默认紧凑模式。有 AI 提炼的条目显示一行中文标题，悬停或用 Tab 键聚焦可看一句话概括。其他条目仍显示导语或正文开头，缺少摘录时显示标题。卡片同时显示信源、标题、判断标签和时间。「筛选结果」默认标准模式，标题下显示判断概括或理由。两个视图可以分别切换密度。
- 官网和论文不分这两个视图，顶部直接列出初筛分档，见[初筛官网文章](#初筛官网文章)和[采集和阅读每日论文](#采集和阅读每日论文)。
- 「事件」把各渠道说同一件事的入选消息合成一行，见[合并各渠道的同一件事](#合并各渠道的同一件事)。「原始数据」和「筛选结果」仍然一条一条列，三个视图共用信源、日期和关键词。
- 「筛选结果」默认展示「有价值」，数字统计全部匹配项，包含尚未加载的条目。可选其他标签或「全部标签」回看已判断内容，数字随所选标签变化。在「原始数据」里可以筛出「待判断」和「待重判」。
- 切换信源、视图、日期、标签、排序和其他筛选条件后，地址栏随之更新。刷新或复制链接可以恢复当前列表。正文搜索词会出现在链接里，不写入本机阅读偏好。
- 点一条消息，在右侧查看本地保存的正文或片段、判断理由和事实原句。按 J / K 阅读下一条或上一条。按 Esc 或点关闭按钮返回全宽列表，保留浏览位置。窄屏上点开消息会显示全屏详情。
- 左右拖动列表和详情之间的分隔线可以调整两边的宽度，浏览器会记住比例。双击分隔线恢复默认。用 Tab 键聚焦分隔线后，按 ← / → 微调，按 Home / End 调到最窄或最宽。

「筛选结果」和「原始数据」显示同一个中文标题。它来自 `judge run` 等初筛命令，公众号的标题由 [`wechat-review`](#公众号全文处理) 读完全文写出。

页面只在本机提供服务，按只读方式打开 `news.sqlite3` 和 `screened.sqlite3`。刷新不会启动采集或价值判断。没有筛选库时仍可浏览原始数据。

### 中文阅读

右上角默认选「中文」，也可以切换「原文」或「中英对照」。浏览器会记住选择。中文模式优先展示已有的 AI 提炼，其余沿用本机翻译的导语或标题。「筛选结果」用筛选库已有的中文概括或判断理由。原文、译文和提炼内容都可搜索。长文只译导语或开头，详情保留原始正文。

在「更多筛选」勾选「只看有 AI 提炼的条目」，或直接[查看官网已有提炼](http://127.0.0.1:8765/?briefs=1&source=@official)。此链接首次打开跨全部日期。各渠道初筛时写的标题从筛选库读取，单独提炼的从数据目录中可选的 `reader-briefs.json` 读取。页面不会调用远程模型。缓存未随仓库分发，素材变化后旧提炼自动失效。

首次在新机器上启用本地翻译时，在项目根目录运行以下命令。下载的是 Argos 英译中模型，安装前程序会核对 SHA-256。模型包内的说明将原始 OPUS-MT 模型署名为 Jörg Tiedemann 和 Santhosh Thottingal，许可为 CC BY 4.0。

```sh
.venv/bin/python -m pip install -r requirements-translate.txt
model_dir="$(mktemp -d)"
curl -fL https://argos-net.com/v1/translate-en_zh-1_9.argosmodel -o "$model_dir/en_zh.argosmodel"
./news translate --install-model "$model_dir/en_zh.argosmodel"
./news translate
./news web
```

翻译使用本机 CPU，文章不会发给翻译服务。模型放在 `~/.cache/my-ai-news/`。译文按原文内容缓存在数据目录的 `reader-zh.json`，相同文本复用，原文变化后重新翻译。没有安装模型或译文未通过检查时，仍能阅读原文。

- 装好模型后，打开或刷新阅读页时会在后台补译新增内容。稍后刷新可看到结果。用 `./news web --no-translate` 可只读已有缓存。
- 用 `./news translate --limit 20` 可先试少量文本，`./news translate --retry` 会重试未通过检查的文本。使用自定义目录时，`translate` 和 `web` 要指定相同的 `--data-dir`。

### 手动增量提炼中文标题和概括

日常的中文标题由 [`judge run`](#第一遍判断判断价值写中文标题) 在判断时一起写好。这些命令只补还没有标题的条目，比如七天以前的旧消息。公众号、论文、已初筛的官网文章、GitHub 已完成专项分析或命中疑似刷量标记的项目也会跳过。首次启用时，在下一次采集前对已有采集库执行一次 `./news briefs init`，记录现有条目的校验值，跳过历史数据。重复初始化不会覆盖它。使用自定义目录时，每条命令都要加上相同的 `--data-dir`。

```sh
./news briefs status
./news briefs run
```

`status` 只查看待处理数量。`run` 每次处理一批，用 Codex 的 GPT-6.3 Astra Medium，每批最多 50 条。没有增量时直接退出，不启动模型客户端。采集和刷新页面都不会触发提炼，没有定时任务。也可以用 [export 和 import](docs/processing.md#手动增量提炼) 接入其他工具。公众号的标题和概括改由[公众号全文处理](#公众号全文处理)写。

## 日常运行

```sh
./news daily run --dry-run
./news daily run
./news daily status
./news daily todo
```

`daily run` 只做到期的事，做完就退出。各渠道多久采一次、每次读多大范围写在 [config/daily.toml](config/daily.toml)，比如 V2EX 每 30 分钟、官网每 6 小时、Reddit 每天回查前 4 个完整日。每天过了两个整点（默认本机时间 7 点和 19 点）后的第一次运行，接着做各渠道的初筛、补正文和复核、事件合并，并更新阅读页的译文。完整说明见[日常运行](docs/daily-run.md)。

- `--dry-run` 只看现在运行会做什么，集中处理到期时列出每一步和它用的客户端。`status` 看每个任务上次尝试和上次读全的时间、缺口和待办，把失败、部分完成、待人工和确认无新增分开显示。`report` 汇总最近几天的成功率、前后列表重合、复查新增和模型用量。
- 每个任务是一条现有的采集或筛选命令，在单独的进程里运行，有时限。一个任务失败不影响别的，失败的只补没读到的部分，同一个时段最多再试 2 次。网站要求验证或限流后，6 小时内所有采集任务都不再请求这个网站，其余信源照常采。
- 集中处理的每一步只用配置里 `[ai]` 给它指定的客户端，失败不换别的。客户端额度用尽或没登录时，用它的步骤停下，已经写入的都在，采集照常，之后自动再试。想临时换一种，加 `--client codex`。
- Linux.do、Product Hunt、六家媒体补采和要在浏览器里读的正文，程序自己不做，记成待办。`./news daily todo` 列出每一项和做法。遇到人机验证时保留页面、只停那一个网站，见[遇到人机验证](docs/daily-run.md#遇到人机验证)。`./news daily report --last` 看最近一轮每个任务的明细。
- 程序不会自己安装定时任务。`./news daily schedule` 生成 launchd 和 cron 的写法，只显示，不安装。加 `--task 任务编号` 只为这几项采集任务生成一个定时，用来先把过后补不回来的 GitHub 日榜、新仓库搜索和热门模型采上，别的照旧手动运行，见[定时](docs/daily-run.md#定时)。
- 试跑加 `--data-dir 目录`，程序启动的每条命令都会带上它。个人设置写在 `~/.config/my-ai-news/daily.toml`，只写要改的项。

## 多渠道采集

```sh
./news gather --data-dir "$trial" \
  --channel official --source anthropic-news \
  --channel github --channel wechat --account 智谱 --account DeepSeek \
  --channel hn --channel papers
```

可以重复指定 `--channel`。省略时采集已接入的官网、GitHub 日榜和新仓库搜索、公众号清单里一级和二级的号、Hacker News、V2EX、社区清单里列出的 subreddit、Hugging Face 每日论文与博客。另可单独指定 `--channel models` 核对热门模型的公开卡片，入库的是前三名，首页 30 行的名次、点赞数和下载数每次另存一份。

[榜单](docs/sources/leaderboards/leaderboards.md)已暂停。默认采集、阅读页和增量提炼都跳过 Arena、skills.sh 和 Terminal-Bench。历史记录及其与 GitHub 项目的关联仍可用 `shortlist` 查看。手动采集需明确指定 `--channel skills`、`--channel terminal-bench --browser` 或 `--channel arena --arena-file 文件`。

热门模型和这三个榜每次读取成功，榜上每一行的名次和读数都存进采集库的 `channel_readings` 表，按读取记录的编号对应 `channel_runs`。条目里只留最后一次的读数，这张表留着每一次的，用来比较前后两次。GitHub 和论文各有自己的快照表。

- `--source` 只限制官网。`--account` 只限制公众号，用清单全名，可重复。
- 公众号默认采[公众号清单](docs/sources/wechat/wechat.md)里分级为一级和二级的号，目前 140 个，全部采一遍约 7 到 9 分钟。按篇过滤的号等程序能逐篇判断后再加入默认，现在只在用 `--account` 点名时采。清单里有行缺名称、订阅地址不对或分级不明时，整次采集不开始，提示行号。只读公开订阅，不访问微信原文。
- 公众号订阅里带全文。正文按段落存成纯文本，放在采集库的 `channel_bodies` 表，按 `feed` 和 `uid` 对应 `channel_entries` 里的文章。正文由订阅服务从微信转存，没能和原文核对。图片和视频没有保存。订阅里没有正文的文章，会在采集提示里写明篇数。每篇约 13 KB，按每天约 150 篇算，一年约 0.7 GB。
- GitHub 日榜每次采集都重读，同一个 UTC 日出现过的项目都保留，后来掉出榜单的也在，上榜天数按天计，一天读几次只算一次。新仓库搜索沿用同一 UTC 日首次保存的快照。上一份快照不在前一天时，这一次把建库日期的范围往前多查，断了几天就多查几天，最多多查 7 天，断档期间出了 7 天窗口的仓库还能补到一次。加 `--github trending` 或 `--github search` 只采其中一样。新仓库搜索用 GitHub 公开搜索接口取全部结果，结果不到 1000 个时几次请求读完，超过时按建库日期分天查，约 15 次请求、两分钟。接口用不了时改读网页搜索的前几页，`--github-pages` 设页数上限，默认 2 页。全部结果和语言、话题、许可证等字段都存进快照，交给筛选的只有今天第一次出现的仓库，和较前一日新增 star 最多的 20 个。疑似成批刷量的仓库照常交出，带上标记，筛选时归入待核对并写明原因。接口和日榜的原始响应另存在数据目录的 `raw/github/`，14 天后自动删除。
- 可在 `--channel github` 后加 `--check-repo 作者/仓库名`，单独核对本地 Hacker News、V2EX 或 Google AI 开发者论坛主帖直接链接的仓库首页。只看公开项目、编号、简介与 README，不接受任意地址、具体 issue 或跳转。不会自动遍历主帖中的项目。
- Hacker News 默认回看最近两个完整 UTC 日，按主帖编号更新。最近 7 天内没读成功过的日子会一起补读，隔几天才跑一次也不会漏。加 `--hn-date` 可指定发帖日，可重复，也可以是还没结束的当天。V2EX 只读最新主题窗口。两处都随列表保存主帖正文，Hacker News 只有站内帖和带说明的外链帖才有。不保存回复和用户名。
- Reddit 不直接请求，改读第三方归档 [Arctic Shift](https://github.com/ArthurHeitmann/arctic_shift) 的公开接口，不要账号。默认采[社区清单](docs/sources/communities/communities.md)里地址形如 `https://www.reddit.com/r/名称/` 的行，清单里没有时跳过。也可用 `--channel reddit --subreddit LocalLLaMA` 点名，可重复。默认回看前三个完整 UTC 日，最近 7 天内没读成功过的日子会一起补读，按帖子编号更新，只保留读取时至少 50 分的帖子，加 `--reddit-date` 可指定发帖日，`--reddit-back 4` 改成回看前 4 个完整日。归档里昨天的帖子明显没收全时，会提示归档可能滞后。归档里的分数约 36 小时后才更新，较近两天的结果会在后面的运行里补全。存标题、链接、发帖时间、分数、评论数和主帖正文，不存用户名和评论。接口查询超时会等 10 秒重试一次，仍失败就记为缺口。归档服务本身出错时，这次不再请求其他版块和日期。这是个人维护的免费服务，不保证长期可用。
- Linux.do 的程序请求会遇到 Cloudflare 验证，所以由能操作本机 Chrome 的 agent 按[采集方法](docs/sources/communities/how-to-collect-linuxdo.md)读“当天热门”并写成 JSON 文件，再用 `--channel linuxdo --linuxdo-file 文件` 校验入库。程序不请求 linux.do，只保留点赞不少于 50 的主题，文件有一处通不过校验就整个拒收。这条渠道依赖 agent 的浏览器控制能力和用户已通过验证的登录状态，不在默认采集里。
- Product Hunt 和 Arena 的程序请求也会遇到 Cloudflare 验证，做法和 Linux.do 一样：agent 按采集方法读页面写成文件，再用 `--channel producthunt --producthunt-file 文件` 或 `--channel arena --arena-file 文件` 校验入库。Product Hunt 读太平洋时间已结束那天的全部发布榜，只收票数不少于 50 的产品，见[方法](docs/sources/communities/how-to-collect-producthunt.md)。Arena 读文本、WebDev、Agent、文生图、文生视频五个子榜的前 15 名，见[方法](docs/sources/leaderboards/how-to-collect-arena.md)。都不在默认采集里。
- 用 `--channel forum` 单独采集 Google AI 开发者论坛和 Grok 社区论坛，可用 `--forum google` 或 `--forum grok` 只采一个。Google 论坛只取最新活动页与新帖订阅中编号、链接、标题、分类都吻合的主题，旧帖有新回复和不同语言的标题都会影响覆盖。Grok 论坛读 Announcements、Discussions、Guides、Showcase 四个栏目的订阅，不收 Support、Ideas、账单和扩展认证申请。两个论坛都按原帖时间取日，保存订阅里带的主帖正文和主帖中直接引用的 GitHub 链接，不读取回复或外链。
- 用 `--channel jike` 单独查即刻的 AI探索站，可用 `--circle 人工智能讨论组` 等清单全名指定圈子。每个圈子只读公开首页，入选帖子保留完整文字、原帖地址和互动计数。阅读页悬停卡片和详情都能看全文。只有摘录的旧帖再次采到时会补存正文。帖子按创建时间取日，首页可能漏帖。
- 发现 X 英文社区近 48 小时的 AI 动态时，Claude Code、Codex 和终端共用[同一条命令](docs/sources/x/x-discover.md)。`./news x-discover --preview` 查看提示词，`--check` 离线检查。`./news x-discover --once 任务名` 让 Grok Bot 和 Build 各独立搜索一次，按主帖 ID 合并，再由 FxTwitter 逐条重读原帖后入库。用 `--verify 任务名` 离线复核，`--save 任务名` 补存。
- `--channel x` 需明确指定。默认通过第三方免费服务 [FxTwitter](https://docs.fxembed.com/api/twitter/) 读 [X 清单](docs/sources/x/x.md)里的全部账号，不用登录，一轮约 10 分钟，读完一个账号就存一个。它有免费次数限制，每个 IP 每分钟最多 1000 次，一轮用 150 到 200 次。默认往回读 48 小时，停采更久时自动从上次读全的时刻接着读。用 `--x-handle` 点名，`--x-hours` 指定只读多久。收原创、引用、作者自己的线程，以及 200 个字符以上或 1000 赞以上的回复。清单加了账号后运行 `./news x-accounts --fill` 查数字 ID。[收什么、怎么看结果、改名怎么办](docs/sources/x/how-to-collect-x.md#固定名单用-fxtwitter-采)。
- FxTwitter 用不了时，X 可以退回 Grok。首次在终端完成 `grok login`，运行 `./news gather --channel x --x-build --x-handle OpenAI` 让 Grok Build CLI 在 Auto 下查上个完整 UTC 日。也可换用 `--x-bot`，需 macOS、Swift、辅助功能权限和已登录的 Grok Bot 专用窗口。[前提、超时恢复和离线导入](docs/sources/x/how-to-collect-x.md#1-用-grok-收集退路)。
- `--channel news` 目前只试读新闻清单中 The Verge 的公开首页主列表。核对可见标题、地址和发布时间，区分报道与快讯，不访问正文和外链。未覆盖其他媒体或站内栏目。
- Bloomberg、Reuters、WSJ、FT、纽约时报和华盛顿邮报用 `./news news-chrome plan` 查看任务。Codex 和 Claude Code 按[六家媒体补采流程](docs/sources/news/chrome.md)操作获准使用的本机 Chrome，预览后与 RSS、Techmeme 记录合并入库。用 `./news news-chrome status` 核对数量和断点。采集不调用模型，初筛另选一个客户端。
- 每日论文默认读首页显示的一期。用 `--channel papers --papers-date YYYY-MM-DD` 可补查一个上榜日。加 `--papers-back 2` 会沿页面给出的上一期再重读 2 期，之后遇到本地没存过的期次接着补，一次最多 14 期。页面日期不符会提示缺口，不把跳转后的榜单当成请求日的新一期。
- 核对论文与新项目时，可在指定 GitHub 或论文渠道后加 `--check-paper-repo 论文编号`。只对本地论文榜和新仓库搜索共同出现的项目，多读一个公开仓库首页。只核对 README 里的论文链接，不请求链接目标或下载代码。仅凭仓库同名不合并。
- V2EX、两个论坛、即刻、公众号订阅、Hugging Face 博客和 Linux.do 只显示当前列表。这次读到的和上次没有一条相同时，采集提示里会写明，并在采集库的 `channel_gaps` 里记下这段时间，`./news daily status` 能查到。Google 论坛每次只留下订阅里的一小部分，所以按订阅里的全部主题比。
- 数据写入同一目录的 SQLite。首次入库可能包含历史文章。单个来源失败后继续其他来源，命令以非零状态退出。可用 `--skip-host` 跳过已知受限的主机。采集不生成日报。

## 新闻初筛

采集与筛选可以分开执行。新闻媒体共用[第二版初筛规则](docs/sources/news/screening-v2.txt)，只读已经保存的标题、导语或正文节选。初筛不会自动打开报道。

```sh
./news news-review --status
./news news-review --client local --limit 20
./news judge show --channel news --json
./news web
```

- 每次只选一个客户端。`local` 使用单独安装的本机 API 程序，`codex` 使用 Codex CLI 的 Luna high，`claude` 使用 Claude Code 的 Sonnet 5.6 high。不会在失败时切换客户端。安装和字段约定见[新闻初筛说明](docs/sources/news/review.md)。
- 默认处理最近 7 个 UTC 日，按发布时间选取，缺失时用首次发现时间。可用 `--since YYYY-MM-DD` 或重复 `--site reuters` 等参数缩小范围。去掉 `--limit` 处理范围内全部待筛新闻。
- `./news news-text --review --client local` 采集后接着筛选。单独运行 `news-text`、Chrome 补采或 `gather` 只采集。六家媒体也可单独运行 `./news news-chrome screen --client local`。这些入口与 `judge run --channel news` 共用结果。
- 在 Web「新闻媒体」查看推荐、重点关注、普通收录、略过和原始数据。推荐包含前两档。详情保留原文入口、筛选依据、一手出处和补读问题。六家媒体的下一步见[Chrome 复核](docs/sources/news/chrome.md)。

## 社区帖的初筛、补正文和定案

社区帖由 `./news community-review` 单独处理，`./news judge run` 不处理社区。一条命令依次做规则预筛、初筛、补正文和读正文，做法见[社区帖的初筛、补正文和定案](docs/sources/communities/review.md)。使用试跑库时，给每条命令加上相同的 `--data-dir`。

```sh
./news community-review --status
./news community-review --client claude
./news web
```

- 调用模型时必须写 `--client`，每次只用这一种，失败就停下，不换别的。`claude` 是 Claude Code 的 Sonnet 5.6 high，`codex` 是 Codex 的 Luna high，`local` 是装在仓库外的本机程序。
- 初筛和读正文用同一套[判断标准](docs/sources/communities/standard-v2.txt)。初筛已经读到主帖全文的帖子一次完成，只读了标题的入选帖补正文后再读一遍。
- 默认处理最近七个 UTC 日，更早的帖子加 `--since` 才处理。已有结果不会因为换模型或改提示词而重跑。`--late-since 时间` 另外带上从那个时刻起才入库、但发帖日早于范围的帖子，[日常运行](#日常运行)用它接住晚到的条目。公众号、通用筛选和事件合并也有这个选项。
- `--status` 按渠道列出各阶段的条数，以及正文没取到的原因。

在[社区筛选结果](http://127.0.0.1:8765/?source=@community&tab=screened)里，打开筛选菜单可查看新入选、移出入选、未完成复核、正文未取得和待核实的帖子。需要浏览器核对的主帖可以单独导出任务再导入正文。

## 采集和阅读每日论文

```sh
./news gather --channel papers
./news paper-review --status
./news paper-review
./news web
```

前两步只采集 HF 每日论文、查看进度。第三步用已登录的 Codex CLI 读原始摘要做[第六版初筛](docs/sources/papers/screening-v6.txt)，再用第二版提示词解读重点论文。也可加 `--client claude`。已有结果会跳过。默认只处理最新一期，`--since 2026-12-20` 依次处理这天起上榜的每一期，后来才加进旧一期的论文也能筛到。要一次采集并处理当期，可用 `./news gather --channel papers --review`。

打开[论文阅读页](http://127.0.0.1:8765/?source=@papers)。PC 端按 HF 上榜日浏览，点开论文连续阅读，随时查看初筛和原始摘要。历史记录缺摘要时可按上榜日补采。分步运行、指定日期、隔离试跑和人工修正见[论文操作指南](docs/sources/papers/review.md)。

## 初筛官网文章

```sh
./news gather --channel official --review
./news web
```

第一行采集官网，接着用[第三版提示词](docs/sources/official-sites/screening-v3.txt)读标题和导语做初筛。个别网站没读到，不影响其他文章。第二行启动阅读页，打开[官网初筛结果](http://127.0.0.1:8765/?source=@official&days=7)查看近 7 天的文章。

- 顶部切换分档。「推荐」包含重点关注和普通收录，默认打开。待核对和略过要单独点开。「原始数据」是采到的全部文章，按栏目逐条列出。
- 列表直接显示中文标题和完整介绍。待核对显示要核对的问题，略过显示理由。切到「紧凑」可以快速扫标题，★ 是重点关注。
- 点开一条，可以看对谁有用、判断理由和引文、要核对的问题、原标题、原文链接和完整导语。
- 同一原文出现在多个栏目时，分档里只显示一次，从哪个栏目进去都能看到。标题或导语变了，旧结果不再显示，重新初筛后恢复。
- 日期按首次入库筛选，和下面 `--status` 的口径不同，条数可能差几条。选「全部时间」可以看到所有已初筛的文章。

已有采集数据时可以分开运行。

```sh
./news official-review --status
./news official-review --list
./news official-review --client codex
./news official-review --since 2026-12-20 --limit 25
./news official-review --failures
./news official-review --recheck 0123456789ab
```

- `--status` 看各档数量，以及待核对里有几篇读过原文、几篇没读到。`--list` 在终端列出中文标题、介绍、理由和原文链接。
- 默认处理最近 7 天发布或新发现的文章，按 UTC 计日。
- 同一原文出现在多个栏目时只判一次，读导语最完整的一份。判过的会跳过，标题或导语变了才重判。
- 默认用已登录的 Claude Code（Sonnet 5.6 high）。加 `--client codex` 改用 Codex CLI（Astra medium），它给出的重点会少一些，原因见[决定记录](docs/decisions/official-sites.md)。
- 没通过校验的自动补跑一次。仍不通过时命令返回非零状态，下次运行再处理。

待核对的文章会接着读原文页，用同一份提示词再判一次，每篇只再判一次。读不到的在输出和 `--list` 里写明原因，隔 12 小时再试，最多 3 次。重点关注目前只列出要看原文核对的问题，还不会自动读原文。判断结果存在 `screened.sqlite3`，读到的原文存在 `news.sqlite3`。

## 公众号全文处理

```sh
./news gather --channel wechat
./news wechat-review --status
./news wechat-review --client codex --limit 8
./news wechat-review --client codex
./news web
```

`wechat-review` 读订阅保存的公众号全文，不截断，一次写完价值判断、中文标题、一句概括、关键事实、筛选理由和原文引文。结果存进 `screened.sqlite3`，在阅读页的微信公众号里查看。详细说明见[公众号全文处理](docs/sources/wechat/review.md)。

- 调用模型时必须用 `--client` 写明这次用哪一种，没有默认值。`claude` 是已登录的 Claude Code（Sonnet 5.6 high），`codex` 是已登录的 Codex CLI（Luna high），`local` 是你装在仓库外的[本机程序](docs/sources/wechat/review.md#本机程序)，接口和密钥由它自己管理。
- 每次只用指定的一种。它失败时命令停下，不会换成另一种。处理过的文章换哪一种都不会再读。
- 默认处理最近 7 个 UTC 日发布、还没处理的文章，`--since` 改起始日。已有标题和概括的文章也按这个范围，只补判断，原标题保留。
- `--status` 只看进度。第一次用先加 `--limit 8` 看一批的效果。每批最多 8 篇，处理完一批存一批，中途停下再运行会接着处理。
- 没通过校验的文章自动补跑一次。仍不通过时命令返回非零，下次运行再处理。`--failures` 列出每次失败的原因。
- 没有这三种客户端时，用 `--export` 导出任务文件交给别的 agent，再用 `--import` 导入结果。

## 用本机代码代理筛选 GitHub 项目

下面的命令依次采集 GitHub、初筛简介、补采并复核 README，随后启动阅读页。

```sh
./news gather --channel github --review --readme --client codex
./news web
```

已有采集数据时可以分步处理。已有初筛结果可直接从第二行开始。

```sh
./news github-review --on 2026-12-20 --client claude
./news github-review --readme --on 2026-12-20 --client codex
./news web
```

示例使用已登录的 Codex CLI 或 Claude Code。普通 `gather` 只采集，加 `--review` 只做简介初筛，继续加 `--readme` 才做第二轮。`github-review` 默认只处理最近一次成功采集的观察日，`--since 2026-12-20` 依次处理这天起的每个观察日。

查看[GitHub 筛选结果](http://127.0.0.1:8765/?source=@github&tab=screened)，详见[操作指南](docs/sources/github-huggingface/review.md)。

## 看跨平台去重和筛选结果

```sh
./news shortlist --data-dir "$trial" --limit 10
./news shortlist --data-dir "$trial" --cross-platform --level all
./news shortlist --data-dir "$trial" --channel github --level review --json
```

`shortlist` 只读本地库，不联网，不改进度。默认看最近七个 UTC 日（含当天），用 `--since YYYY-MM-DD` 调整起始日。按主出处取日，论文用上榜日，榜单用观察日，原始发表时间保留在各自的记录中。这是候选复核结果，含首次建库的历史样本。

- 默认显示“优先”和“保留”。用 `--level priority`、`keep`、`review`、`skip` 或 `all` 查看优先、保留、待核对、略过或全部。每组都列出判断依据。只出现榜单名次、缺日期或归属不明的条目可能需要人工核对。
- `--cross-platform` 只看多渠道重合。相同原文和同一发布的不同报道分别标明。用 `--channel` 找包含指定渠道的组，其他出处仍保留。用 `--json` 看各出处的原始标题、链接、日期、观察时间和指标。
- 用 `--new-since 2026-12-14T02:43:00Z` 在上述日期范围内再筛出本地从该时刻起首次见到的组，含起点。换成要核对的带时区时间。每组的 `known_since` 取所有出处中最早的记录，包括按仓库或论文编号核对到的旧快照。各入口的 `first_seen` 单独保留。补采旧文也可能是本地第一次见到，发布时间另看 `published`。
- 采集缺口单列在筛选结果前，JSON 中为 `gaps`。按来源显示最后一次未成功的检查，Hacker News 分发帖日核对。公众号按批次列出时间范围内本地文章序号不全的情况，跨次补齐后提示消失。订阅只保留最近 10 或 20 篇，最后一批只缺开头几篇、其余序号连续时，算作超出保留篇数，不列为缺口。出现缺口时可能仍能看到以前保存的记录。没有提示也不能据此判断所有信源都已覆盖。

## 第一遍判断：判断价值，写中文标题

```sh
./news judge status
./news judge run --limit 40
./news judge run
./news web
```

`run` 把采集到的条目交给模型逐条判断：属不属于 AI 范围、有没有价值、是一手还是转述、涉及谁、关键事实，同时写好中文标题。处理新闻、X、Hugging Face 博客和热门模型。[官网](#初筛官网文章)、[GitHub](#用本机代码代理筛选-github-项目)、[论文](#采集和阅读每日论文)、[公众号](#公众号全文处理)和[社区](#社区帖的初筛补正文和定案)用各自的命令。标准见[采集后的统一处理](docs/processing.md)。

- 第一次用先加 `--limit 40` 看看效果，再去掉它跑完。默认处理最近七个 UTC 日，先判最新的，判过的会跳过。
- 默认用已登录的 Claude Code（Sonnet 5.6 high）。加 `--client codex` 使用 Codex CLI，新闻用 Luna high，其他渠道用 Astra medium。新闻单独按 [V2](#新闻初筛) 分批，`--limit` 仍按总数计算。要用新闻本机 API，指定 `--channel news --client local`。
- 每 20 条一批，判完一批存一批。中途停下或额度用完，再运行一次会接着判。
- `--channel` 只判指定渠道，可重复，比如 `--channel news --channel hf-blog`。
- 命令返回非零时，终端会列出没通过校验的条目和原因，下次运行会再判。

想用别的 agent 判断时，导出素材，让它照[采集后的统一处理](docs/processing.md)写结果文件，再导入。

```sh
./news judge export --per-channel 12 --output ~/.local/share/my-ai-news/judge/export-1.jsonl
./news judge import ~/.local/share/my-ai-news/judge/judged-1.jsonl
./news judge show --label V
```

- 采集库只读。判断结果写进同一数据目录下的 `screened.sqlite3`，被略过的条目也留一行，带标签和理由。
- `run` 和 `export` 只处理还没有判断的条目。明显的招聘、促销帖和疑似成批刷量的仓库由规则直接记下，不交给模型。公众号默认不导出，点名 `--channel wechat` 时才导出，用来人工修订。导出文件含公众号和新闻正文，要放在仓库以外。
- `import` 逐行校验：编号是这次导出的，标签和角色在约定范围内，事实的原句和链接都能在素材里找到。通不过的行拒收并说明原因，命令返回非零。
- 条目的素材或适用标准变了，条目会重新判断或导出，旧判断留着。第 3 版只扩大[新闻收录范围](docs/sources/news/how-to-collect-news.md#新闻收录范围)，其他渠道的第 2 版判断继续有效。人改过的判断不会被模型的盖掉。
- 榜单快照和首次建库带进来、没有发布日期的官网历史条目都不导出。
- 还没做的：补材料、在 `shortlist` 里显示判断结果。

## 合并各渠道的同一件事

```sh
./news events status
./news events run --client claude
./news events show --several --limit 20
./news web
```

同一件事被官网、公众号、X、新闻和社区都报道时，`events run` 把它们合成一个事件，每个出处都留着。它只读各渠道初筛已经写好的中文标题、概括和事实，不重读正文，不重判价值，所以要先跑完初筛再跑它。标准和步骤见[采集后的统一处理](docs/processing.md#第二遍合成事件)。

- 调用模型时必须用 `--client` 指定一种：`claude` 是 Sonnet 5.6 high，`codex` 是 Astra medium，`local` 是装在仓库外的本机程序。
- 相同原文的条目直接归到一起，不问模型。其余的先让模型通读标题找出可能的同一件事，再逐组看卡片定案。没有任何相近条目的直接单独成事件，不花额度。
- 归过事件的条目不再交给模型。之后每次运行只处理新入选的条目，后来的报道会归到已有事件上，没有新条目时不调用模型。
- 默认处理最近七个 UTC 日，`--since` 和 `--through` 改范围。第一次用可以加 `--limit 100` 看看效果。
- `--no-sweep` 跳过通读标题，省一些额度，但各家措辞不同的同一件事会漏。`--offline` 完全不调用模型，只按相同原文合并。
- 独立的评测、评论、后续、第三方接入和发布前的爆料不并进原事件，各自成事件并标出关联。
- 合错了用 `./news events split 条目编号` 拆出来，漏合了用 `./news events merge 事件编号 事件编号` 合上。编号见 `events show`，条目编号要加 `--json` 才显示。人工改过的，之后的运行不会改回去。
- 中途失败或额度用完时，已经合好的事件都在，没归入的条目下次运行再处理。

在阅读页点「事件」看合并后的结果：

- 每行是一个事件，显示主出处、事件标题、出处数量、涉及的渠道和概括。按首次入库日排，同一天里重点关注、跨渠道多、出处多的在前。
- 点开事件，右侧列出全部出处，主出处在最前。每个出处有自己的中文标题、角色、时间和原文链接，模型写的"补充"是这个出处多出来的信息。点出处标题看它自己的详情，再点顶部的"返回事件"回来。
- 关联事件默认收在它围绕的那件事下面，行里显示"相关 N"，详情底部列出来。点「展开关联事件」把它们列在主事件下方。
- 在「原始数据」和「筛选结果」里点开一条消息，如果它属于多出处事件或有关联事件，标题上方会有一行链接通到那个事件。
- 还没运行 `events run` 的入选消息各自单独显示，标"未合并"，顶部提示还有多少条。

## 收集和看官网日报

```sh
./news collect
./news status
./news report
./news report --save
```

- `collect` 读取已接入来源。可重复指定 `--source` 只检查部分来源。失败时返回非零状态，其他来源照常处理。遇到验证或登录要求会停止访问该域名。
- `status` 只读本地数据库，分别统计过去 24 小时内有成功记录的来源和最近一次检查成功的来源。按来源列出最近一次尝试、上次成功、当次保留数和库中最晚的完整发布日期。保存日报后仍能检查上次采集情况。采集时间不能用来判断信源是否停更。
- `report` 只读预览上次出报后的变化。采集中也能打开，只显示已写入的结果。新增、修订和待核对分开列出。先看覆盖提醒，采集失败时无法判断该来源有没有新消息。
- `report --save` 保存当天日报并登记进度。同一天再次保存只返回原文件，此后采到的消息留给下一期。只试了部分来源时建议先预览。
- `report --saved 2026-12-12` 从数据库只读输出出报时保存的原版。文件丢失、截短或另有批注时，也能看到当时的内容。重复保存、恢复或在出报时间后调用 `run` 时，若已有文件与副本不同，会给出提示并保留文件。
- `report --restore 2026-12-12` 从本机数据库补回丢失的日报，日期换成实际出报日。保存时会留一份原始 Markdown，恢复时不会覆盖已有文件或改变下一期进度。旧版已出报但没有副本时无法补回。当天文件缺失时，重复保存或在出报时间后调用 `run` 也会补回。
- `report --published-on 2026-12-11` 回看库中标为该日期的内容。带时区的时间按 UTC 取日。这个查询不登记出报，也不能复原过去某一天实际收到的内容。

默认目录为 `~/.local/share/my-ai-news/`，包含 `news.sqlite3` 和 `reports/`。指定 `--data-dir` 时，采集和出报要使用同一路径。数据留在仓库外，设在项目文件夹里会被程序拒绝。试跑时也可以先设环境变量 `MY_AI_NEWS_DATA_DIR`，之后不带 `--data-dir` 的命令都用这个目录，两个都写时以 `--data-dir` 为准。

## 复核分类筛选

```sh
./news audit --source google-workspace --contains Gemini
./news audit --source meta-engineering --contains AI --whole-word
./news audit --source google-workspace --published-on 2026-12-17
```

只读一个官网订阅的当前页，列出被分类规则筛掉的条目及原因。用 `--published-on` 查某一天，或用 `--contains` 在标题和订阅文字中查关键词。两者可同时使用。不会打开文章、翻页、写入采集库或改变日报。

带时区的发布时间按 UTC 计日。发布日期不明的条目只列数量，不用更新时间补。订阅页可能只保留近期内容，查到零条也不能断定当天没有发文。

查英文缩写时可加 `--whole-word`，要求关键词两边都不紧邻英文字母、数字或下划线。查 `AI` 时能找到“AI 眼镜”和“AI助手”，会略过 `Raising` 和 `OpenAI`。要查包含这些字母的品牌名或复数形式，可以去掉这个选项。

## 按时段运行

这是只管官网和 Markdown 日报的旧入口。要按各渠道的频率采集全部渠道，用[日常运行](#日常运行)。

```sh
./news run --dry-run --interval 6 --hour 8
./news run --interval 6 --hour 8
```

加 `--dry-run` 只读预检本机当前时段，列出待采集、尚未完成、失败后本时段不再重试的来源，以及当天日报的文件状态。不联网，不创建数据目录，也不补写文件。预检时要和正式运行使用相同的 `--data-dir`、`--hour` 和 `--interval`。未完成的检查可能仍在运行，也可能上次被中断。

`run` 每次检查一次到期任务就退出。默认每隔 6 小时收集，按本机时间当天 08:00 起生成一次日报。漏跑后下次调用时补查，短列表可能已有缺口。仅在当天尚未出报时保存。同一时段内再次运行会跳过已经检查的来源。如仍有采集失败，会列出原因并返回非零状态。

同一数据目录下，`run` 也会跳过本时段内已经遇到访问限制的域名。任务中断或先用 `collect` 单查过一个栏目时，其他同域栏目也会受保护。`run --dry-run` 可查看这些域名。手动执行 `collect` 会发起独立采集，遇到限制后请勿用它重试。

如果在采集程序外遇到访问限制，可给 `collect` 或 `run` 加 `--skip-host` 和完整主机名。每个主机名指定一次，子域名需单独指定。`run --dry-run` 会列出这些主机。实际运行时跳过相应请求，受影响的栏目显示未核实或部分失败，其他栏目继续。跨时段仍需跳过时，每次都带上该选项。

持续运行需要由本机 launchd 或 cron 定期调用项目中 `news` 的绝对路径。仓库没有安装定时任务，也不会发送通知。

## 单独试跑 GitHub 日榜

```sh
./news trending
./news trending --on 2026-12-12
```

首次调用 `trending` 时读取公开的全语言日榜，按 UTC 观察日存入本地库，再输出 Markdown。当天重复调用沿用已有的记录，不再请求。`gather` 和日常运行则每次重读，把当天出现过的仓库合在一起，这里会显示当天读了几次、几个仓库后来掉出榜单。`--on` 只查询已有记录。两种命令都支持 `--data-dir`，回看时将示例日期换成实际采集日。

快照按网页顺序列出所有候选，保留总 star、网页标的当日新增、语言、fork 数和在本地快照中出现的天数。原始页面另存在数据目录的 `raw/github/`，14 天后自动删除。还需按[新项目发现方法](docs/sources/github-huggingface/discover-new-projects.md)核对项目用途和可信度。`run` 不会自动读取日榜，候选也不会进入官网日报。

## 单独试跑 GitHub 新仓库搜索

```sh
./news github-search
./news github-search --all
./news github-search --on 2026-12-15
```

查最近 7 天创建、超过 100 星的公开仓库。用 GitHub 公开搜索接口取全部结果，每页 100 个，不登录。接口一次查询最多给 1000 个，超过时按建库日期每天分开查，某一天还超过就按 star 区间再拆。不登录时接口每分钟限 10 次，程序每分钟最多发 9 次，请求多时会等一会儿。同一个 UTC 观察日沿用首次保存的快照，再次调用不联网。换成自己的观察日可用 `--on` 只读回看。都支持 `--data-dir`。

默认只列两部分：今天第一次出现的仓库，和较前一日新增 star 最多的 20 个。加 `--all` 列出全部。只与前一天出现过的同一仓库编号比较总星数，缺少对照时留空。

- 第一次出现是指本地快照里第一次见到。前一天没有快照或快照不全时，结果开头会写明，这时列出的仓库里可能有早就存在的。
- 上一份快照不在前一天时，建库日期的范围往前多查，断了几天就多查几天，最多多查 7 天，结果开头写明查了多少天。补到的仓库算第一次出现，star 数是当天的，断档那几天的数补不了。改读网页搜索时不补。
- 接口读不到或核对不过时，自动改读网页搜索，`--pages` 设页数上限，默认 2 页。网页只能按总星数读到前几十个，结果里会标明来源是网页搜索、只读了部分。
- 接口分页期间结果有变化时，每个仓库只记一次，结果里标明可能不完整。拆开后仍有查询超过 1000 个时，结果里也会写明。
- 每个仓库除了编号、名称、star、fork、简介和建库时间，还存语言、话题、许可证、账号类型（个人或组织）、主页、最后推送时间、仓库大小和未关闭的 issue 数。接口没给或格式不对的留空，不猜。
- 接口返回的原始内容按请求存成压缩文件，放在数据目录的 `raw/github/日期/`，每次运行一个文件夹，附 `index.json` 记下地址、查询条件和校验值。14 天前的文件夹在下次采集时删除。改了整理规则时可以用这些文件重新整理，不用再请求 GitHub。
- 疑似成批刷量的仓库会标出来，单独列在最后，每批一行。同一天建、star 数和 fork 数都几乎一样、至少 5 个的算一批。star 数相差不超过 1%（至少 1），fork 数相差不超过 20%（至少 1）。另外，至少 3 个账号在几分钟内接连建库、又接连推送的，算一个人在操作，这些账号名下的仓库全部标出来。相邻两次建库不超过 60 秒，相邻两次推送不超过 5 分钟。这只是按数字规律标的，没有逐个核实，可能标错也可能漏掉。网页搜索拿不到创建日和 fork 数，退回读网页时不标。

候选仍需核实用途和热度，未接入 `run` 或官网日报。

## 看官网原文在 Hacker News 上的讨论

```sh
./news discussions --date 2026-12-11
./news discussions --repositories --date 2026-12-10
./news discussions --github-links --date 2026-12-12
./news discussions --text-posts --date 2026-12-11
```

联网查询指定 UTC 发帖日、至少 50 分的主帖，默认查前一天。用外链匹配本地库里各个日期的官网原文，同一篇原文列出不同讨论。分数和评论数是查询时的值。命令不打开外链、正文或评论，不写库，也不改变日报进度。使用 `--data-dir` 时指定已有的官网采集目录。

加 `--repositories` 可用主帖外链里的 GitHub 仓库名，查本地日榜、新仓库搜索和每日论文榜的线索。支持仓库首页、issue、PR、版本发布和文件链接。论文榜按每个榜单日的最新快照核对。仓库名匹配只供复核，不能证明项目与 AI 相关或值得推荐。

加 `--github-links` 可独立查看主帖直接链接的 GitHub 项目和事件，包括尚未出现在本地榜单的仓库。按仓库归组，逐帖保留原始外链和热度。这个选项无需采集库，不能与 `--repositories` 同用。

加 `--text-posts` 可单独列出查询结果中没有主帖外链的讨论。正文和评论里仍可能有项目链接。这个选项无需采集库，每帖附有单独核对的命令，运行该命令才会打开讨论页。

## 复核一个公开讨论页

```sh
./news thread --id 50856699
./news thread --id 50880426 --comments-on 2026-12-14
./news thread --site v2ex --id 1263595
./news thread --site openai --id 1396481
./news thread --site grok --id 166868
./news thread --site google --id 191483
```

把编号换成要核对的主帖编号。只读该页，从主帖外链、正文和本页可见的评论里找 GitHub 链接。按仓库名归组，保留事件和评论出处。评论分数没能核实时，不把评论当作高赞推荐。这个命令不依赖采集库，不会自动打开外链或保存候选。

默认查 Hacker News。用 `--comments-on` 可以复查较早的主帖，只列出本页中指定 UTC 日期的评论所含的 GitHub 链接。主帖外链和正文不计入。时间没能核实的评论单列数量。这个日期指评论的发表日，项目可能更早就已存在。

指定 `--site v2ex` 时分别标出主帖、附言和回复楼层。问题列表、里程碑和指向最新版本的动态入口单独标注，仍需核对仓库用途。

`--site openai` 读取 OpenAI 开发者社区的公开主题页。主帖和回复各自注明赞数，保留回复原有的楼号和地址。遇到分页只检查当前页，不能从首屏推断整个主题没有项目链接。

`--site grok` 读取 Grok 论坛的公开主题页。主题创建时间和主帖时间不同时会同时列出。项目预览卡片中重复的地址只算一次。网页没列回复直达地址时只记楼号。

`--site google` 读取 Google AI 开发者论坛的公开主题页。遇到只有图片且没有回答标记的回复时保留楼号，不请求图片。以上三个产品论坛的正文里若有未加链接的 GitHub 文字地址，命令提示回看原帖，不自动拼接网址或计入仓库数。

## 核对热门模型的量化关系

```sh
./news models
./news models --rank 2 --rank 3
```

默认抽查 Hugging Face 热门模型首页前三项。也可指定一到三个名次。只读取榜单和所选的公开模型页，遇到所选模型标注受限时停止。关系树、基座地址和模型标签都能对上时才将量化版列在同一基座下。保留各条原链接，适配器单列。此命令不下载模型文件，不写库，也不进入日报。

## 核对 Hugging Face 博客的署名

`./news hf-blog` 只读一次英文博客首页。程序核对主列表中每张卡片的标题、日期、链接和可见署名，排除社区推荐和版本日志。个人署名显示网页数据中带 HF 标记的作者数。卡片只列机构时显示机构名。标记不能证明机构正式发稿，署名不全时须另看原文。结果不写库，不进入官网日报。

## 单独试跑每日论文

```sh
./news papers
./news papers --date 2026-12-10
./news papers --on 2026-12-11
```

`papers` 只请求 Hugging Face 的每日论文首页，按页面上的上榜日归档。上一期缺失时会提示日期，可用 `--date` 联网补查指定日期，`--on` 只回看本地该日最新快照。都支持 `--data-dir`。

同日重新核对会保留有变化的快照，按论文编号比较，不把换序、点赞和补充仓库当作新论文。已知编号缺失时保留旧结果并报错。仓库信息仅供核对。此命令独立于官网日报和 `run`。

## 核对一个公众号的公开订阅

```sh
./news wechat --account 量子位
```

使用[公众号清单](docs/sources/wechat/wechat.md)里的完整名称。每次只查一个公开订阅，按北京时间和推送批次列出标题、序号及订阅提供的原文链接。订阅可能滞后或只保留一批中的部分文章。序号有缺口时会提示，连续也不能证明已收齐。订阅里最早的一批只缺开头几篇时，单独注明已超出订阅保留的篇数，不算缺号。

同标题的文章会显示篇数。若订阅还给出了相同的独立说明，会另外标明，原文链接逐篇保留。命令不访问微信原文，不调用 WeRSS，不保存数据，也不进入官网日报。

## 核对 skills.sh 上的同名技能

```sh
./news skills
./news skills --name agent-browser
```

只读取一次 Trending 公开页面，默认看列表前十项。`--name` 按完整名称查找，不区分大小写，保留不同仓库和网站来源。结果区分初始网页可见的卡片、折叠项和仅在页面数据里找到的项。只列页面实际给出的详情链接，不打开外链、不安装技能、不写库。安装读数的统计窗口没能核实，不能当作每天新增安装量。

## 核对 Terminal-Bench 成绩

```sh
./news terminal-bench
```

只读首页当前的榜单版本和成绩表，保留并列名次、模型设置和 agent。页面只有占位行时会报错。本机具备下方的浏览器环境时，可直接用 `./news terminal-bench --browser` 等待表格显示。命令不访问模型链接，不写库，也不按发布日期推断新上榜。

## 可选的 Chrome 读取

本机有 Chrome 时，可再安装 Playwright。默认命令不需要浏览器。

```sh
.venv/bin/python -m pip install playwright
trial="$(mktemp -d)"
./news collect --browser --source google-innovation --data-dir "$trial"
```

`collect` 和 `run` 都接受 `--browser`。程序用独立的临时会话读取 Google 主发布页的动态栏目。首次启用动态栏目只补充历史。该栏目或 Anthropic 文章列表的首屏接不上旧记录时，程序会点开公开的更多文章。展开后仍接不上会报错，并保留上次进度。

## 核对规则和运行离线测试

官网的配置和采集规则在 [config/official-sites.toml](config/official-sites.toml)。核实并更新配置后，用 `./news sources --write` 生成清单，再检查差异。试跑结果和覆盖限制见[官网决定记录](docs/decisions/official-sites.md)。

```sh
./news sources --check
PYTHONPATH=src .venv/bin/python -m unittest discover -s tests
```

测试不联网，也不调用模型。它同时检查文档里的链接和命令、官网清单与配置是否一致，以及发给模型的提示词有没有被无意改动。改程序之前先看[开发指南](docs/development.md)。
