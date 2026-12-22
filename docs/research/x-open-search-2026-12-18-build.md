# X 开放式搜索试跑：Grok Build

2026-12-18 · my-ai-news · 和 Grok Bot 的对比见 [x-open-search-2026-12-18.md](x-open-search-2026-12-18.md)

## 怎么跑的

- **任务**：不限作者、不限关键词，让 Grok 自己找 2026-12-09 00:00 到 12-11 12:25 UTC 之间 X 上最值得关注的 AI 帖子，最多 30 条。提示词和 Bot 那边一字不差，只有任务编号不同。原文见对比文件附录。
- **命令**：本机 Grok Build CLI 1.0.112，用 `grok --prompt-file` 不开界面运行。指定模型 grok-4.7，用量记录里显示为 grok-4.7-build。权限 `--permission-mode auto`，禁用网页搜索、本地命令、文件读写和 MCP，最多 10 轮，在空的临时目录里运行，保存事件流。没有走 `./news gather`，因为日常命令只接受按账号的搜索和按 ID 读帖。
- **时间**：2026-12-18 07:52:51 开始（美东时间，12:52:51 UTC），412.1 秒后在 07:59:43 结束，退出码 0。Bot 的任务 08:02:43 才发出，两边没有同时运行。
- **用量**：`grok usage` 记录 379,904 token。其中输入 346,387（命中缓存 259,840），输出 33,517，推理 26,739，模型调用 2 次。费用字段 `costUsdTicks` 是 17,284,880,000，按 xAI 接口的惯例 1 tick 等于 10⁻¹⁰ 美元，约合 1.73 美元。这个换算单位没有在本机文档里核实。
- **原始文件**：`~/.local/share/my-ai-news/trials/x-open-search-2026-12-18/build/`，有提示词、事件流、会话编号和起止时间。核对脚本是同目录的 `analyze.py`。

## 它是怎么找的

- 一共 23 次 X 搜索：关键词搜索 22 次，语义搜索 1 次。Latest 和 Top 各 11 次，每次取 3 到 10 条。另外按 ID 读帖 3 次。
- 时间条件全部写成 `since_time`、`until_time`（Unix 秒），精确到截止那一秒。没有用按天的 `since:`/`until:`，所以不受之前发现的约 5 小时偏移影响。
- 22 次关键词搜索里有 17 次自己加了最低赞数 `min_faves`，从 20 到 3000 不等。提示词没有禁止赞数条件。返回的 30 条都在 1000 赞以上。
- 前半程按方向铺开：编程 agent、模型公司发布、MCP 和 skill、agent 框架、3000 赞以上的泛 AI 热帖、开源发布、官方账号组。后半程顺着线索追：ChatGPT dot、Persistent 推理档、TRACE Act、NeurIPS 最佳论文、Nemotron。
- 有两处用了过时的账号名：`from:xai`（现在是 @SpaceXSI）和 `from:cursor_ai`（现在是 @build）。
- 它自报的 23 条搜索和工具记录逐条一致。另外调用过一次 update_goal 和一次 ask_user_question。后者在无人值守模式下没人回答，没有影响结果。

## 结果

| # | 作者 | 名单内 | 赞（Grok 读数） | 发帖 UTC | Grok 写的事件 | 核对 | 判断 |
|---|---|---|---:|---|---|---|---|
| 1 | [@abwilf](https://x.com/abwilf/status/2130472616339316942) | 否 | 1629 | 12-09 01:20 | Alex Wilf 发布 Literati，一个边写边编译的 LaTeX IDE，并通过 MCP 让 agent 只能从 4 亿多篇已核验论文里添加参考文献。 | 浏览器打开核实 | 收 |
| 2 | [@SakanaAILabs](https://x.com/SakanaAILabs/status/2130530540944289939) | 否 | 1047 | 12-09 05:10 | Sakana AI 开源 AutoSim，让 agent 从数据搜索出可执行的模拟器代码，并附带 skills 和交互查看器。 | 浏览器打开核实 | 收 |
| 3 | [@amananimates](https://x.com/amananimates/status/2130557239794794876) | 否 | 6212 | 12-09 06:56 | Aman Singh 开源 ai-studio-skill，让 Claude 把 Nano Banana 3 生成的视觉稿变成可运行网站。 | 浏览器打开核实 | 收 |
| 4 | [@JeanRemiKing](https://x.com/JeanRemiKing/status/2130621090518974743) | 否 | 11536 | 12-09 11:10 | Meta FAIR 负责人发布 Universal Brain Model，用超过 10 万小时的多种脑信号训练，并开放演示、论文、代码和权重。 | 浏览器打开核实 | 收 |
| 5 | [@OpenAI](https://x.com/OpenAI/status/2130698932653363576) | 是 | 7585 | 12-09 16:19 | OpenAI 公开与马自达的研究：Codex 中的 Astra 使用工程师现有工具设计并仿真零件，以降低风阻、提高碰撞吸能。 | 与名单复查存档原文一致 | 收 |
| 6 | [@ThomasOrTK](https://x.com/ThomasOrTK/status/2130699146684412313) | 否 | 1067 | 12-09 16:20 | Google Cloud CEO 宣布扩大企业使用 Gemini agent，可跨网页、移动端、CLI 和 Workspace 执行多步任务，并预告 minis；平台可路由 Gemini 4 与 Claude，OpenAI 模型次周开始接入。 | 浏览器打开核实 | 收 |
| 7 | [@GoogleDeepMind](https://x.com/GoogleDeepMind/status/2130701692882534741) | 是 | 1993 | 12-09 16:30 | Google DeepMind 宣布 Nano Banana 3 经 Gemini API 或 Flow 可返回分层 SVG，文字和图形可在原文件里改。 | 与名单复查存档原文一致 | 次要：12-08 发布时已有这项功能 |
| 8 | [@ideogram_ai](https://x.com/ideogram_ai/status/2130708995627507861) | 否 | 7558 | 12-09 16:59 | Ideogram 发布开源图像模型 Ideogram 4.6 Dev，一个 9B 扩散模型，开放完整权重并允许微调后放进产品。 | 浏览器打开核实 | 收 |
| 9 | [@sidroopdaska](https://x.com/sidroopdaska/status/2130709313023095209) | 否 | 2290 | 12-09 17:01 | Familiar 发布 27B 全双工语音模型 Familiar-1，称对话能力对齐 GPT-Live，响应延迟更低，由 3 名研究者用 2 个月做成。 | 浏览器打开核实 | 收 |
| 10 | [@claudeai](https://x.com/claudeai/status/2130738235211129256) | 是 | 26402 | 12-09 18:55 | Claude 上线 Explore，用于发现他人分享的 artifact 并做成自己的版本，团队版和企业版有独立页面，网页和桌面端进入测试。 | 与名单复查存档原文一致 | 收 |
| 11 | [@OpenAI](https://x.com/OpenAI/status/2130769873542205743) | 是 | 27018 | 12-09 21:01 | OpenAI 发布技术报告，量化一次典型 ChatGPT 或 Codex 查询消耗的电力、水和温室气体。 | 与名单复查存档原文一致 | 收 |
| 12 | [@Conner_Brown](https://x.com/Conner_Brown/status/2130777672460505514) | 否 | 4800 | 12-09 21:32 | Conner Brown 贴出文件并写道，一项要求开源权重模型做身份核验的两党法案已在国会公开。 | 浏览器打开核实 | 收 |
| 13 | [@AnthropicAI](https://x.com/AnthropicAI/status/2130790798488994004) | 是 | 4429 | 12-09 22:24 | Anthropic 发布对齐研究，给出预训练数据会助长模型失对齐的证据，并建议开发者滤掉高风险数据。 | 与名单复查存档原文一致 | 收 |
| 14 | [@Google](https://x.com/Google/status/2130825738446078054) | 否 | 1399 | 12-10 00:43 | Google 开启试点，让 AI Ultra 个人订阅者在 OpenCode、OpenClaw、Hermes、Amp、Vercel fx 等第三方编程 agent 中使用一份独立的 Gemini 月度额度。 | 浏览器打开核实 | 收 |
| 15 | [@superalesha](https://x.com/superalesha/status/2130956967006908910) | 否 | 17377 | 12-10 09:25 | Alexey Fateev 称美国众议院正在推进 TRACE Act 和 SAFE AI Act，涉及开源权重的身份核验、发布限制和高额罚款。 | 浏览器打开核实 | 收 |
| 16 | [@Alibaba_Qwen](https://x.com/Alibaba_Qwen/status/2130971078004724007) | 是 | 9737 | 12-10 10:21 | 通义发布 Qwen-SVG，用代码统一表示图像、视频和音频，并公开主页、论文和 GitHub。 | 与名单复查存档原文一致 | 收 |
| 17 | [@TIME](https://x.com/TIME/status/2131006656469475441) | 否 | 16895 | 12-10 12:42 | 《时代》封面宣布 Anthropic CEO Dario Amodei 为 2026 年度人物。 | 关键词实验里出现过 | 次要：媒体荣誉 |
| 18 | [@GoogleDeepMind](https://x.com/GoogleDeepMind/status/2131026645905551768) | 是 | 6444 | 12-10 14:01 | DeepMind 发布 AlphaFold Kinome，预测激酶如何向蛋白位点传递细胞信号，并称之为走向虚拟细胞的一步。 | 与名单复查存档原文一致 | 收 |
| 19 | [@JeffSchmeff](https://x.com/JeffSchmeff/status/2131039387773440484) | 否 | 14661 | 12-10 14:52 | 前 Google 翻译高级工程师 Jeff Klingner 宣布辞职，理由是 Google 打破不开发自主武器 AI 的承诺，且前沿实验室推进速度过快。 | 浏览器打开核实 | 次要：行业讨论 |
| 20 | [@demishassabis](https://x.com/demishassabis/status/2131052223035810213) | 是 | 5826 | 12-10 15:43 | Demis Hassabis 宣布 AlphaFold Kinome 的 1.5 亿条以上预测免费开放。 | 与名单复查存档原文一致 | 收 |
| 21 | [@berman66](https://x.com/berman66/status/2131057861023195532) | 否 | 1064 | 12-10 16:06 | Runlayer CEO Andy Berman 宣布完成 ICONIQ 领投的 9000 万美元 B 轮，Satya Nadella 与 Mustafa Suleyman 参投，产品定位为企业 agent 的控制层。 | 浏览器打开核实 | 次要：融资 |
| 22 | [@claudeai](https://x.com/claudeai/status/2131062331207569431) | 是 | 7500 | 12-10 16:23 | Claude 上线统一更新日志，汇总 Claude 应用、Claude Code 和 Claude Platform 的变化，可按产品筛选或用 RSS 订阅。 | 与名单复查存档原文一致 | 不收：更新日志汇总页 |
| 23 | [@firecrawl](https://x.com/firecrawl/status/2131068698291020169) | 否 | 8458 | 12-10 16:49 | Firecrawl 发布可用于 ChatGPT 和 Claude 的求职插件，按简历匹配职位并查找招聘负责人。 | 浏览器打开核实 | 收 |
| 24 | [@GoogleDeepMind](https://x.com/GoogleDeepMind/status/2131074195765227562) | 是 | 2246 | 12-10 17:10 | DeepMind 发布语音转文字模型 Gemini Transcribe 1 和 Transcribe Live 1，面向语音 agent 与长录音。 | 与名单复查存档原文一致 | 收 |
| 25 | [@AnthropicAI](https://x.com/AnthropicAI/status/2131077830750732795) | 是 | 4506 | 12-10 17:25 | Anthropic 公布约 50 万人、180 个国家参与的 AI 意见征集结果，并公开 187098 份获得授权的文字记录。 | 与名单复查存档原文一致 | 收 |
| 26 | [@OpenAI](https://x.com/OpenAI/status/2131102053875544569) | 是 | 6245 | 12-10 19:01 | OpenAI 在 ChatGPT 推出 dot，官方称它几乎能帮忙处理各种事情。 | 与名单复查存档原文一致；写成"推出"不准，dot 9 月已发布 | 次要：9 月已发布，这条是宣传 |
| 27 | [@OpenAI](https://x.com/OpenAI/status/2131129311134650805) | 是 | 9249 | 12-10 20:49 | OpenAI 展示 GPT-6.2 Astra 可在数小时内把冷冻电镜原始图像做成蛋白质三维结构，并与 Ligo Biosciences 发布 CryoAnalysisBench。 | 与名单复查存档原文一致 | 收 |
| 28 | [@raulvk](https://x.com/raulvk/status/2131147509338632587) | 否 | 1231 | 12-10 22:02 | raulk 公开 Agentic Engineering Language（AEL），可用 agent 生成描述并用 ael serve 打开工作台，先支持 Rust、TypeScript 和 C。 | 浏览器打开核实 | 收 |
| 29 | [@AnthropicAI](https://x.com/AnthropicAI/status/2131186019987063040) | 是 | 5123 | 12-11 00:35 | Anthropic 更新 2026 年 8 月风险报告，称最新内部模型改变了他们对自动化 AI 研究和失对齐两项风险的评估。 | 与名单复查存档原文一致 | 收 |
| 30 | [@testingcatalog](https://x.com/testingcatalog/status/2131336728124244229) | 否 | 1324 | 12-11 10:34 | TestingCatalog 称最新 ChatGPT 构建出现 Persistent 推理档，模型会持续做到结果就绪并继续监视，同时推测这与 GPT-6.3 Astra 有关。 | 浏览器打开核实 | 线索：传闻，当天晚些时候发布会证实 |

## 核对

- **时间和作者**：按帖子编号换算发帖时间，30 条全部在时间窗内。报的发帖时间和编号一致，作者和链接一致，没有重复。
- **名单内 14 条**：和 12-14 名单复查存下的原文逐条对照，描述都对。
- **名单外 16 条**：《时代》那条在 12-14 的关键词实验里出现过。其余 15 条用内置浏览器、不登录逐条打开，帖子都在，作者和正文开头与描述一致。
- **没核实的**：名单外 16 条的赞数。不登录看不到赞数，表里是 Grok 的读数。
- **描述不准 1 条**：第 26 条原帖只是介绍 dot，Grok 写成了"推出"。dot 在 2026-09-29 已经发布。
- **赞数比对**：名单内 14 条和 12-14 的读数比，是当时的 1.00 到 1.02 倍，和几天来的自然增长相符。
- **结论**：没有虚假或无效的条目，有 1 条描述不准。

## 归并和判断

- 30 条归成 28 件事。开源权重法案（第 12、15 条）和 AlphaFold Kinome（第 18、20 条）各有两条。
- 值得收录 21 件。另有次要 5 件，传闻线索 1 件，不收 1 件：
  - 次要：《时代》年度人物、Google 工程师辞职、Runlayer 融资、ChatGPT dot、Nano Banana 3 分层 SVG。dot 在 2026-09-29 就已发布，这条是宣传。分层 SVG 在 12-08 发布 Nano Banana 3 时已经写明。这两条起初判为收，和其他渠道对照后改判；
  - 传闻线索：ChatGPT Persistent 推理档，当天 19:00 UTC 的 GPT-6.3 Astra 发布证实了它；
  - 不收：Claude 更新日志汇总页，项目不收更新日志。
- 判断标准：属于 AGENTS.md 的 AI 范围，并且是这段时间里新的发布、开源、研究、政策，或引起大量讨论的行业事件。窗口之前已经发布、这次只是宣传的，算次要。

## 和其他渠道对照

对照 12-08 到 12-12 官网、HN、媒体、公众号、GitHub 和论文渠道已有的记录：

- 其他渠道已经收到的：Gemini agent 企业版、Gemini 接入第三方编程 agent、开源权重法案、Google 工程师辞职、马自达研究、预训练数据与失对齐，以及名单内的 Qwen-SVG、AlphaFold Kinome、用水用电报告、语音转写、AI 意见征集、风险报告更新、冷冻电镜。官网还在窗口前收到了 dot 的发布（9 月）和 Nano Banana 3 的发布（12-08，已写明分层 SVG）。
- 只有这次 X 搜索找到的：Literati、Sakana AutoSim、ai-studio-skill、Ideogram 4.6 Dev、Familiar-1、Firecrawl 求职插件、AEL、Runlayer 融资、《时代》年度人物、Claude Explore、Persistent 爆料。Claude Explore 只出现在 Claude 的更新日志里，项目不收更新日志。Universal Brain Model 的仓库 12-14 才在 GitHub 和 HN 出现，当时被判为略过。

## 新发现的账号

名单外作者里，下面 7 个发的是一手或高质量 AI 消息，可以作为加入 [X 清单](../sources/x/x.md)的候选。要不要加由你定。

| 账号 | 是谁 | 建议级别 |
|---|---|---|
| @SakanaAILabs | Sakana AI 官方 | 一级 |
| @ideogram_ai | Ideogram 官方 | 一级 |
| @Google | Google 主账号，名单里目前只有 Google AI、DeepMind、Gemini 应用和 Labs | 一级 |
| @firecrawl | Firecrawl 官方，AI 抓取工具 | 一级 |
| @ThomasOrTK | Thomas Kurian，Google Cloud CEO | 二级 |
| @JeanRemiKing | Jean-Rémi King，发布 Universal Brain Model 的 Meta 研究员 | 二级 |
| @testingcatalog | AI 爆料和新功能追踪，这次的 Persistent 爆料准确 | 三级，传闻多 |

其余名单外作者是一次性发布的独立开发者（@abwilf、@amananimates、@sidroopdaska、@raulvk）、公司 CEO 的融资帖（@berman66）、转述政策消息的评论者（@Conner_Brown、@superalesha）、非 AI 专门媒体（@TIME）和个人（@JeffSchmeff）。
