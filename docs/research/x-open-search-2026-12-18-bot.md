# X 开放式搜索试跑：Grok Bot

2026-12-18 · my-ai-news · 和 Grok Build 的对比见 [x-open-search-2026-12-18.md](x-open-search-2026-12-18.md)

## 怎么跑的

- **任务**：和 Build 用同一份提示词，只有任务编号不同。原文见对比文件附录。
- **入口**：本机 Grok Bot 桌面应用 1.13.1 的专用单人对话 my-ai-news X。发送用的是 `scripts/grok-bot.swift` 的副本。副本只调大了查找输入框、按钮和回复时的搜索深度，放在试验目录里，仓库里的脚本没改。没有走 `./news gather`，原因和 Build 相同。
- **发送**：脚本两次都没能发出，见下一节。消息在 08:02:43 发出（美东时间，13:02:43 UTC），不是脚本发的。脚本按下发送后，草稿一直留在输入框里，后来是在界面上手动发出的。
- **时间**：下面的时间取自 Grok Bot 本机缓存。08:02:43 发出。08:02:56、08:07:33、08:17:33 和 08:21:45 各回了一条进度消息。08:23:41 返回最终 JSON。从发出到收到共 20 分 58 秒。Build 07:59:43 已经结束，两边没有同时运行。
- **用量**：Bot 不显示单次任务的 token 和费用。这次前后都没读额度面板，所以没有用量数据。
- **对话里的旧内容**：专用对话里已有之前的任务。紧挨着的是上午 07:17 另一轮 48 小时对照的任务，见 [grok-x-discovery-2026-12-18.md](grok-x-discovery-2026-12-18.md)。提示词要求不依赖历史对话。它这次搜过一次 GPT-6.3，这个名字在上一轮的回复里出现过，也可能是这次搜索中看到的线索。返回的 30 条都在时间窗内。
- **原始文件**：`~/.local/share/my-ai-news/trials/x-open-search-2026-12-18/bot/`。里面有提示词、回复 JSON（`reply.txt`）、完整回复（`reply-message.txt`）、时间线（`timeline.json`）和两次失败的日志。核对脚本是上一级目录的 `analyze.py`。

## 发送和读取遇到的问题

Grok Bot 1.13.1 改了界面结构，`scripts/grok-bot.swift` 的发送和读取都失效了。下面三处都是用辅助功能接口只读查到的：

- **输入框**：输入框有内容后，在辅助功能树里的位置变深，原脚本只查 7 层，找不到。第一次运行时写入了提示词，自检失败后 2.9 秒退出，输入框里留下了草稿。先只读确认草稿和本次提示词一字不差，再清掉。
- **发送按钮**：副本把查找深度调到 12 层后能找到按钮，按下的调用也返回成功，但应用没有发送。
- **识别回复**：
  - 回复所在行的标题只有"my-ai-news X 8:23:41"，不再带正文，按任务编号匹配不上。
  - 代码块只渲染屏幕上能看到的部分。辅助功能接口只读到 42 行，约 1450 个字符，全文有 14236 个字符。
  - 复制按钮的上层结构也变了。
  - 后台只读轮询了 60 次，约 3 小时，一次也没读到。
- **最后怎么读到的**：
  - Grok Bot 会把对话缓存在本机 `~/Library/Application Support/Grok Bot/sand-client-persistence/`。文件名是 base32 编码，解码后是 `sand.client.slice.account.<账号>.transcript.replicas.<对话编号>`。
  - 文件内容是 JSON，每条消息有类型、毫秒时间戳和正文。按任务编号找到回复，取出了完整 JSON。
  - 没有点复制按钮，也没有用剪贴板。
  - 这个缓存在回复后 35 分钟（08:58:43）才写入。格式没有公开说明，应用更新后可能会变。
  - 上午那一轮是把代码块滚动分 15 段读出来再拼接的。

这条路依赖 macOS 辅助功能权限和 Grok Bot 桌面应用。读缓存的办法还依赖它的内部文件格式。换 agent 不受影响，换平台或应用升级就可能失效。

12-19 已按这些问题修好脚本，做法见[决定记录](../decisions/x.md#2026-12-19-修好-grok-bot-1131-的桌面桥接)。

## 它是怎么找的

- 自报 43 次搜索，有一条重复。查询原文里既没有日期条件，也没有最低赞数。时间窗可能作为工具参数传了进去。Bot 不给工具记录，没法核对。
- 先按方向铺开，覆盖模型公司发布、编程 agent、开源、MCP 和 skill、agent 框架、提示词、论文、开源权重。
- 有 13 次是按账号分组用 `from:` 搜的，一共点了 63 个账号。这次找到的名单外官方账号 @ClaudeDevs、@opencode、@MicrosoftAI 和 @OfficialLoganK 都在这些分组里。也就是说，这几条不是靠关键词撞到的，而是它自己列了一份比 55 个账号更大的名单。
- 后半程顺着线索追：Claude Duet、Skills over MCP、GPT-6.3、Mythos 和风险报告、Lumo Code、开源权重法案、harness。
- 用了过时的 `from:xai`、`from:cursor_ai`，也用了改名后的 `from:build`。

## 结果

| # | 作者 | 名单内 | 赞（Grok 读数） | 发帖 UTC | Grok 写的事件 | 核对 | 判断 |
|---|---|---|---:|---|---|---|---|
| 1 | [@claudeai](https://x.com/claudeai/status/2131090969177334183) | 是 | 27520 | 12-10 18:17 | Claude 宣布主动式工作 Agent「Claude Duet」结束研究预览、正式推出，可检查邮箱、日历等已连接工具。 | 与名单复查存档原文一致 | 收 |
| 2 | [@ClaudeDevs](https://x.com/ClaudeDevs/status/2131092474659541373) | 否 | 4542 | 12-10 18:23 | Claude 开发者账号说明 Claude Duet 也能配合 Claude Code 使用，可以新建会话并给已有会话发消息。 | 浏览器打开核实 | 收 |
| 3 | [@OpenAI](https://x.com/OpenAI/status/2130769873542205743) | 是 | 27016 | 12-09 21:01 | OpenAI 发布技术报告，说明 ChatGPT 回答问题所用的能源、水和温室气体排放。 | 与名单复查存档原文一致 | 收 |
| 4 | [@claudeai](https://x.com/claudeai/status/2130738235211129256) | 是 | 26406 | 12-09 18:55 | Claude 推出 Explore 页面，可浏览他人分享的 artifacts 并制作自己的版本；Team 和 Enterprise 有专属页面，beta。 | 与名单复查存档原文一致 | 收 |
| 5 | [@AnthropicAI](https://x.com/AnthropicAI/status/2131186019987063040) | 是 | 5123 | 12-11 00:35 | Anthropic 发布对 2026 年 8 月风险报告的两项更新，涉及自动化 AI 研究和模型失准风险的评估变化。 | 与名单复查存档原文一致 | 收 |
| 6 | [@dummerspast39](https://x.com/dummerspast39/status/2131218656440812027) | 否 | 14724 | 12-11 02:44 | 该帖讨论 Anthropic 在风险报告中解除部分内容遮盖的故事，涉及 Claude Mythos Preview 与 Fable 5。 | 浏览器打开核实；转述的细节没有对照报告原文 | 收 |
| 7 | [@OfficialLoganK](https://x.com/OfficialLoganK/status/2130793015321215148) | 否 | 13039 | 12-09 22:33 | Google 的 Logan Kilpatrick 宣布，Google AI Ultra 订阅现可用于 Hermes、Amp、Omp、Pi、fx、Open Code 和 Open Claw。 | 浏览器打开核实 | 收 |
| 8 | [@opencode](https://x.com/opencode/status/2130794494970769689) | 否 | 5129 | 12-09 22:39 | OpenCode 宣布现在可以正式在 OpenCode 中使用 Google Ultra 计划，可用 Gemini Neon、Hydrogen、Carbon 和 Flash。 | 浏览器打开核实 | 收 |
| 9 | [@Alibaba_Qwen](https://x.com/Alibaba_Qwen/status/2130971078004724007) | 是 | 9737 | 12-10 10:21 | Qwen 发布 Qwen-SVG，用纯代码统一表达视觉、语言和音频生成。 | 与名单复查存档原文一致 | 收 |
| 10 | [@OpenAI](https://x.com/OpenAI/status/2131129311134650805) | 是 | 9249 | 12-10 20:49 | OpenAI 称 GPT-6.2 Astra 自己编写软件，在数小时内把原始冷冻电镜图像分析成蛋白质 3D 图谱，通常需要数周。 | 与名单复查存档原文一致 | 收 |
| 11 | [@ClementDelangue](https://x.com/ClementDelangue/status/2130982160744251476) | 是 | 9386 | 12-10 11:05 | Hugging Face CEO Clement Delangue 呼吁大家开始发声，强调保护开源 AI 的重要性。 | 与名单复查存档原文一致 | 收 |
| 12 | [@Layton_Gott](https://x.com/Layton_Gott/status/2131205792267137160) | 否 | 4679 | 12-11 01:53 | 该帖称美国议员在 8 天内提出两项提案，拟限制模型发布并要求登记，认为开放权重 AI 的未来受到威胁。 | 浏览器打开核实 | 收 |
| 13 | [@claudeai](https://x.com/claudeai/status/2131062331207569431) | 是 | 7500 | 12-10 16:23 | Claude 推出 changelog，集中查看 Claude 应用、Claude Code 和 Claude Platform 的更新。 | 与名单复查存档原文一致 | 不收：更新日志汇总页 |
| 14 | [@OpenAI](https://x.com/OpenAI/status/2130698932653363576) | 是 | 7582 | 12-09 16:19 | OpenAI 分享与 Mazda 的研究：AI Agent 帮助工程师探索更多汽车设计并追求此前难以达到的性能提升。 | 与名单复查存档原文一致 | 收 |
| 15 | [@GoogleDeepMind](https://x.com/GoogleDeepMind/status/2131026645905551768) | 是 | 6443 | 12-10 14:01 | Google DeepMind 发布新的 AlphaFold 相关成果，从预测 2 亿+蛋白质三维结构转向解析蛋白质之间如何相互作用。 | 与名单复查存档原文一致 | 收 |
| 16 | [@OpenAI](https://x.com/OpenAI/status/2131102053875544569) | 是 | 6245 | 12-10 19:01 | OpenAI 介绍 ChatGPT 中的「dot」，称它几乎可以帮你做任何事。 | 与名单复查存档原文一致 | 次要：9 月已发布，这条是宣传 |
| 17 | [@ClaudeDevs](https://x.com/ClaudeDevs/status/2130763921577726006) | 否 | 4095 | 12-09 20:38 | Claude 在 Messages API 和 Claude Managed Agents 上推出异步工具，Claude 不必等待工具返回即可继续工作。 | 浏览器打开核实 | 收 |
| 18 | [@AnthropicAI](https://x.com/AnthropicAI/status/2130790798488994004) | 是 | 4429 | 12-09 22:24 | Anthropic 对齐科学博客提出多条证据，说明预训练数据可能导致模型失准，并建议过滤高风险数据。 | 与名单复查存档原文一致 | 收 |
| 19 | [@GoogleDeepMind](https://x.com/GoogleDeepMind/status/2131074195765227562) | 是 | 2246 | 12-10 17:10 | Google DeepMind 发布两款新的语音转文字模型：Gemini Transcribe 1 和 Transcribe Live 1，面向语音 Agent 等场景。 | 与名单复查存档原文一致 | 收 |
| 20 | [@MicrosoftAI](https://x.com/MicrosoftAI/status/2131059553689280603) | 否 | 1936 | 12-10 16:12 | Microsoft AI 称 MAI Code 2.1 在 AA Coding Index 排名第 6，与 GPT 6.2 Astra 相当，单任务成本约为其十分之一。 | 浏览器打开核实 | 收 |
| 21 | [@GoogleDeepMind](https://x.com/GoogleDeepMind/status/2130701692882534741) | 是 | 1993 | 12-09 16:30 | Google DeepMind 说明 Nano Banana 3 在 Gemini API 或 Flow 中可输出分层 SVG 矢量文件，而非扁平图片。 | 与名单复查存档原文一致 | 次要：12-08 发布时已有这项功能 |
| 22 | [@build](https://x.com/build/status/2130758567326261450) | 是 | 1407 | 12-09 20:16 | Grok Build（原 Cursor）发布 2026 秋季开发者习惯报告，称开发者正从单线程提示转向同时指挥多个 Agent。 | 与名单复查存档原文一致 | 收 |
| 23 | [@opencode](https://x.com/opencode/status/2130716914465042700) | 否 | 3480 | 12-09 17:31 | OpenCode 宣布 DeepSeek Flash Ultra Fast 已在 OpenCode API 上线，并展示速度。 | 浏览器打开核实 | 次要：第三方平台上架 |
| 24 | [@ClaudeDevs](https://x.com/ClaudeDevs/status/2130723893526552608) | 否 | 3168 | 12-09 17:58 | Claude 扩展自托管 Claude Managed Agents 的 Agent 治理能力，加入风险检测。 | 浏览器打开核实 | 收 |
| 25 | [@ClaudeDevs](https://x.com/ClaudeDevs/status/2130819221160431840) | 否 | 1299 | 12-10 00:17 | Claude Managed Agents 的 Auto mode 会在内置工具和 MCP 工具调用执行前进行审查，无需逐个手动批准。 | 浏览器打开核实；描述漏了当天新增的自定义工具支持 | 收 |
| 26 | [@perplexity_ai](https://x.com/perplexity_ai/status/2130710782535249963) | 是 | 439 | 12-09 17:06 | Perplexity 为 Teammates 推出 multiplayer：多个 Teammates 可在同一聊天中协作、共享上下文并交接任务。 | 与名单复查存档原文一致 | 收 |
| 27 | [@iamhenryyuan](https://x.com/iamhenryyuan/status/2131041843051655523) | 否 | 519 | 12-10 15:02 | 发布 Manina CLI：用自有 phone-use 模型 Manina-4B-Lite 从电脑控制一部或多部真实手机，称无需越狱或开发者模式。 | 浏览器打开核实 | 收 |
| 28 | [@MistralAI](https://x.com/MistralAI/status/2130939077767712911) | 是 | 408 | 12-10 08:14 | Mistral 介绍多模态嵌入模型 Mistral Multimodal Embed（Clipstral），用于视觉搜索，并展示零售和时尚场景。 | 与名单复查存档原文一致 | 次要：案例宣传，帖子没说是新发布 |
| 29 | [@simonw](https://x.com/simonw/status/2131033941788524745) | 是 | 570 | 12-10 14:30 | Simon Willison 以一个例子说明 Agent 透明度的重要性：Agent 需要主动让用户看见自己正在做什么。 | 与名单复查存档原文一致 | 次要：观点 |
| 30 | [@GeminiApp](https://x.com/GeminiApp/status/2131049150938845451) | 是 | 3841 | 12-10 15:31 | Gemini 应用宣布免手操作的 Gemini 进入眼镜，与 Gentle Monster、Warby Parker 合作的智能眼镜。 | 与名单复查存档原文一致 | 收 |

## 核对

- **时间和作者**：按帖子编号换算发帖时间，30 条都在时间窗内。报的发帖时间和编号一致，作者和链接一致，没有重复。
- **名单内 19 条**：和 12-14 名单复查存下的原文逐条对照，描述都对。
- **名单外 11 条**：用内置浏览器、不登录逐条打开，帖子都在，作者和正文开头都和描述一致。其中第 7、25 条在 12-14 的关键词实验里也出现过。
- **描述不准 1 条**：第 25 条原帖讲的是当天新增的自定义工具支持，Grok 只写了 auto mode 原有的功能。
- **赞数**：名单内 19 条和 12-14 Build 的读数比，是当时的 1.00 到 1.17 倍，和几天来的自然增长相符。名单外的帖子不登录看不到赞数，没核实。
- **结论**：没有虚假或无效的条目，有 1 条描述漏了重点。

## 归并和判断

- 30 条归成 26 件事。有四件各有两条：
  - Claude Duet：第 1、2 条；
  - 风险报告更新：第 5、6 条；
  - Google AI Ultra 可用于第三方编程 agent：第 7、8 条；
  - 开源权重法案：第 11、12 条。第 11 条 Clement Delangue 的呼吁没有点名法案，按发帖时间和内容归到这件事。
- 值得收录 20 件。另有次要 5 件、不收 1 件：
  - 次要：OpenCode API 上架 DeepSeek Flash Ultra Fast、Mistral Clipstral 的案例宣传、Simon Willison 谈 agent 透明度、ChatGPT dot、Nano Banana 3 分层 SVG。dot 在 2026-09-29 就已发布，这条是宣传。分层 SVG 在 12-08 发布 Nano Banana 3 时已经写明；
  - 不收：Claude 更新日志汇总页。项目不收更新日志。
- 判断标准和 Build 那份相同。

## 和其他渠道对照

对照的是官网、HN、媒体、公众号、GitHub 和论文渠道在 12-09 到 12-12 已有的记录。

- **其他渠道已经收到的**：
  - 只有 Bot 找到的：Claude Duet（官网）、Gemini 智能眼镜（官网）；
  - 和 Build 共同找到的：Google AI Ultra 可用于第三方编程 agent（官网）、开源权重法案（HN）、马自达研究、预训练数据与失对齐、Qwen-SVG、AlphaFold Kinome、用电用水报告、语音转写、风险报告更新、冷冻电镜。官网还在窗口前收到了 dot 的发布（9 月）和 Nano Banana 3 的发布（12-08，已写明分层 SVG）。
- **只有这次 X 搜索找到的**：
  - Claude API 异步工具、Managed Agents 风险检测、auto mode 支持自定义工具。异步工具和 auto mode 这两件只出现在 Claude 的更新日志里，项目不收更新日志；
  - MAI Code 2.1、Grok Build 开发者习惯报告、OpenCode 上架 DeepSeek Flash、Perplexity Teammates 多人协作、Manina CLI、Mistral Clipstral、Simon Willison 的观点；
  - 和 Build 共同找到的 Claude Explore，也只出现在更新日志里。

## 新发现的账号

名单外作者里，下面 4 个发的是一手 AI 消息，可以作为加入 [X 清单](../sources/x/x.md)的候选。要不要加由你定。

| 账号 | 是谁 | 建议级别 |
|---|---|---|
| @ClaudeDevs | Claude 开发者平台官方账号。这次 11 条名单外帖子里有 4 条来自它，其中 3 件名单账号都没提到 | 一级 |
| @opencode | OpenCode 官方，编程 agent。上午 48 小时那一轮也从它找到一件事 | 一级 |
| @MicrosoftAI | Microsoft AI 官方 | 一级 |
| @OfficialLoganK | Logan Kilpatrick，负责 Google AI Studio 和 Gemini API。职位没有在这次核实 | 二级 |

其余名单外作者里，@iamhenryyuan 是一次性发布的开发者（Manina CLI），@dummerspast39 和 @Layton_Gott 是转述和评论。
