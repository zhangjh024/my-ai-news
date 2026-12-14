# 决定记录：GitHub 与 Hugging Face

## 2026-12-12 试读 GitHub Trending 日榜

- **怎么试的**：05:26 UTC 打开 [Trending](https://github.com/trending)，核对时间范围为 Today。逐行检查仓库名、榜单顺序、总 star 和当天新增，再打开榜首[仓库主页](https://github.com/mksglu/context-mode)读 README。
- **结果**：15 行对应 15 个不同仓库，每行都能区分总 star 和 `stars today`。榜首是给编程 agent 用的插件。第 3 名当天新增比第 1 名多，不能按新增数重排来还原榜单。没有前一天的快照，没能核实重复上榜次数。
- **遇到的问题**：总 star 链接在日榜上有数字，但打开榜首的 Star 用户列表返回 404，已停。没能核实最近点 star 的账号，也没有跨平台记录可作对照。此次只验证了发现入口，未判断项目是否刷量或应当收录。

## 2026-12-12 试读新建仓库搜索的首屏

- **怎么试的**：按清单把日期换成当天往前 7 天，打开[仓库搜索](https://github.com/search?q=created%3A%3E2026-12-05+stars%3A%3E100&type=repositories&s=stars&o=desc)，确认条件是 `created:>2026-12-05 stars:>100`，排序为 Most stars。只读结果首页，打开 [Qwen-SVG](https://github.com/QwenLM/Qwen-SVG) 交叉核对。
- **结果**：页面显示 372 个结果，首页只有 10 个。首页有两个不同仓库均显示 2.7k，但各自的 star 链接上有不同的精确计数。抽查的仓库与搜索页精确计数一致。
- **影响**：只看首屏会漏候选，按缩写计算涨幅还会漏掉小幅变化。没有前一天的同口径快照，没能核实跨日增量。

## 2026-12-12 用 Trendshift 回查上榜历史

- **怎么试的**：从 [Trendshift 首页](https://trendshift.io/)和 [GitHub 历史榜](https://trendshift.io/github-trending-repositories)各打开一个仓库的统计页，核对 GitHub trending history 中 All languages 的日期和名次。
- **两种榜单**：同一时段，日榜榜首在 Trendshift 首页排第 8。[该仓库的历史图](https://trendshift.io/repositories/24012)当天的点是第 1，和 GitHub 日榜一致。首页标明是自有榜单。
- **计数不一致**：历史榜列表给 [obra/superpowers](https://trendshift.io/repositories/17415) 标了 120 次。详情页默认图里能读到 119 个不同日期的排名点，其中 5 天排第 1，与图上标注的榜首天数一致。总数差异的原因没能核实。保留现有只作参考的处理。

## 2026-12-12 用人工精选周刊检查补漏

- **怎么试的**：从[科技爱好者周刊](https://github.com/ruanyf/weekly)打开[第 423 期](https://github.com/ruanyf/weekly/blob/master/docs/issue-423.md)，看完工具栏，选取两个有字幕翻译或音频处理功能的应用，分别读项目 README。
- **结果**：[MoCast](https://github.com/ismoshushi/mocast) 的说明能核对到语音转写、翻译和总结，[Voxril](https://github.com/Harrison-Yuan/Voxril) 的说明能核对到本地 AI 变声。周刊对这两个应用的简介都没写 AI，只按关键词筛会漏。
- **对照范围**：两个仓库均未出现在刚核对的 GitHub 日榜和新仓库搜索首页。没有完整搜索结果和历日快照，没能核实此前是否发现过它们，不能据此计算漏收率。本轮只核实项目用途，不作收录决定。

## 2026-12-12 试读 HelloGitHub 月刊

- **入口和正文**：直接请求[月刊目录](https://hellogithub.com/periodical)只读到页面框架。用未登录的 Chrome 等期号出现，点开标记为新的[第 128 期](https://hellogithub.com/en/periodical/volume/128)。单期页可以直接请求，正文中 41 个不同的 GitHub 仓库链接和浏览器里的一致。已更正清单中的入口读取方式。
- **抽查**：打开 [Modern Web Guidance](https://github.com/GoogleChrome/modern-web-guidance)，README 说明它是一组供编程 agent 使用的 skill。它没有出现在本次核过的 GitHub 日榜和新仓库搜索首页。其余链接只比对了两种读法的结果，没逐个判断是否收录。
- **日期不一致**：同一期的 Published on 在直接请求中显示 2026-11-27，在本机浏览器显示 2026-11-26。没能核实准确发布时间。

## 2026-12-12 试跑热门模型合并

- **怎么试的**：打开 [Hugging Face 热门模型](https://huggingface.co/models?sort=trending)，只看当时排在最前面的 3 张卡片，逐个打开模型页核对 Model tree。
- **结果**：[unsloth 的版本](https://huggingface.co/unsloth/Qwen4-35B-A3B-GGUF)和 [ISTA-DASLab 的版本](https://huggingface.co/ISTA-DASLab/Qwen4-35B-A3B-GSQ-RCO-GGUF)都标为 Quantized，Base model 均指向[榜首的 Qwen 原模型](https://huggingface.co/Qwen/Qwen4-35B-A3B)。按清单的合并规则，这里只留下一个原模型。
- **限制**：原模型的树上也列有微调、合并和适配器分支。只看 Base model 而不看关系会把这些分支一起折叠。本次只验证了有明确量化标记的情况，没能核实缺失关系时能否可靠合并。

## 2026-12-12 对照 Hugging Face 博客主列表和订阅

- **怎么试的**：打开[博客首页](https://huggingface.co/blog)和页面声明的[订阅](https://huggingface.co/blog/feed.xml)。主列表的 14 个不同链接都在订阅的 937 个链接中。首页另有 Community Blog & Articles 推荐区，这次没有把该区计入主列表。
- **署名**：[主列表首篇](https://huggingface.co/blog/training-swarms-part-2)标为 2026-12-11，有指向 Hugging Face 博客仓库的编辑入口。[另一篇](https://huggingface.co/blog/nvidia/open-data-behind-nemotron-models)标为 2026-12-10，署名包含 NVIDIA 团队，在主列表和订阅都能找到。清单已注明来源混合，仅排除社区推荐区不足以判断文章归属。

## 2026-12-12 同一天两次核对 GitHub 日榜

- 07:31 UTC 再次匿名读取 [Trending](https://github.com/trending)，与本次早先保存于仓库外的页面对照。两次都是 Today，语言和编程语言均为 Any。15 个仓库的顺序、名称和 `stars today` 逐行相同，总 star 数则全部发生变化。榜首总数从 37028 变为 37114，两次显示的当天新增都是 468。
- 日榜读取程序逐行核对仓库名称、链接、总数和当天新增，按原始顺序保留结果。遇到空榜、筛选范围不符、计数缩写、链接不匹配或仓库重复时整页报错。只读取榜单，没有再次访问此前打不开的 star 用户列表。两次读数相隔不到一天，无法用总数之差推断日增量。

## 2026-12-12 试存和回看 GitHub 日榜快照

- 新增独立命令 `./news trending`。用现有的本地 SQLite 按 UTC 观察日保存首次成功读取的全语言日榜。另可用 `./news trending --on 2026-12-12` 只读回看。先不接入官网日报，榜单包含非 AI 项目，仍需按发现方法核实。
- **实跑**：07:32 UTC 存下 15 行，与此前打开的页面相比，仓库顺序、当日新增相同，6 个总 star 数又有变化。按仓库地址分批查询 GitHub 公开元数据，15 个名称都对应公开仓库。没能核实所有仓库的 AI 相关性和 star 真实性，没有据此收录项目。
- **核对**：同日重复调用和按日查询都与首次输出逐字节相同。与运行前的库副本逐表比较，官网采集、条目、变更和出报记录都未变。离线模拟跨日、大小写变化和写到一半失败，验证了每个仓库每天只计一次、回看不受后一天影响、失败不留下半张榜。实际跨日表现还没能核实。

## 2026-12-12 从日榜按项目用途初筛并核对讨论

- 把本次 15 个公开仓库分批打开，只读 README 中的用途和项目介绍。按主要用途每个只归一类，11 个符合项目范围，其中 skill 与插件 5 个、agent 与框架 3 个、AI 应用与工具 2 个、编程 agent 1 个。其余包括游戏角色规划工具、资料合集和通用开发工具。只看 AI 或 skill 关键词会误收。
- 用先前检查过的 Hacker News 帖子、V2EX 讨论、即刻页面和周刊样本比对仓库链接，未直接命中日榜上的当前仓库名。另查榜首项目时发现，[较早的讨论](https://news.ycombinator.com/item?id=47148025)为 84 分，[按现名发的帖子](https://news.ycombinator.com/item?id=50324789)为 1 分。前者指向的[旧仓库地址](https://github.com/mksglu/claude-context-mode)会跳转到[当前仓库](https://github.com/mksglu/context-mode)。
- 这次只做用途初筛。讨论样本少、仓库还可能改名，没命中不能当作刷量证据。没有重试无法访问的 star 用户列表，也未根据日榜增删固定信源。

## 2026-12-12 核实 HelloGitHub 同一期显示不同日期的条件

- **怎么试的**：用独立 Chrome 会话打开同一个[第 128 期英文页](https://hellogithub.com/en/periodical/volume/128)，分别按纽约和上海时区读取。对照直接返回的页面、加载完成后的日期、期号及 GitHub 链接集合。
- **结果**：两次初始页面都显示 2026-11-27。加载后纽约显示 2026-11-26，上海显示 2026-11-27。两种时区与直接请求得到的 41 个仓库链接完全一致。
- **限制**：两次页面里的 `publish_at` 都是 `2026-11-27T08:11:37`，未标明时区。能确认显示日期受浏览器时区影响，没能核实原始时间对应的 UTC 时刻。同一期不应因日期显示不同而重复报。

## 2026-12-12 复查新建仓库搜索的分页边界

- 沿[同口径搜索首页](https://github.com/search?q=created%3A%3E2026-12-05+stars%3A%3E100&type=repositories&s=stars&o=desc)上的 Next 打开[第 2 页](https://github.com/search?q=created%3A%3E2026-12-05+stars%3A%3E100&type=repositories&s=stars&o=desc&p=2)。两页都显示 377 个结果、共 38 页。前 20 个仓库 ID 各不相同，与同条件的仓库搜索结果顺序和名称一致。与当天日榜的 15 个仓库按全名比较没有重合。
- 较早的首页显示 372 个结果。两次首页的 10 个仓库顺序相同，精确 star 数全部变化。抽查[第 10 个仓库](https://api.github.com/repos/anshpay/simbox)和[第 11 个仓库](https://api.github.com/repos/RitOnchain/awesome-free-ai-apis)，编号相同，创建时间均符合查询条件。前者在搜索页为 2314 星，随后查仓库为 2315 星，后者两次均为 2227 星。
- 仅验证前两页，没能核实全部结果、跨日增量或 star 真实性。分批读取会遇到计数变化，不能把各页当成同一时刻的完整快照。

## 2026-12-12 日榜按仓库编号核对改名和重名

- **依据**：两次公开日榜里，每个标题链接的仓库编号都可读。逐一对照 GitHub 的公开仓库记录，15 个编号均与对应仓库一致。只读标题链接的仓库编号，不访问登录入口或 star 用户列表。
- **处理**：新快照把编号与当时的仓库全名一起保存。跨天统计优先对照编号。同名记录缺少编号时暂按全名匹配，如果截至观察日已有不同编号使用过同一全名，身份不明的旧记录不参与合并。历史快照不根据后来的改名重写。
- **核对**：在仓库外用日榜页面模拟连续 3 天，先改名保留编号，再保持名称但换成另一个编号。原来只按名称统计时结果为 1、1、2 天，现在为 1、2、1 天。另用实际旧库副本验证升级前后 15 行的名称、名次和计数不变。没有把模拟日期当成真实上榜历史。

## 2026-12-12 把公开搜索页的计数核对写成程序

- 用这次打开的两份首页和一份次页在本机回放。查询条件按观察日往前推 7 天，只要超过 100 星的公开仓库，按总星数降序。程序核对查询路径、排序按钮、页码和下一页目标，再把结果里的仓库编号、全名、精确计数与可见链接逐一对应。只读链接旁已显示的数字，不打开点星用户列表。
- 较晚一组的前两页有 20 个不同的仓库，编号和全名与前面独立核对的记录全部相符。离线模拟排序改变、页码跳号、计数缩写、编号不符和不完整页面，均报告失败。测试使用自造页面，真实搜索结果没有进仓库。

## 2026-12-12 试存和回看新仓库搜索快照

- **方式**：`./news github-search` 默认只读首页。试跑用 `--pages 2`，按 UTC 日留存首次成功的结果和每页的观察时间，`--on` 可离线回看。只对照前一日同编号的总星数。暂时独立试用，未接入官网日报或定时运行。
- **实跑**：08:35 UTC 读到 38 页中的前 2 页，20 个不同仓库，页面总数为 377。逐个查看 GitHub 仓库资料，20 个都为公开，编号和名称对应。与今天较早那组前两页逐个对照，顺序未变，18 个总星数有变化。没有前一天的快照，跨日差值全部留空。没能核实余下页面、项目用途和 star 真实性。
- **核对**：重复调用、按日查询和首次输出逐字节相同。对照运行前的库备份，官网采集记录、条目、变更、已存日报及日榜数据未变。离线模拟改名、旧名复用、星数下降和隔日缺查，均按编号和日期计算。任一页受限、出现重复仓库、跨页排序倒置、总数改变或跨过 UTC 午夜时，整次试跑不留半份快照。

## 2026-12-12 按 README 初筛新仓库搜索结果

- **用途**：逐个读前两页 20 个仓库的 README，按主要用途暂列 9 个候选，AI 应用与工具 4 个、MCP 2 个、编程 agent 相关 2 个、提示词 1 个。另有通用软件 5 个、模型与研究 3 个、资源目录 1 个、用途待核对 2 个。只核对说明，未安装或执行。
- **容易误判的地方**：有仓库名称只提数学，README 里有 MCP 服务。另一个仓库介绍了如何让 agent 使用通用测试工具，单靠这段指引没能核实它本身是否属于 AI 工具。只按名称或出现过 agent 一词筛选都会有偏差。
- **交叉核对**：20 个全名均未直接命中此前打开的日榜和社区样本。再按完整仓库名分别查询 Hacker News 主帖链接中的 Game-Anything、fastsh、sleepytoken，都没有命中。没能核实讨论是否使用其他地址，不能据此判为刷量。没有更改信源清单。

## 2026-12-12 文章路径能否识别 Hugging Face 自己的稿件

- 本次保存的公开博客订阅里有 937 项，逐条检查都只有标题、发布日期、链接和标识。路径在 `/blog/` 之后只有一段的有 791 项，还有 146 项有两段。订阅没有作者和机构字段。
- [Phonon 文章](https://huggingface.co/blog/phonon-15-languages)路径只有一段，也有到 Hugging Face 博客仓库的编辑入口，但署名区 5 位作者中有 3 位标注 [Gradium](https://huggingface.co/gradium)。其余 2 位没标机构，不能据此推定归属。
- [评估报告文章](https://huggingface.co/blog/evaleval-eu-ai-office)也只有一段路径。4 位作者的署名中有 2 位标注 [Hugging Face Policy Team](https://huggingface.co/hfpolicy)，另两位分别标注 [EvalEval Coalition](https://huggingface.co/evaleval) 和 [Apart Research](https://huggingface.co/apart)。两篇都出现在主列表和订阅。只看路径或编辑入口会漏掉联合署名。

## 2026-12-12 热门模型里的量化与适配器

- **怎么试的**：再次打开[热门模型](https://huggingface.co/models?sort=trending)，核对首屏 30 张卡片的链接和页面自带的模型编号。接着抽查标为公开的第 11、22、27 项，只看模型说明和关系树。没有访问标注受限的模型或下载模型文件。
- **结果**：[Strata](https://huggingface.co/strata-engine/Qwen4-35B-A3B-Strata) 和 [FP8](https://huggingface.co/Qwen/Qwen4-35B-A3B-FP8) 的关系树均标为 Quantized，页面数据都有对应的 `base_model:quantized` 关系。Strata 名字里没有 GGUF。[Looped](https://huggingface.co/sliderforthewin/Looped-Qwen4-35B-A3B) 的硬件区显示 Quantized MLX，关系树却是 Adapter，页面数据也是 `base_model:adapter`。三者指向同一基座 Qwen/Qwen4-35B-A3B。
- **边界**：只看名字会漏掉量化版，在整页搜索量化字样又可能把适配器误作量化版本。关系和基座需要一起核对。网页上的模型关系不代表已经独立验证过权重。

## 2026-12-12 只读试跑热门模型关系核对

- **怎么试的**：`./news models` 读取榜单首页和前三名的公开说明页，对照模型编号、原始地址、关系树和模型标签。只读取选中名次的说明，不沿基座链接继续请求，不访问模型文件。
- **结果**：12:21:02 UTC 的榜单前三项与先前逐个核对的一致，Qwen 原模型与两个明确标为量化的版本归到 1 组。试跑前后采集库校验值一致。另回放第 11、22、27 名的已读页面，两个量化版本归在同一个基座下，适配器单列。
- **边界**：在首页副本中逐一选中标为受限的 6 项，均在请求详情前停止。模拟更改关系文字、基座提示和标签，不再归到原组。试跑不代表已经判断原模型归属或完成筛选，未并入官网日报。

## 2026-12-12 逐项核对周刊工具栏能补到哪些项目

- **范围**：[科技爱好者周刊第 423 期](https://github.com/ruanyf/weekly/blob/master/docs/issue-423.md)工具栏共有 13 项。只核对直接指向 GitHub 的 12 项，逐个打开公开仓库和 README，没有安装工具或执行其中的指令。
- **结果**：6 个有明确的相关功能。除上次抽查的 MoCast 和 Voxril，[meta](https://github.com/gitkb/meta/blob/main/README.md) 有 MCP 服务和编程 agent 技能，[Weavon](https://github.com/weavon/weavon/blob/main/README.md) 有 MCP 服务，[netwatch](https://github.com/matthart1983/netwatch/blob/main/README.md) 有默认关闭的实验性大模型解读，[Noda](https://github.com/woodti/noda/blob/main/README.md) 能用技能生成和修改图。另一个 [dfdu](https://github.com/jordond/dfdu/blob/main/README.md) 提到 AI 助手仅用来指导安装，没有据此计入。
- **交叉核对**：按全名比对当天日榜 15 个仓库和新仓库搜索前两页 20 个仓库，再对照公开页面给出的仓库编号，12 项均未命中。6 个候选中，5 个创建于查询的 7 天窗口之前。Noda 创建于 2026-12-06（UTC），本次查到 91 星，未超过 100 星。
- **边界**：即使按这次的创建时间和星数查全新仓库，这 6 个也不会入选。只查了当天榜单和部分搜索结果，不能断言它们以前没上过榜。未核实 star 真实性，未增删信源。

## 2026-12-12 对照月刊 AI 栏与单日榜单

- **怎么试的**：取 [HelloGitHub 第 128 期](https://hellogithub.com/en/periodical/volume/128)的 AI 栏。逐项打开仓库和 README，按仓库全名和编号与当天 15 个日榜项目、搜索前两页 20 个项目比对。
- **结果**：[agent-desktop](https://github.com/vercel-labs/agent-desktop/blob/main/README.md)让 agent 操作桌面应用，[DS-Bot](https://github.com/Fei-Craft/DS-Bot/blob/main/README.md)支持多机器人协作，[powercontext](https://github.com/oceanbase/powercontext/blob/master/README.md)支持多个 agent 共享上下文。三者均符合范围，本次比对没有重合。观察时都超过 100 星，但创建日均早于搜索所用的 7 天窗口。
- **社区线索**：[TogoBot 的讨论](https://www.v2ex.com/t/1263879)中，第 1 楼确实链接到 DS-Bot。主帖介绍另一个产品，不能据此给 DS-Bot 计入主帖热度。没能核实星标账号真实性和更早的上榜情况，不能认定这些项目从未被主力入口发现。

## 2026-12-12 用月刊 Skills 栏对照技能榜

- **试跑**：读取 [HelloGitHub 第 128 期](https://hellogithub.com/en/periodical/volume/128)的 Skills 栏，6 个仓库和 README 均能打开，涵盖游戏开发、照片位置分析、图标、网页开发、互动教材和视频制作。未安装或运行。仓库都早于 7 天搜索窗口，按全名和编号比对当天 GitHub 日榜及搜索前两页均未命中。
- **对照**：当天打开的 [Trending](https://www.skills.sh/trending) 一份初始页面有 172 个同时标出名称与来源的详情链接。其中 [modern-web-guidance](https://www.skills.sh/googlechrome/modern-web-guidance/modern-web-guidance) 的详情给出小写仓库地址，GitHub 公共仓库编号与月刊指向的 [GoogleChrome/modern-web-guidance](https://github.com/GoogleChrome/modern-web-guidance) 一致。
- **限制**：只比较这份页面直接可见的条目，没核实折叠和滚动加载部分是否还有交集。星标与安装量真实性没能核实。

## 2026-12-12 对照博客首页与文章页的署名

- **怎么试的**：读取 [Hugging Face 博客](https://huggingface.co/blog)主列表的网页数据，逐一核对可见文章链接。14 项中，5 项列出完整个人署名且 `isHf` 全为真，3 项列出个人署名但标记不全相同，另 6 项只有机构。没有把社区推荐算入主列表。
- **文章页**：[Swarms](https://huggingface.co/blog/training-swarms-part-2)、[Phonon](https://huggingface.co/blog/phonon-15-languages) 和 [评估报告](https://huggingface.co/blog/evaleval-eu-ai-office) 分别有 2、5、4 位作者。首页和文章页的个人标识、顺序及标记相符。[NVIDIA 那篇](https://huggingface.co/blog/nvidia/open-data-behind-nemotron-models)首页只列 1 个机构，文章页有 7 位作者，不能按首页头像数统计作者。
- **先前未核实的两位作者**：Phonon 署名里未显示机构的 [Eric Bezzam](https://huggingface.co/bezzam) 和 [Eustache Le Bihan](https://huggingface.co/eustlb)，个人主页的 Organizations 都有 Hugging Face，文章网页数据的 `isHf` 也均为真。这可以佐证作者与平台有关，没能核实该字段是否代表机构正式发稿。继续把联合署名与归属不明的稿件分开。

## 2026-12-12 只读试跑博客署名核对

- **实跑**：`./news hf-blog` 只请求英文博客首页。14 张主列表卡片的标题、链接和日期均与页面数据匹配，页面另列的 20 篇社区推荐未计入。按作者标记分为 5 篇全部带 HF 标记、3 篇混合署名、6 篇只列机构。对照本次先后读取的两份首页，链接顺序与分类一致。
- **限制**：首页显示的个人头像会折叠。只在可见账号与作者列表一致、作者总数对得上、每位作者的标记都明确时才给出比例。模拟署名不一致、人数不符和标记缺失，均提示未核实。实际未逐篇核实首页所有文章的机构归属。命令不额外请求作者主页，不写入采集库，不进入日报。

## 2026-12-13 复查 Trendshift 历史榜时访问受限

- **结果**：公开网页工具显示历史榜仍给 obra/superpowers 标了 120 次，详情页没能打开。用普通请求读取历史榜返回 HTTP 403，已停止访问该站。没能核实最新的图表点数和前次计数差异的原因，不能把没有读到的结果算作下榜。

## 2026-12-13 GitHub 日榜和新建仓库搜索接入统一采集

- 2026-12-14 02:44 至 02:45 UTC，在独立副本运行 `./news gather --channel github --github-pages 2`。读[日榜](https://github.com/trending)一次，再按顺序读两页公开仓库搜索。日榜 12 个仓库，搜索 447 个结果里读到前 20 个。两处的仓库编号没有交集。
- 对照页面逐项核对仓库编号、顺序和总星数。日榜 12 条都有可见简介，搜索 19 条有简介，缺简介的留空。只把榜上标明的当天新增记入日榜。副本中上一份搜索快照在 12 月 12 日，缺前一天的记录，20 个仓库都未计算日增量。
- 同日重跑未联网，未重复入库，旧快照原有字段逐行不变。采到的是筛选候选，未访问此前受限的点星账号列表，没能核实星数真实性。

## 2026-12-13 Hugging Face 博客接入统一采集

- 2026-12-14 02:50 UTC，`./news gather --channel hf-blog` 读取一次[英文首页](https://huggingface.co/blog)，14 篇主列表的地址、标题和日期与同页数据逐项一致，未计入 20 篇社区推荐。没有请求作者主页和文章正文。
- 保留署名依据。5 篇作者全部带 HF 标记，3 篇混合署名，6 篇只列机构。未把主列表整体标为 Hugging Face 发布。离线验证署名缺失、联合署名和外部署名不会标成作者全部带 HF 标记，更新日志标志和版本说明路径均能排除。

## 2026-12-13 统一采集可选的热门模型样本

- 2026-12-14 02:53 UTC，用 `./news gather --channel models` 读取[热门模型榜](https://huggingface.co/models?sort=trending)和前三项公开模型页。三张卡片的名称、地址和公开标记都与对应详情一致，未下载模型文件。
- 榜首为 Qwen/Qwen4-35B-A3B，后两项分别来自 ISTA-DASLab 和 unsloth。两者的可见关系树、量化标记、基座标签均对应榜首，分别保存其原链接和共同基座。没有验证模型权重。离线模拟榜单条目标为受限，在读取任何模型详情前即停止，原有结果不变。

## 2026-12-13 核对社区主帖补到的公开项目

- 2026-12-14 03:27 UTC，在采集副本分别运行 `gather --channel github --check-repo`，每次只读指定项目首页。两个仓库都不在本次日榜 12 项和搜索前 20 项中，入口来自已采集的 V2EX 主帖。另打开两篇主帖原文，标题和主帖正文中的仓库地址都与已收线索相符。
- [Skill Reader 主帖](https://www.v2ex.com/t/1264438)所列[仓库](https://github.com/glennhuu/skill-reader)编号为 1486848650。README 介绍的是将技能文件转换成流程图并核对上下文开销等功能。[Pigeon 主帖](https://www.v2ex.com/t/1264443)所列[仓库](https://github.com/mars-base/pigeon)编号为 1479040265，README 说明邮件客户端提供 MCP 工具。只核对用途和归属，没能核实运行效果或星数真伪。
- 只有本地主帖直接列出同名仓库首页才允许核对。程序要求项目公开、未标为派生仓库，页面规范地址、全名、编号、简介及分享说明相符。无请求时不打开讨论外链。离线模拟传入其他网站、只有 issue、指向不同仓库或简介不一致时均不能通过。

## 待定

- **热门模型的关系不明确时**：可按名字猜基座，或只在关系树与页面数据都确认量化且指向同一个基座时归组，其他标为待核对。建议选后者。同一基座还可能有适配器，硬件区出现量化字样不足以确认关系。

- 新建仓库搜索可以按页累计，也可按仓库 ID 去重后对照总数和页间排序。建议保留各页观察时间和 ID，出现重复、跳页或总数变化时标为可能不完整。不要把漏查的仓库当作从零星开始计算涨幅。

- 讨论里的仓库旧名可直接作为不同项目，或在核实公开跳转或稳定仓库 ID 后合并。建议核实后合并，保留原帖链接和各自分数。只靠相似名称合并容易把不同项目混在一起。

- 日榜快照可保持单独调用，也可在本机调度时每天附带调用一次。建议单独存原始候选，确认筛选口径和仓库核实办法后再决定哪些内容放到日报。榜单的观察日由本地记录确定，不能当作仓库发布日期。

- 博客入口可按原范围只收 Hugging Face 自己的发布，也可将外部团队署名的文章一起收。建议先维持原范围，遇到署名不清的保留待核对，避免把外部团队的发布归给平台。已核实单段路径也有外部作者，建议从文章署名区核对团队，联合署名单列。

- 月刊可以按页面日期或期号去重。建议按期号识别新一期，再按仓库核对补漏。同一个页面有不同的日期显示，按日期可能重复。

- 搜索快照可只存首页，也可以逐页取全并检查是否有缺页。建议按页核对唯一仓库数，记录页面提供的精确 star 数。没有精确值或缺少前一天记录时将增量留空，避免把首次看到的总量当成当天新增。

- 无法抽查点 star 的账号时，可以把项目留作待核实，或直接排除。建议保留待核实状态，另找已采集的独立社区讨论供复核。仓库首页可读，用户列表打不开不足以判断项目质量。
