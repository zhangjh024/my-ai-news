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

## 待定

- 新建仓库搜索可以按页累计，也可按仓库 ID 去重后对照总数和页间排序。建议保留各页观察时间和 ID，出现重复、跳页或总数变化时标为可能不完整。不要把漏查的仓库当作从零星开始计算涨幅。

- 讨论里的仓库旧名可直接作为不同项目，或在核实公开跳转或稳定仓库 ID 后合并。建议核实后合并，保留原帖链接和各自分数。只靠相似名称合并容易把不同项目混在一起。

- 日榜快照可保持单独调用，也可在本机调度时每天附带调用一次。建议单独存原始候选，确认筛选口径和仓库核实办法后再决定哪些内容放到日报。榜单的观察日由本地记录确定，不能当作仓库发布日期。

- 博客入口可按原范围只收 Hugging Face 自己的发布，也可将外部团队署名的文章一起收。建议先维持原范围，遇到署名不清的保留待核对，避免把外部团队的发布归给平台。仅凭链接路径能否区分所有稿件还没能核实。

- 月刊可以按页面日期或期号去重。建议按期号识别新一期，再按仓库核对补漏。同一个页面有不同的日期显示，按日期可能重复。

- 搜索快照可只存首页，也可以逐页取全并检查是否有缺页。建议按页核对唯一仓库数，记录页面提供的精确 star 数。没有精确值或缺少前一天记录时将增量留空，避免把首次看到的总量当成当天新增。

- 无法抽查点 star 的账号时，可以把项目留作待核实，或直接排除。建议保留待核实状态，另找已采集的独立社区讨论供复核。仓库首页可读，用户列表打不开不足以判断项目质量。
