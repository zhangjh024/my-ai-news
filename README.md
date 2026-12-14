# my-ai-news

从官网、GitHub、公众号、社区和论文榜等公开渠道采集 AI 生态动态。用 `./news gather` 统一采集。原有的本地 Markdown 日报仍只覆盖[官网清单](docs/sources/official-sites/official-sites.md)。

官网不收更新日志和版本说明。新闻和博客中独立发表的产品报道、Gemma 模型发布年表、Claude 系统提示词和 Anthropic 政策页仍在范围内。沿用旧库即可，新日报与按发布日期回看会排除停收的内容。已保存的日报保留出报时的原文，`report --saved` 和 `report --restore` 仍返回历史原版。

## 先试一个来源

在项目根目录使用 Python 3.11 或更新版本。程序使用 Unix 文件锁，已在 macOS 上验证。

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
./news sources --check
trial="$(mktemp -d)"
./news collect --source anthropic-news --data-dir "$trial"
./news report --data-dir "$trial"
```

首次成功时只建基线，预览里的历史文章不计入新增。再运行同一采集命令，程序会检查新增和修订。试跑目录仅供测试，日常使用要固定数据目录。

## 多渠道采集

```sh
./news gather --data-dir "$trial" \
  --channel official --source anthropic-news \
  --channel github --channel wechat --account 智谱 --account DeepSeek \
  --channel hn --channel papers
```

可以重复指定 `--channel`。省略时采集已接入的官网、GitHub 日榜和新仓库搜索、公众号样本、Hacker News、V2EX、Hugging Face 每日论文与博客、skills.sh 可见卡片。另可单独指定 `--channel models` 核对热门模型的公开卡片，或用 `--channel terminal-bench --browser` 读成绩表。

- `--source` 只限制官网。`--account` 只限制公众号，用清单全名。默认小样本为千问AI平台、阿里技术、机器之心和量子位。只查公开订阅，不访问微信正文。
- GitHub 使用同一 UTC 日首次保存的快照。新仓库搜索默认只查首页，首次采样可加 `--github-pages 2`。同日重复调用不会扩大已保存的样本。
- `--channel weekly` 只看《科技爱好者周刊》最新一期工具栏，保留直接指向 GitHub 项目的条目、期号和周刊链接。只标月份时按本地首次发现日筛选。不会自动打开推荐项目，AI 用途待核实。
- 可在 `--channel github` 后加 `--check-repo 作者/仓库名`，单独核对本地 Hacker News、V2EX 或 Google AI 开发者论坛主帖直接链接的仓库首页。只看公开项目、编号、简介与 README，不接受任意地址、具体 issue 或跳转。不会自动遍历主帖中的项目。
- Hacker News 默认回看最近两个完整 UTC 日，按主帖编号更新。加 `--hn-date` 可指定发帖日。V2EX 只读最新主题窗口。
- 用 `--channel forum` 单独采集 Google AI 开发者论坛。只取最新活动页与新帖订阅中编号、链接、标题、分类都吻合的主题，按原帖时间取日。保留主帖中直接引用的 GitHub 链接，不读取回复或外链。旧帖有新回复和不同语言的标题都会影响覆盖。
- 用 `--channel jike` 单独查即刻的 AI探索站，可用 `--circle 人工智能讨论组` 等清单全名指定圈子。每个圈子只读公开首页，保留文字摘录、原帖地址和互动计数。帖子按创建时间取日，首页可能漏帖。
- `--channel news` 目前只试读新闻清单中 The Verge 的公开首页主列表。核对可见标题、地址和发布时间，区分报道与快讯，不访问正文和外链。未覆盖其他媒体或站内栏目。
- 每日论文默认读首页显示的一期。用 `--channel papers --papers-date YYYY-MM-DD` 可补查一个上榜日。页面日期不符会提示缺口，不把跳转后的榜单当成请求日的新一期。
- 核对论文与新项目时，可在指定 GitHub 或论文渠道后加 `--check-paper-repo 论文编号`。只对本地论文榜和新仓库搜索共同出现的项目，多读一个公开仓库首页。只核对 README 里的论文链接，不请求链接目标或下载代码。仅凭仓库同名不合并。
- 数据写入同一目录的 SQLite。首次入库可能包含历史文章。单个来源失败后继续其他来源，命令以非零状态退出。可用 `--skip-host` 跳过已知受限的主机。采集不生成日报。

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

默认目录为 `~/.local/share/my-ai-news/`，包含 `news.sqlite3` 和 `reports/`。指定 `--data-dir` 时，采集和出报要使用同一路径。数据留在仓库外。

## 复核分类筛选

```sh
./news audit --source google-workspace --contains Gemini
./news audit --source meta-engineering --contains AI --whole-word
./news audit --source openai-news --published-on 2026-12-11
```

只读一个官网订阅的当前页，列出被分类规则筛掉的条目及原因。用 `--published-on` 查某一天，或用 `--contains` 在标题和订阅文字中查关键词。两者可同时使用。不会打开文章、翻页、写入采集库或改变日报。

带时区的发布时间按 UTC 计日。发布日期不明的条目只列数量，不用更新时间补。订阅页可能只保留近期内容，查到零条也不能断定当天没有发文。

查英文缩写时可加 `--whole-word`，要求关键词两边都不紧邻英文字母、数字或下划线。查 `AI` 时能找到“AI 眼镜”和“AI助手”，会略过 `Raising` 和 `OpenAI`。要查包含这些字母的品牌名或复数形式，可以去掉这个选项。

## 按时段运行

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

首次调用 `trending` 时读取公开的全语言日榜，按 UTC 观察日存入本地库，再输出 Markdown。当天重复调用沿用首次保存的快照。`--on` 只查询已有记录。两种命令都支持 `--data-dir`，回看时将示例日期换成实际采集日。

快照按网页顺序列出所有候选，保留总 star、网页标的当日新增和在本地快照中出现的天数。还需按[新项目发现方法](docs/sources/github-huggingface/discover-new-projects.md)核对项目用途和可信度。`run` 不会自动读取日榜，候选也不会进入官网日报。

## 单独试跑 GitHub 新仓库搜索

```sh
./news github-search --pages 2
./news github-search --on 2026-12-12
```

搜索最近 7 天创建、超过 100 星的公开仓库，按总星数降序。默认只读首页。`--pages` 指定首次保存的页数上限。同一个 UTC 观察日沿用首次快照，再次调用不会扩页。换成自己的观察日可用 `--on` 只读回看。两个命令都支持 `--data-dir`。

结果列出实际覆盖页数、搜索总量和每页观察时间。只与前一天出现过的同一仓库编号比较总星数，缺少对照时留空。跨页重复、顺序颠倒、总数变化或访问受限时整次不保存。候选仍需核实用途和热度，未接入 `run` 或官网日报。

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

同标题的文章会显示篇数。若订阅还给出了相同的独立说明，会另外标明，原文链接逐篇保留。命令不访问微信正文，不调用 WeRSS，不保存数据，也不进入官网日报。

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
