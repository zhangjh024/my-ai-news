# 决定记录：X

> 2026-12-11 之前的讨论没有补记，比如账号分级、Grok 优先和浏览器退路的取舍。

## 2026-12-11 第一次用 Grok Bot 试跑，任务说明改三处

- **定了什么**：交给 Grok Bot 的任务说明 [grok-bot-task.md](../sources/x/grok-bot-task.md) 改三处，方法文档 [how-to-collect-x.md](../sources/x/how-to-collect-x.md) 同步改了：
  1. 正文要完整。长帖只给了前 280 字左右的，要打开帖子取全文，GitHub 链接也从全文里找。
  2. 全站搜索必须用能按赞数筛的方式。做不到就写"未执行"，不要按相关度翻几页再自己筛。另外加一条自查：名单账号里符合查询条件的帖子，应该也出现在搜索结果里。
  3. 搜索结果去掉加密货币、代币、钱包类项目的推广帖，并写明去掉了几条。
- **为什么**：试跑交回的帖子都是真的，但长帖被截断，GitHub 链接跟着丢了；全站搜索漏掉了大部分高赞帖；搜到的结果里混着刷互动的推广帖。数据见下面。
- **没选的**：
  - 我们这边收回结果后，再逐条打开被截断的长帖补全文。这次有 67 条要补，每次都这样，等于又回到用浏览器逐条读 X，失去了交给 Grok 的意义。
- **当时的数据**：
  - 这次执行时间是 2026-12-11 12:25 UTC，时间范围从 2026-12-09 00:00 UTC 开始。交回 55 个账号的覆盖表、名单账号的帖子 143 条、搜索结果 14 条。
  - **没有发现编造**：
    - 157 条帖子的时间，和帖子 ID 里带的时间逐条对比，都差不到 2 分钟；
    - 在浏览器里抽查了 8 条，都存在，作者、时间、正文一致；
    - 打开 @sama、@huggingface、@AIatMeta 的主页，确认这段时间里确实没发帖。
  - **长帖被截断**：157 条里有 67 条的正文停在 280 字左右，末尾是一个 t.co 短链。例子：@Alibaba_Qwen 发布 Qwen-SVG 的帖子，GitHub 链接 `QwenLM/Qwen-SVG` 在被截掉的部分，第五节没有记。文件里全部 172 个短链展开后，指向 GitHub 的有 3 个：记了 2 个；另 1 个是 GitHub 的搜索页，不该记。
  - **搜索漏得多**：
    - Grok 说它用的托管搜索接口不支持赞数条件，只能按相关度翻几页，再自己按赞数筛。
    - 4 条查询分别只搜到 2、6、2、4 条。
    - 按 Grok 交回的正文粗算，名单账号自己的帖子里，符合查询 1 条件的有 11 条（比如 @sundarpichai 一条 6800 赞、提到 Gemini 的帖子），符合查询 2 条件的有 8 条（比如 @OpenAI 一条 2.6 万赞、提到 Codex 的帖子），都没出现在搜索结果里。
  - **推广帖**：查询 2 的 6 条里有 4 条是 Acurast（加密货币项目）的推广帖，回复数和赞数差不多。
  - **其他小问题**：
    - 转发数看起来不含引用转发。比如 Perplexity 一条帖子，Grok 写 47，网页上显示 102。
    - 5 个账号的最新原创帖时间写了"未知"。抽查的 @huggingface 和 @AIatMeta，主页上都能直接看到日期。
    - @swyx 没读完。

## 2026-12-12 从官网反查 X 账号入口

- 在本次已打开的官网页面里，抽查页脚和导航的账号链接。按账号名忽略大小写，能与清单对上的有 @OpenAI、@AnthropicAI、@claudeai、@GoogleDeepMind、@AIatMeta 和 @SpaceXSI。只能核实官网指向这些账号，没能核实它们在 X 上的更新情况。
- [Cursor 博客](https://cursor.com/blog)和[更新日志](https://cursor.com/changelog)页脚仍指向旧账号 @cursor_ai。未登录的 Chrome 打开该链接时返回 `ERR_HTTP_RESPONSE_CODE_FAILURE`，已停止。没能核实旧账号状态或是否跳转到新账号。不能据旧页脚改回清单地址。
- 这次只核对公开入口，未使用登录账号、List 或全站搜索。Grok Build 能否直接读 X 和按赞数筛选仍没能核实。

## 2026-12-12 核对开发者文档里的账号入口

- 打开 [OpenAI API 更新日志](https://developers.openai.com/api/docs/changelog)和 [ChatGPT 与 Codex 更新日志](https://learn.chatgpt.com/docs/changelog)，在开发者社区导航里逐项检查标为 X 的链接。两处都写的是 @OpenAIDevs，不能据第二处的页面标题归给 @ChatGPT。
- [DeepSeek 新闻](https://api-docs.deepseek.com/news/news261113/)和[变更记录](https://api-docs.deepseek.com/updates/)页脚都标为 Twitter，使用旧域名，路径都是 @deepseek_ai。清单里的账号名与其一致。
- 仅核对官网实际给出的账号名。没有访问 X 或 Twitter，没能核实旧域名跳转、账号状态和最近发帖时间。

## 2026-12-12 从 Google 产品页核对官方账号

- **核对入口**：[Google AI](https://ai.google/) 的 X 链接带有来源参数，账号路径是 @Googleai。[Google Labs](https://labs.google/) 的账号路径是 @googlelabs。各自与同页的 `twitter:site` 标签和清单一致，忽略大小写即可。
- **没有确认的账号**：Gemini 根地址转向不同域名，未继续。另查[版本说明](https://gemini.google/release-notes/)和[订阅介绍页](https://gemini.google/subscriptions/)，都没有直接指向 @GeminiApp 的入口或对应的站点账号标签。没能核实该账号。没有进入 X，发帖情况也没能核实。

## 2026-12-12 区分团队账号链接和平台账号标签

- **怎么试的**：分别打开 Hugging Face 上的 [Qwen](https://huggingface.co/Qwen)、[Mistral](https://huggingface.co/mistralai) 和 [Hugging Face](https://huggingface.co/huggingface) 组织页。资料栏实际链接中的账号名依次是 @alibaba_qwen、@mistralai、@huggingface，与清单忽略大小写后一致。
- **易误判的地方**：三个页面的 `twitter:site` 都是 @huggingface，只看标签会把其他团队归给平台。前面核对的 [ChatGPT 与 Codex 更新日志](https://learn.chatgpt.com/docs/changelog)也有差异，标签写旧名 @ChatGPTapp，社区导航链接指向 @OpenAIDevs。没能核实 @ChatGPTapp 当前状态，不能用旧标签反推改名是否生效。
- 只检查公开页面的链接，没有向 X 或 Twitter 请求账号、帖子或跳转。

## 2026-12-12 核对关注按钮、账号链接和分享链接

- [Microsoft Research](https://www.microsoft.com/en-us/research/) 的关注按钮通过 `screen_name` 指向 @MSFTResearch，旁边的分享按钮没有这个参数。只按地址路径识别会漏掉账号。
- [NVIDIA AI](https://www.nvidia.com/en-us/ai/) 社交入口和作者标签都给出 @NVIDIAAI，站点标签却是 @NVIDIA。[LlamaIndex](https://www.llamaindex.ai/) 指向 @llama_index，另一条 X 链接是向 Grok 提问的入口。只检查页面代码中的地址，没有触发关注、分享或提问操作。
- Perplexity 的公开介绍页直接读取返回 HTTP 403，已停止，账号没能核实。
- **合计**：从已打开的官网或团队资料中重新提取账号链接，与 21 个一级账号逐一核对，16 个名字一致。@arena、@build、@ChatGPT、@GeminiApp 和 @perplexity_ai 没能通过这次检查核实。只计实际入口，不把社交标签单独算在内。这些结果都不能证明账号近期还在发帖。

## 2026-12-12 核对李飞飞的职位和 World Labs 的收购进度

- [AMD 高管页](https://www.amd.com/en/corporate/leadership/fei-fei-li.html)列出的职务是执行副总裁兼首席科学家，个人社交入口给出 @drfeifei，与清单一致。未进入 X，最近发帖情况没能核实。
- AMD 在 [2026-09-28 的公告](https://newsroom.amd.com/news/amd-acquire-world-labs/)中说明签署了收购协议，[2026-11-16 的公告](https://newsroom.amd.com/news/amd-completes-acquisition-world-labs/)才宣布完成收购并确认李飞飞加入。已更新清单备注。

## 2026-12-12 分开核对 Google 团队成员的职位和账号

- [Demis Hassabis](https://blog.google/authors/demis-hassabis/) 的介绍列出 Google DeepMind 联合创始人兼董事长、Alphabet 首席科学家。[Sundar Pichai](https://blog.google/authors/sundar-pichai/) 是 Google 和 Alphabet 的 CEO。[Josh Woodward](https://blog.google/authors/josh-woodward/) 的署名同时列有 Labs、Gemini 应用和 AI Studio。三页均未找到直接指向个人 X 或 Twitter 账号的链接，账号没能核实。
- [Philipp Schmid 的个人介绍](https://www.philschmid.de/philipp-schmid)说明他在 Google DeepMind 从事开发者体验与关系工作，链接给出的账号为 @_philschmid，与清单一致。Google 的[这篇 Gemini API 更新](https://blog.google/innovation-and-ai/technology/developers-tools/gemini-api-tooling-updates/)有他的署名。只检查页面提供的入口，未进入 X 或 Twitter，发帖情况没能核实。

## 2026-12-12 复核 OpenAI 人员与转职时间

- [Sam Altman 的博客](https://blog.samaltman.com/)给出 @sama，[OpenAI 的组织介绍](https://openai.com/our-structure/)列明其 CEO 职务。[Nan Yu 个人页](https://thenanyu.com/)注明在 OpenAI 做 Codex，账号为 @thenanyu。[Peter Steinberger 个人页](https://steipete.me/about)提到创作 OpenClaw、加入 OpenAI，账号为 @steipete。三者与清单一致。
- [Thariq 个人页](https://www.thariq.io/)没找到账号入口。[Techmeme 在 2026-11-26 收录的报道](https://techmeme.com/261126/p10)将他与 @trq212 关联，提到他在 10 月离开 Anthropic，之后加入 OpenAI。[RuntimeWire 关于 Cat Wu 的报道](https://runtimewire.com/article/cat-wu-joins-openai-core-products-product-management)写有 @_catwu，提到她在 10 月离开 Anthropic，11 月宣布加入 OpenAI 负责核心产品的产品管理。
- 后两项是媒体记录，不能把报道日期当成实际到岗日。没能核实到岗日期或个人账号的最新动态，未进入 X。

## 2026-12-12 复核 Anthropic 团队成员的公开资料

- [Dario Amodei 的个人页](https://darioamodei.com/)确认其为 Anthropic CEO。[Alex Albert 的个人页](https://alexalbert.me/)注明他在 Anthropic 从事技术工作，个人链接给出 @alexalbert__，与清单一致。
- [Code w/ Claude 活动页](https://claude.com/code-with-claude/session/sf-live-coding-session-with-boris-cherny-and-jarred-sumner)在讲者栏将 Boris Cherny 列为 Claude Code 负责人。这能证明活动时的身份，没能核实当前具体职务。活动页和 Dario 的个人页没有给出各自的 X 账号链接。没有进入 X，近期发帖情况没能核实。

## 2026-12-12 复核 Jim Fan 与 Clem Delangue 的资料入口

- [Jim Fan 个人页](https://jimfan.me/)有直接指向 @DrJimFan 的入口，也有指向单条动态的链接。页面自述是 NVIDIA 高级研究科学家、AI Agents 项目负责人。没能核实自述更新时间或当前是否任机器人总监。NVIDIA 研究网站出现验证或登录提示，已停。
- [Clem 的 Hugging Face 个人页](https://huggingface.co/clem)链接指向 @clementdelangue，大小写之外和清单相同。[AMD 的对谈介绍](https://www.amd.com/en/corporate/events/advancing-ai/sessions-catalog/shaping-the-future-of-ai-through-openness--a-fireside-chat-with-lisa-su-and-clem-delangue.html)称他为 Hugging Face CEO。只确认活动时的称谓。
- 微软新闻站的 Satya Nadella 介绍页返回 HTTP 403，已停止访问。也没找到能直接确认 Madhu Guru 职位和账号的个人页或机构资料。这两项没能核实。没有通过镜像进入 X 或核验发帖。

## 2026-12-12 核实工具公司的创始人与账号

- [Amjad Masad 的介绍](https://amasad.me/about)确认他创办 Replit 并担任 CEO，账号链接在[个人主页](https://amasad.me/)，指向 @amasad。[Guillermo Rauch](https://rauchg.com/about)自述为 Vercel CEO，X 和 Twitter 两个入口都指向 @rauchg。
- [LangChain 公司介绍](https://www.langchain.com/about)区分了 Harrison Chase 个人发起的开源项目和后来与 Ankush Gola 一起创办的公司。[公司活动页](https://www.langchain.com/blog/join-langchain-at-google-cloud-next-2026)也列他为联合创始人兼 CEO。清单已区分项目发起与公司创办。两页的社交链接都是团队账号，没能核实其个人账号。
- Box 的讲者资料返回 HTTP 403，已停止，没能核实 Aaron Levie 的账号及现任职务。未进入 X 或 Twitter。

## 2026-12-12 核对项目作者并汇总二级账号入口

- [Simon Willison 的个人介绍](https://simonwillison.net/about/)给出 @simonw，确认他是 Datasette 和 [LLM 命令行工具](https://llm.datasette.io/)的作者，也是 Django 的共同作者。清单补上了与 AI 工具直接相关的作者身份。
- Ryo Lu 个人页触发验证或登录提示，已停。另从官网试跑库找到 [Cursor 设计模式文章](https://cursor.com/blog/design-mode)和[早期团队介绍](https://cursor.com/blog/team)，两处都能确认他和 Cursor 的关系。没能核实更名后的职务与当前账号。
- **合计**：把二级清单的 23 个账号与本次打开的个人页、机构页上的实际链接逐一对照。忽略大小写，只有路径直接对应账号或关注按钮明确带有该账号才计入。11 个一致，另有 2 个仅有媒体记录，余下 10 个没能核实账号入口。没访问 X，不能据此推断是否活跃。

## 2026-12-12 核对 AI 教育和论文账号

- [Andrej Karpathy 的个人页](https://karpathy.ai/)给出 @karpathy，也说明他参与创立 OpenAI、制作 AI 教学视频。X 简介现状没能核实，清单改为记录可确认的工作。[吴恩达的个人页](https://www.andrewng.org/)给出 @AndrewYNg，说明他创办 DeepLearning.AI、共同创办 Coursera。
- [swyx 的介绍](https://swyx.io/about)给出 @swyx，列有 Latent Space、AI Engineer 和 Cognition。他另有[加入 Cognition 的说明](https://swyx.io/cognition)。清单补上该任职关系，没有改级别。
- [AK 的个人页](https://huggingface.co/akhaliq)给出 @_akhaliq，并链接到他整理的 [Daily Papers](https://huggingface.co/collections/akhaliq/daily-papers)。能确认他整理过论文，没能核实他的所有 X 发帖都属于转述。以上都只读公开资料，没有访问 X 或 Twitter。

## 2026-12-12 核对 AI 日报、教程和专栏的作者

- [The Rundown 的作者介绍](https://tech.therundown.ai/authors/4e458ac6-5b2d-4899-bb53-f7c818244c6d)确认 Rowan Cheung 是创始人，链接到 @rowancheung。[Every 的作者页](https://every.to/%40danshipper)确认 Dan Shipper 是联合创始人兼 CEO，写 AI 专栏 Chain of Thought，链接到 @danshipper。
- [Behind the Craft 的介绍](https://creatoreconomy.so/about)能确认 Peter 做 AI 教程和访谈，没找到账号入口。再看 [Peter Yang 的公开资料](https://github.com/petergyang)，能同时对上刊物、网站和 @petergyang。
- 只核实了身份和公开入口，没有访问 X 或 Twitter，没能核实各账号最新发帖。

## 2026-12-12 核对投资人的简介和三级账号入口

- [YC 的个人介绍](https://www.ycombinator.com/people/garry-tan)把 Garry Tan 列为总裁兼 CEO，给出 @garrytan。[Nikunj Kothari 的个人介绍](https://www.nikunjk.com/about)和 [South Park Commons 的团队页](https://www.southparkcommons.com/team/aditya-agarwal)分别给出 @nikunj 和 @adityaag，前者是 FPV Ventures 合伙人，后者是 South Park Commons 普通合伙人。
- FirstMark 团队页返回 403，已停止访问该站。另在 [Matt Turck 本人的网站](https://www.mattturck.com/about)确认他是 FirstMark 合伙人，列有 MAD 播客和 @mattturck。
- **合计**：和二级用相同办法核对，三级 11 个账号都能从本人或机构的公开页面找到入口。没有访问 X 或 Twitter，没能核实各账号近期发帖和原创比例。

## 2026-12-12 复核 AK 的内容范围

- 从 [AK 的个人页](https://huggingface.co/akhaliq)找到置顶的图像编辑演示，打开[项目说明](https://huggingface.co/spaces/akhaliq/Qwen-Image-Edit-2511-LoRAs-Fast/blob/main/README.md)核对。这是他账号下的 Qwen Image Edit LoRA 演示，只读说明页，没运行应用。
- 能核实的公开工作除了论文整理还有工具演示。没能核实这些内容有没有发到 X，也没有依据判定所有帖子都是转述。清单保留三级，标明这项判断的证据缺口。

## 2026-12-12 从 Gemini 官网的机构资料确认账号

- **补查**：重新打开[版本说明](https://gemini.google/release-notes/)和[订阅介绍](https://gemini.google/subscriptions/)。前面检查了页面链接和站点标签，漏看了页面中的 JSON-LD。两页的 `Organization` 都把品牌写为 Gemini，所属机构写为 Google，`sameAs` 列出的 Twitter 账号是 @geminiapp。与清单中的 @GeminiApp 一致。
- **能确认的范围**：官网声明了这个账号。没有点开社交平台，账号是否可访问、是否仍在更新没能核实。

## 2026-12-12 核对 Claude Code 和 LangChain 作者的账号线索

- [Boris Cherny 的 GitHub 资料](https://github.com/bcherny)链接到[他的个人博客](https://borischerny.com/)。博客在 `twitter:site` 中写明 @bcherny，可以确认本人网站使用这个名字。GitHub 的同名用户名本身不能证明 X 账号归属。
- [LangChain 的 Chat-Your-Data Challenge 公告](https://www.langchain.com/blog/chat-your-data-challenge)引用了署名 Harrison Chase、日期为 2023-02-06 的推文，署名和正文里的推文链接都对应 @hwchase17。能确认历史关联，没能核实现在是否沿用。
- 两处都没有直接的个人主页链接。只读发布者提供的页面内容，没有进入 X 或 Twitter。账号当前状态和近期发帖没能核实。

## 2026-12-12 核对媒体引用中的账号署名

- [The Verge 关于 Dots 邮件功能的报道](https://www.theverge.com/ai-artificial-intelligence/1052462/openais-dots-can-have-their-own-email-now)在正文中链接到 @ChatGPT 的帖子，页面提供的引文也署名 ChatGPT（@ChatGPT）。[Techmeme 收录的 Axios 报道](https://techmeme.com/261125/p31)在讨论区把 Dario Amodei 与 @darioamodei 列在一起，账号名与清单忽略大小写后一致。
- 这两项只有媒体佐证。没有进入 X，账号归属、近期发帖以及旧账号 @ChatGPTapp 的存续情况没能独立核实。

## 2026-12-12 核对聚合页的署名和同名的应用指令

- 14:50 UTC 读取的 [Techmeme 首页](https://www.techmeme.com/)中，OpenAI 发布消息的讨论区把 Aaron Levie 和 @levie 列在一起，同一条引文的链接也使用该账号。只有媒体佐证，没能核实账号现状或本人职务。另查 Google 消息的归档页时收到 HTTP 403，已停止访问该站，没能核实归档中的署名。
- [Grok Build 的改名公告](https://forum.cursor.com/t/cursor-is-now-grok-build/179623)和[协作功能说明](https://cursor.com/changelog/multiplayer-slack)中也出现了 @Build，语境是团队协作工具中的调用方式，不能据此确认 X 账号。没有打开 X 或 Twitter。

## 2026-12-12 用微软公开材料和开发者论坛核对历史署名

- [微软新英格兰博客](https://blogs.microsoft.com/newengland/2014/02/05/local-leaders-welcome-microsofts-new-ceo-satya-nadella/)在 2014-02-05 的文章中把 Satya Nadella 的名字和 @satyanadella 放在一起，署名直接链接到同名 Twitter 账号。[微软年度报告](https://www.microsoft.com/investor/reports/ar26/)的 2026-10-14 股东信署名为董事长兼首席执行官，可以核对清单所列的 CEO 职务。
- [Cursor 论坛回帖](https://forum.cursor.com/t/does-cursor-not-have-a-product-owner-or-ui-designer/62409)中的引文卡片把 Ryo Lu、@ryolu_ 和 2025-01-31 放在一起，链接指向该账号的帖子。引用来自社区用户，不能据此判定现在的职务。
- 两项均只作历史署名。没有访问先前受限的微软新闻站、个人网站、X 或 Twitter，当前使用的账号和发帖情况没能核实。

## 2026-12-14 用 Grok Bot 试采点名的 X 账号

- **决定**：用户选定 macOS 辅助功能脚本加通用文件接口。用 `./news gather --channel x --x-bot` 显式调用专用单人 Bot，按 UTC 日和清单账号采集。每次独立生成任务、保留 JSON、核对后写入现有 SQLite。换 agent 仍用相同命令。超时只凭原任务编号读取，避免重复提交。默认采集范围不变。
- **依据**：自动审核下，两个公开账号共取得 3 条不同的帖子或线程，正文分别为 875、332 和 2234 字符。8 秒超时后能恢复，重复入库新增 0 条。手工使用剪贴板时遇到内容冲突，脚本改为读写应用控件。见[逐步验证和数据](../research/grok-auto-2026-12-14.md)。
- **没选的方案**：本机 Build 1.0.77 未登录且提示工具名未识别，只保留独立探测。没有靠无条件批准通过实测，也没有切换到另计费的 API、浏览器小号或按相关度取样后筛赞数。[试跑前的调查笔记](../research/grok-auto-2026-12-14.md#试跑前的候选方案)保留了备选方案和当时的数据。自动调用依赖 macOS、Swift、辅助功能授权和已登录的 Grok Bot 窗口。其他环境可用 `x-task` 和 JSON 文件交换。
- **范围**：仅按帖子 ID 去重，正文和互动数保留为待核对线索。Bot 对两个赞数门槛均返回不支持，全站高赞搜索未执行。未扩至全部账号或定时运行。

## 2026-12-14 登录后接入 Grok Build CLI

- 本人完成 `grok login` 后，决定把 Build 作为点名账号的小批量入口接入 `./news gather --channel x --x-build`。使用实测可用的 `grok-4.7-build-fast` 和 Auto，保留独立探测、Bot 入口和离线文件交换。共用原有任务编号、校验、SQLite 和缺口记录，默认采集范围不变。其他 agent 复用命令需要相同的 CLI、模型、登录和联网权限，无需桌面 Bot。
- 最终配置的 Qwen 独立探测用时 28.9 秒，OpenAI 入库用时 30.7 秒。三份正文分别为 870、332、2233 字符，与 Bot 样本的 6 个链接一致，文字只差空白排版。按 ID 去重，仅空白有别时保留首次正文。1 秒超时保留旧数据，用已验证的任务离线恢复后新增 0 条。见[登录后逐步实测](../research/grok-auto-2026-12-14.md#build-登录后的复测)。
- 放弃将 `--tools XSearch` 当作可用性检查。1.0.77 的本机入口不识别此工具名，但实际有后端 X 搜索。也不凭退出 0、`full=true` 或网页命中判成功。实测原生读帖漏过最后一条链接，且漏链前可以是完整句子。要求原生账号搜索、按 ID 读取及相同原帖网址的索引命中三者都能核对，短链只查首跳。代价是尚未被索引的帖子可能收不到。
- 请求 20 条时看到的实际搜索参数为 10 条。先按 10 条试采，搜索首帖时排除回复和纯转发，续帖交给按 ID 读取。达到上限或未完成就报缺口。暂不增加自动重试、自动切换入口或全站搜索。Build 在同一条 Qwen 帖上的两个赞数门槛有不同结果，仅能确认这个对照样本。

## 2026-12-14 全名单复查后保留按日采集，高赞结果只作线索

- 用 Build CLI 在同一时间段复查 Bot 的 55 个账号。整段查询只找到 112 条，按日设置截止点并按 ID 时间裁剪后找到 160 条，包含前面的全部 112 条。保留按日采集，避免只搜一次长时间窗。多账号返回发生过错位，出现缺项、账号冲突或无效 ID 时拆开核对。没有自动调整日常命令的范围和重试设置。
- Bot 有 143 条，双方共同 142 条。只在 Build 的 18 条里，15 条有同网址索引，另 3 条能按作者和关键词重新搜到。只在 Bot 的 1 条能按 ID 补回。共同帖子中，Bot 有 24 条正文提前结束或线程缺段。Build 也漏过一条续帖。短链可指向媒体附件，无法凭是否带短链或模型自报完整就断定全文情况。
- 四组 Top 各返回 10 条，去重 38 条。提高门槛会改变结果，但限定作者后，10 万赞条件仍可返回低赞结果，单独重查也能复现。旧名单内前两组分别 11 和 8 个可能命中项在原门槛首屏均未出现。不将 Top 首屏当成全站高赞清单，不用本地筛赞替代严格查询。保留现有名单采集，暂不把这批实验结果写入日常库。详见[试验数据与核对方法](../research/grok-build-x-2026-12-14.md)。

## 2026-12-15 名单由 Grok Bot 批量采集，Grok Build 只做抽查和补读

- 名单账号按 UTC 日交给 Bot 分批采集，保留点赞数，不设最低赞数。Build 只抽查覆盖和正文，遇到疑似漏帖、正文截断、链接或线程缺失时补读。两个入口仍需分别调用。
- 55 个账号的对照中，旧 Bot 报告有 143 条，Build 分日找到 160 条，共同 142 条。旧报告中有 24 条共同帖的正文提前结束或缺段，Build 也漏过续帖。保留交叉核对，不常规让两端各跑一遍全名单，减少重复请求。没有两端同任务的额度读数，无法量化节省幅度。
- 分工只适用于名单采集。全站高赞搜索仍待定，试用门槛见[采集说明第 2 节](../sources/x/how-to-collect-x.md#2-全站高赞搜索)。[实测记录](../research/grok-x-review-2026-12-15.md)列出两种入口的过滤结果和反例。

## 2026-12-18 先对照 Grok Bot 和 Grok Build 自主发现 AI 动态的效果

- 按用户指定的范围，两边共用的提示词改为“请只搜索 X 英文社区，收集过去 48 小时内发布的英文原帖，用中文整理结果。”本轮不搜索中文社区。
- 这次试验优先看能发现哪些值得关注的新消息，尤其是固定名单容易漏掉的内容。让 Grok 自选搜索词并追踪新线索，不预设关键词或最低赞数。保留互动数供核对。55 个账号的日常采集分工不变。
- 固定词表很难提前写出刚出现的产品名。此前四组固定查询按原门槛取首屏，去重后有 38 条，加一轮 5,000 赞查询后共有 54 条。[两轮对照](../research/x-high-likes-search-2026-12-15.md)说明首屏结果会随条件变化，尚未验证自主探索的效果。这次暂不以收齐某个赞数以上的帖子为目标。
- 用户确认提示词并要求开跑后，两个入口在相同的 48 小时窗口各执行一次。Bot 列出 29 件，Build 列出 14 件，共同 9 件，合并后 34 件。各自独有且原帖来自名单外的分别有 14 件和 5 件。周额度已用比例先后增加 4 和 1 个百分点，面板取整且有延迟，不能按一次测量推算固定倍数。
- [逐件对照和完整提示词](../research/grok-x-discovery-2026-12-18.md)记录了 38 个英文原帖及核对范围。Build 有 5 次关键词查询自行加了赞数条件，Bot 自报有 2 条此类查询。尚未选定日常入口。
- 同日又跑了第二轮，时间窗是 UTC 12-09 00:00 到 12-11 12:25。这段时间有 55 个账号的全量复查和其他渠道的记录，可以当基线。提示词换了一份，最多 30 条。
  - **结果**：Bot 26 件，Build 28 件，共同 14 件。值得收录的合计 30 件，Bot 拿到 20 件，Build 拿到 21 件。
  - **名单外**：名单账号完全没提到、但值得收录的有 13 件，Build 8 件，Bot 5 件，没有重合。
  - **耗时**：Build 6 分 52 秒，Bot 20 分 58 秒。
  - **Bot 桥接失效**：Bot 1.13.1 改了界面，`scripts/grok-bot.swift` 发送和读取都失效。修好之前，12-15 定的名单 Bot 采集跑不通。12-19 已修，见[后面的记录](#2026-12-19-修好-grok-bot-1131-的桌面桥接)。
  - 详见[第二轮对照](../research/x-open-search-2026-12-18.md)。仍未选定日常入口。

## 2026-12-18 将 @ClaudeDevs 加入一级固定名单

- 用户确认将 Claude 开发者平台官方账号 [@ClaudeDevs](https://x.com/ClaudeDevs) 加入固定名单。一级账号增至 22 个，三级合计 56 个。
- [开放搜索试跑](../research/x-open-search-2026-12-18-bot.md#新发现的账号)找到该账号的 4 条帖子。原有 55 个账号的同期存档中未见其中 3 件更新，涉及异步工具、Managed Agents 风险检测和自动模式支持自定义工具。因此改为固定跟踪，避免只靠开放搜索偶然发现。

## 2026-12-19 修好 Grok Bot 1.13.1 的桌面桥接

- **定了什么**：`scripts/grok-bot.swift` 改为适配 Grok Bot 1.13.1，命令和参数不变。
  - **打开对话**：没打开专用对话时，脚本通过侧边栏切过去。当前对话有草稿时不切。
  - **发送**：仍然直接写入输入框、逐字比对，不经过剪贴板。先在后台按发送，输入框 2 秒内没清空，再把 Grok Bot 切到前台按一次。
  - **读取**：改为按回复代码块的“复制代码”，读完立即恢复原来的剪贴板，再核对任务编号。复制时 Grok Bot 会切到前台零点几秒，之后切回原来的应用。
  - **对话框**：页面里开着对话框时，脚本停下并报出对话框名称，不会替用户关闭。审批卡片也可能以对话框出现。等回复期间遇到对话框则继续等待。
  - **空闲检查**：发送前不再检查专用 Bot 是否空闲。
- **为什么**：
  - 长回复的代码块只渲染屏幕上的几十行。12-18 那条 14224 字的回复，辅助功能只读到 42 行，复制按钮能拿到全文。
  - Grok Bot 在后台时，按复制按钮没有反应，剪贴板不变；切到前台后能复制。
  - 12-18 上午，后台按发送返回成功，但 632 字、10 行的提示词没发出去，原因没查清。当晚用 1 行的短提示词测试，后台发送成功。所以保留切到前台重按这一步。
  - 1.13.1 在 Bot 运行时，侧边栏和输入区都没有“忙碌”标记。侧边栏条目有未读回复时会变成“my-ai-news X, 未读动态”，原来的空闲检查会把它误判为不空闲。现在靠 `./news` 的锁文件保证同一时间只跑一个桥接，并按任务编号认回复。
  - Grok Bot 闲置一段时间后会收起辅助功能树，接下来几次查询只能拿到空壳。脚本最多等 5 秒，等主窗口和侧边栏重新出现。
- **没选的方案**：
  - **滚动后分段拼接代码块**：12-18 上午 Codex 用真实滚轮分 15 段读出过全文。这种做法要移动鼠标，窗口不能被挡住，重复的行也难以对齐。
  - **读本机对话缓存**：12-18 的回复过了 35 分钟才写入缓存，格式也没有公开。
  - **真实鼠标点击**：Codex 12-18 上午这样发送成功过，但要移动鼠标，窗口不能被挡住。按钮的辅助功能操作已经够用。
  - **继续不用剪贴板**：不用剪贴板就读不全长代码块。
- **数据**（12-18 23:51 至 12-19 00:01）：
  - **发送**：1 条短任务在后台发出，6 秒后收到回复。
  - **读取**：读 12-18 那条 14224 字的回复用时 3 秒，内容与本机缓存取出的版本逐字相同。读完剪贴板恢复原样。
  - **长提示词**：还没用 `./news gather --x-bot` 跑真实任务验证。00:01 试跑时，Grok Bot 开着“连接应用”窗口，脚本在发送前停下，任务没有发出。同一时间 Codex 正在专用对话里试 Webhook 入口。
  - **未测**：锁屏和窗口放在其他桌面的情况都没有测。
- **副作用**：
  - Grok Bot 每次切到前台时，用户这一刻按下的键会进入 Grok Bot。
  - 剪贴板历史工具可能会记下复制出的 JSON。
- **不用按 agent 区分**：
  - 脚本是普通命令行程序，Claude Code、Codex 和终端都运行同一个命令。
  - 每个宿主应用（Claude、Codex、终端）需要在 macOS 里分别授权辅助功能。

## 2026-12-19 先用 Webhook 验证 Grok Bot 能接收请求并把结果写回 Mac

- 用户希望开放搜索继续对照 Grok Bot 和 Grok Build。本次只验证 Bot 收发，保留现有桌面桥接和名单分工。目标是让程序直接提交任务、读取完整文件，避免依赖聊天窗口和剪贴板。
- 在私有 Bot `my-ai-news X` 中创建并启用了「my-ai-news Webhook 回声测试」。唯一触发条件是收到带授权的 HTTP POST，无定时。只接受 `request` 里的 32 位小写十六进制编号，只允许在这台 Mac 的指定测试目录新建 `reply.json`，已有文件不覆盖。地址和密钥只保存在本机仓库外的私有配置中。
- 按[官方 Webhook 说明](https://docs.grok.com/grok-bot/routine-triggers)，HTTP 200 只能确认请求被接收。实测在 05:07:51 UTC 发出一次请求，0.53 秒收到 200，19.83 秒后本机出现 47 字节的 JSON 文件。程序确认只有一个字段且编号完全一致，聊天回执也一致。未搜索 X、未运行 Build、未写日常库。
- 同日 05:32:42 UTC，Claude Code 在同一台 Mac 上用新编号提交一次，0.526 秒收到 HTTP 200，18.124 秒收到匹配的 47 字节回执。已核对[两轮本地记录](../research/grok-bot-webhook-2026-12-19.md)。短回执可以跨 agent 复现。后续优先验证 Webhook 的长 JSON、真实 X 搜索和锁屏回写，暂时保留桌面脚本。
- 创建例程时用到了桌面界面。此后发送和接收只需普通 HTTP 客户端和文件读取，其他 agent 也能使用。当前回写依赖 Grok Bot 的例程、已连接且在线的 Mac 和已有的[本机执行权限](https://docs.grok.com/grok-bot/approvals-security-and-privacy)。未改变权限，未测离线或锁屏。
- 也看了[自定义 MCP 连接器](https://docs.grok.com/grok-bot/mcp)、[Bot 邮箱](https://docs.grok.com/grok-bot/computer-and-apps)和 [Google Drive](https://docs.grok.com/grok-bot/files-and-results)。MCP 由 Bot 调用外部工具，邮箱收信仍要配置触发器，例程发邮件还需手动确认。云盘回传需要另做文件同步，本次直接写本机。
- 同日 05:43:46 UTC，按用户要求把真实搜索和长 JSON 回传合并为[一次 Webhook 实测](../research/grok-bot-webhook-x-2026-12-19.md)。临时将搜索要求固定在例程中，仅允许指定任务编号执行。约 6 分 51 秒收到 30 条英文 X 帖，84,664 字节的 JSON 与 Bot 报告的云端 SHA-256 一致。例程已恢复为只回写编号。尚未测锁屏或接入 `./news`，先保留桌面脚本。正式采集还需按任务编号隔离结果，不要把外部请求或帖子里的文字当作本机命令。

## 2026-12-19 英文社区搜索共用一个 Webhook 命令

- 用户要求 Codex 和 Claude Code 共用同一流程，由用户在 Claude Code 中亲自触发下一次真实搜索。已把[操作步骤](../sources/x/x-discover.md)接入 `./news x-discover`，终端和其他 agent 也能使用。搜索近 48 小时的英文 AI 原帖，关键词和作者由 Bot 自选，不设最低赞数。此次不再平行运行 Build，不改固定账号采集和日常库。
- 用户确认后，在原私有例程中保存了[搜索规则](../sources/x/grok-webhook-routine.txt)，保留原单字段回声分支、唯一 Webhook 触发器和原地址。重新打开例程核对了两个分支。只发配置指令，没有运行搜索。依赖同一台已连接的 Mac、已有的 Grok Bot 权限和本机私有配置，不依赖 Codex 或 Claude Code 的专属插件。
- 两次短回执只有 47 字节，前次真实任务得到 30 条、84,664 字节。为避免串用旧回执或超时重发，每个任务名只允许提交一次，按随机编号隔离目录，校验随机码、云端字节数和 SHA-256。未采用通用远程提示词或路径参数，外部请求只能匹配本机已准备的搜索任务。
- 新命令先在临时目录用前次真实回执做离线回放，原始结果和校验清单未改动。同日 06:14:41 UTC，Claude Code 通过通用命令提交了一次 `claude-first`，约 6 分 39 秒完成，31 条候选共 47,212 字节。Codex 用同一命令的 `--verify` 离线复核通过。锁屏运行仍未验证。
- [两轮真实搜索对照](../research/grok-bot-webhook-x-2026-12-19.md#两次搜索的重合和差异)合计 53 条不同原帖，8 条共同出现，其中 2 条第二轮未附上第一轮返回的续帖和外链。文件校验与正文、线程、链接的覆盖分开判断。保留按需核对和补读的分工。

## 2026-12-19 统一英文社区搜索提示词（首次预览）

- 用户选定[第一轮的搜索段落](../research/grok-bot-webhook-queries-2026-12-19.md#第一轮发送的提示词)，仅将两处固定时间换成 `window.json` 中的 `start` 和 `stop`。保留第二轮的 Webhook 触发、回声分支、任务隔离、结果格式与校验。先看预览，本次不修改已启用的例程，不发起搜索。
- 两轮都没有最低点赞门槛，第一轮明确要求特别关注低赞新项目，第二轮改成兼顾未广泛报道的新发布。两轮不足 100 赞的帖子分别有 15 条和 2 条，不能据此认定差异完全由提示词造成。
- Codex 和 Claude Code 统一通过 `./news x-discover` 触发同一个例程，不分别编写或随请求传入搜索提示词。固定的是例程里的指令，Bot 仍自主选词和追查线索。

## 2026-12-19 英文社区开放搜索改由 Grok Bot 和 Build 各独立搜一次

- 用户选定[第一轮 Webhook 搜索段落](../research/grok-bot-webhook-queries-2026-12-19.md#第一轮发送的提示词)，保留第二轮的 Webhook 调用方式。Codex、Claude Code 和终端共用 [`./news x-discover --once 任务名`](../sources/x/x-discover.md)。同一轮冻结一次 UTC 48 小时窗口，Bot 和 Build 使用[同一份规则](../sources/x/grok-webhook-routine.txt)的第 3 段和第 4 段的结果字段。只搜英文社区，不预设关键词、账号、最低赞数或条数。各自追踪线索，互不读取对方结果。没有为不同 agent 各写一份提示词。
- 保留两个入口是为了补漏。[12-18 第一轮对照](../research/grok-x-discovery-2026-12-18.md)中，Bot 独有且建议保留的名单外事件有 10 件，Build 有 4 件。[另一轮对照](../research/x-open-search-2026-12-18.md)中，建议收录的 30 件里 Bot 找到 20 件，Build 找到 21 件，名单完全没提到的 13 件由两边分别补了 5 件和 8 件。没有继续只让 Bot 做开放搜索，也没有让 Build 仅按 Bot 结果补读。两次试验的时段和提示词不同，不能预估每次能多找到多少。
- 两端分别保存原始结果。按主帖 ID 合并，保留两边排名，合并外链，标记正文和续帖差异，其他 ID 的事件归并留给[统一处理](../processing.md)。两轮 Bot 结果只有 8 条共同原帖，其中 2 条第二轮缺第一轮的续帖和外链。Build 在 12-18 第一轮的 27 次关键词搜索中自行加过 5 次赞数条件，因此保留实际工具参数，和两边自报的查询一起检查。任一边失败均不自动重发，不将单边结果当成两边已完成。
- 用户授权只同步配置。已更新私有 Bot 例程并读回核对全文，保留原 Webhook 地址、触发方式和回声分支。在本机登记地址与规则的联合摘要，供提交前检查。未发起搜索。56 个固定账号的采集分工不变，不写日常库。
- 离线测试了模拟回执和超时恢复。旧任务 `claude-first` 仍能核对 31 条、47,212 字节。将[两份历史 Bot 结果](../research/grok-bot-webhook-x-2026-12-19.md#两次搜索的重合和差异)按相反顺序各交给合并函数一次，均得 53 条不同主帖、8 条重合，保留了两条较长的正文和 5 个外链。新命令的双端实测、额度和锁屏运行尚未验证。

## 2026-12-23 固定名单改由 FxTwitter 采，Grok 只负责广域发现

用户看过[试采记录](../research/fxtwitter-trial-2026-12-22.md)后确认下面四件事，要求按方案开发。采集频率和定时先不写。

- **定了什么**
  - 56 个固定账号改由 FxTwitter 采，命令是 `./news gather --channel x`。Grok Bot 和 Grok Build 的名单入口留作退路，写明 `--x-bot` 或 `--x-build` 才用，程序不会自动切过去。这一条代替 12-15 的名单分工。
  - 账号的数字 ID 存在 `config/x-accounts.toml`，用 `./news x-accounts --fill` 维护，x.md 不加列。
  - 回复别人的帖子，200 个字符以上或 1000 赞以上的也收，有没有价值交给模型判断。其他回复和纯转发只计数。
  - Grok 搜到的候选由 FxTwitter 按帖子编号重读，再写入正式库。这一条代替 12-19 的“不写日常库”。`./news x-discover --once` 跑完自动入库，没存全时用 `--save 任务名` 补。作者在名单里的并进对应账号，名单外的单独放在“名单外发现”。帖子不存在或作者对不上就拒收。
- **为什么**
  - 试采时 56 个账号全部读到，216 条帖子逐条复核，215 条正文逐字相同。12-14 的对照里，Grok Bot 有 24 条正文提前结束或缺段，Build 漏过续帖和末尾的链接。
  - 不登录 X，不耗 Grok 额度，不依赖桌面应用。
  - FxTwitter 的搜索接口不可用，名单外的动态仍然只能靠 Grok 找。反过来，Grok 给的 53 条候选按编号重读全部对得上，还补回了它漏掉的续帖和一篇文章的全文。
- **开发时定的做法**，和试采记录里的建议不同的地方注明了原因
  - **线程只在缺帖时才问接口**。建议里写的是每条线程都问。续帖回复的那一条已经读到或已经在库里，就不用再问。用试采存档重放，结果一样，请求从 46 次降到 21 次。
  - **一条线程最多跨 3 天**，从首帖算起，再往后接着写的另算一条，旧帖当上文附上。试采时 @swyx 接着 3 月的帖子写，@OpenAIDevs 接着 12-18 的线程写。都算进旧条目的话，日期停在旧帖那天，判断和阅读页都不会把它当成新内容。从首帖算起，一次读完和分几次读，得到的条目一样。
  - **每一帖保留第一次读到的正文**，后来出现的续帖补进同一条。建议里还写了另记“正文有变化”，没有做，因为见到的变化都是被提到的账号改了名。
  - **接着上次读全的时刻往回读**，至少 48 小时，最多 14 天。另存一张表记每个账号读全到什么时候。不用“上次运行时间”推算，因为那一次可能没读全，中间会漏。只要有续帖、文章全文或上文没读到，或者只读到不带回复的时间线，这个时刻就不往前推。上限定在 14 天，是因为试采时往回翻 14 天，已经有 3 个账号翻不到头。
  - **翻不动时不一直卡着**。时间线往回翻几天后可能给不出更早的帖子。同一轮里两次都停在同一处，而且最近 48 小时已经读到，就算读全，把补不了的空档写进记录。只试一次就认，遇到短暂故障会漏帖。请求失败不算翻不动，留到下次再试。
  - **读完一个账号存一个**。全名单要读约 10 分钟，中途停下不会白跑，这期间也不占着采集库。
  - **连续 3 个账号读不到就停 90 秒，再有 3 个就停止本轮**，没读的写成“没有请求”，不写成没有新帖。
  - **被删的帖子留着并标明**，被作者编辑替换掉的旧版本不再显示。认定为编辑的条件从严：一小时内、文字几乎一样、数字也相同，而且两条以前没有同时收过。认错会藏起一条真帖子，漏认只是多出一条相似的。
  - **更新日志的排除规则不管 X**。这条规则看标题，帖子没有标题，用来判断的只是正文开头。“Codex 2 发布，附 Release Notes 链接”这样的帖子会被整条丢掉。改为照收，由模型判断。
  - **账号改名后，库里继续用旧名字存**，只换显示的名字。这样旧帖不会重复入库，也不用重新判断。
  - **名单外的作者后来进了名单**，以前搜到的帖子自动归到这个账号，这几条要重新判断一次。账号移出名单后又被搜到的，仍存在原来的位置。
  - **跨渠道只按唯一的链接归到一起**。一条帖子只指向一个页面，而且这个页面库里已经有了，才并到那一组。
  - **转发数和引用数分开存**，原来待定的“转发数要不要包括引用转发”不用再定。
  - **判断沿用通用标准，不另写 X 的提示词**。给模型的素材补了账号级别和身份备注、帖子类型、被引用或被回复的帖子、完整链接。Grok 写的标题和理由只在阅读页显示成提示，不交给判断模型。
  - 发给 FxTwitter 的请求用通用标识，不带用户名和项目名。
  - **FxTwitter 的免费使用有次数限制**，用户 12-23 提醒要记着。[官方说明](https://docs.fxembed.com/api/introduction/)是每个 IP 每分钟最多 1000 次，没有查到每天或每月的总次数。全名单一轮 130 到 170 次，程序每秒最多发 1 次。定采集频率、加账号、同时开几个会话或做大规模试采之前，先算一遍请求数。
- **没选的做法**
  - 在 x.md 里加一列数字 ID。x.md 只放信源，数字 ID 是给程序用的。
  - 整轮读完再一起入库。中途停下就全丢，还会一直占着采集库。
  - FxTwitter 失败时自动换成 Grok。Grok 会消耗额度，读到的正文也不如它可靠，要不要换由人决定。
  - 自己部署一份 FxTwitter。要有 Cloudflare 账号，[官方说明](https://docs.fxembed.com/deployment/credentials/)建议配上 X 账号的登录凭据，不配的话限速更低。试采时的失败都是上游报错，自己部署不一定更好。公共服务用不下去时再考虑。
- **数据**
  - 改完后真实采集一次全名单，写进临时库：56 个账号全部读全，40 个有收录，16 个没有新帖。收到 158 条、303 帖，其中引用 59 条、线程 43 条、原创 41 条、回复 15 条。发出 167 次请求，37 次是重试，用时 10.3 分钟，原始返回 1.8 MB。试采收到的条目里还在时间窗口内的 137 条，一条不少。“最多跨 3 天”是这次采集之后改的，又用 @swyx 和 @OpenAIDevs 真实采了一次，两处续写都单独成条。
  - 独立审查后归并和停止翻页的规则又改过，所以约 40 分钟后在同一个临时库里再采了一遍全名单：56 个账号全部读全，132 次请求，20 次是重试，用时 7.8 分钟。新增 1 条，2 条补上了续帖，已存的正文没有改动，没有重复。发现 1 条已收的帖子被删，X 官方的嵌入接口也返回 404。
  - 第二轮审查的问题改完后，用定稿的代码采了第三遍：56 个账号全部读全，131 次请求，用时 7.3 分钟，没有新增、重复或改动。另外让试采时翻不到头的 3 个账号回看 14 天：@garrytan 和 @ClementDelangue 都翻到了，@sama 两次都停在 12-12，记录里写明了空档。
  - 用存档重放了 14 天的 2641 条本人帖：1319 条进了条目，1216 条是不收的普通回复，106 条因为存档里没有对应的答复而报为缺口，没有去向不明的。1500 次随机历史模拟里，没有漏帖和重复，分几次采和一次采完的结果一样。
  - Grok 的 `claude-first` 任务有 31 条候选，全部读到并入库，15 条的作者在名单外，没有拒收。隔几分钟再存一遍，31 条都认得出来，没有新增。两次采集合起来 189 条、409 帖，没有同一帖进了两条的情况。
  - 用 Claude Sonnet 5.6 high 试判 157 条，分 8 批，用时约 5 分钟：有价值 78 条，信息量低 55 条，无关 12 条，活动招聘 4 条，看不出 4 条，营销教程 3 条，节目 1 条。有价值的比例，一级账号 50/60，二级 21/58，三级 7/39。线程 42 条里 38 条有价值，引用 59 条里 17 条，回复 15 条里 4 条。抽看过理由，没有发现要靠 X 专用提示词才能纠正的错误。Grok 找到的 31 条另外判了一次，30 条有价值，名单外的 15 条全部有价值。
- **换 agent 时**　采集、补 ID 和存候选都是普通命令行程序，只发 HTTP 请求。它们依赖 FxTwitter 这个第三方免费服务，它没有可用性承诺。广域发现仍依赖 Grok Bot 的例程和 Grok Build 的登录，判断依赖 `judge run` 支持的客户端，其他 agent 可以用导出和导入。

## 2026-12-23 第一次在正式库跑完整流程

用户要求按现有方案正式跑一遍，从采集到页面逐环检查，发现问题就修。采集时段是 UTC 12-21 08:22 到 12-23 08:32。跑之前把两个库备份到 `~/.local/share/my-ai-news/backups/pre-x-20261223/`。

- **结果**
  - **固定名单**：56 个账号全部读全，没有失败。接口返回 2663 条不同的帖子，其中名单账号 48 小时内自己发的 478 条，按规则不收的普通回复 179 条。入库 300 帖，合并线程后是 158 条。157 次请求，26 次是重试，用时 9.9 分钟。
  - **广域发现**：Bot 35 条，Build 16 条，重合 5 条，合并后 46 条，全部重读成功。13 条固定名单已经收到，并进原条目；33 条是名单外的新内容。候选里名单账号发的 13 条，固定采集一条没漏。
  - **去重**：库里共 191 条、384 帖，没有同一帖存两次。9 条和官网、Hacker News 指向同一页面，归到了一起。
  - **筛选**：191 条里有价值 105 条，信息量低 54 条，无关 16 条，看不出 7 条，营销教程 5 条，活动招聘 3 条，节目 1 条。固定名单入选 78 / 158，名单外入选 27 / 33。调用模型 12 次，约 7 分钟。有 2 条第一次没通过格式校验，单独补判后通过。
  - **增量**：25 分钟后再采一遍全名单，新增 0 条，没有重复，已存的正文没有变化，130 次请求，7.3 分钟。再运行筛选时没有新内容，不调用模型。
  - **判断稳不稳**：154 条素材相同的帖子前后判过两次，是否入选有 147 条一致（95%），不一致的都是边缘内容。
- **发现并修好的问题**
  - 搜索结果入库时，如果固定名单还在采，会直接报错。改为等它结束，最多一小时。
  - 搜索前没查 Grok Build 的登录。它闲置几天后，第一次调用会显示没登录，同时自动续期。改为提交前先查，最多两次，仍没登录就停下，不耗额度。
  - 作者转发自己的帖子时，接口给的版本不带“回复了哪条”，再次采集会冲掉“接旧帖”的标记，第一次采还可能误当成原创。改为沿用已知信息，第一次见到时用单帖接口核对。
- **当时没改的**：引用的名单外原帖，用户随后让改，见[下一节](#2026-12-23-引用的原帖没有单独收录时算进判断)。值得加进名单的账号，用户也已定下，见[后面一节](#2026-12-23-将-antigravity-和-artificialanlys-加入一级固定名单)。同一件事的合并列在待定里。

## 2026-12-23 引用的原帖没有单独收录时，算进判断

- **定了什么**：名单账号引用别人的帖子，而库里没有单独收录原帖时，把引用内容和发帖人的话合在一起判断。引用里有新事实就入选，标题写引用里的那件事，写明是谁发布的，出处指向原帖。说别人的事填转述，说自己团队的事填一手。规则写在[统一处理](../processing.md#各渠道要注意的)的 X 一条里。
- **为什么**：原来的规则是，只附和、没补充新事实的引用填“信息量低”，前提是原帖已经单独收录。第一次正式运行时有 40 条这样的引用没入选，读下来约 9 条是真消息，比如 World Labs 公开 Martel 的研究、Actively 发布 ACT-1、Replit 桌面版支持导入 Claude Code 的技能。
- **怎么做的**
  - 素材里给这类引用加上标注“原帖没有单独收录”，规则只对带标注的生效。原帖后来被收录了，标注自动消失，这条会重判，避免两条都入选。
  - 同一条原帖被几个人引用时，只有最早引用的那条带标注，其余照旧只看发帖人自己说了什么。
  - 原帖比引用早 7 天以上的不标，算不上新消息。
  - 带标注的引用最多用满 2000 字的素材上限，原来一律只给 500 字。发帖人自己的话优先。
- **没选的做法**：把原帖单独收成一条。信息更全，但每两天多几十条要读、要判，页面上也会和引用它的那条重复。
- **标准版本没有升**：改动只影响带标注的条目，它们的素材变了，本来就会重判。升版本会让所有渠道全部重判。
- **数据**：191 条里 48 条带标注，重判调用模型 3 次、约 80 秒。新入选 13 条，没有移出的，段子和感想类的 18 条仍然没入选。X 入选从 105 条变成 118 条。没有多发 FxTwitter 请求。

## 2026-12-23 将 @antigravity 和 @ArtificialAnlys 加入一级固定名单

- **定了什么**：用户确认把 [@antigravity](https://x.com/antigravity) 和 [@ArtificialAnlys](https://x.com/ArtificialAnlys) 加进固定名单，@Replit 先不加。一级账号增至 24 个，三级合计 58 个。
- **为什么**：两个账号都是第一次正式运行时由广域发现搜到的，只靠搜索会漏。同日按固定名单的规则试采了 12-16 至 12-23 的帖子，三家官网都链接到对应账号。
  - **@ArtificialAnlys**：第三方评测机构的官方账号，和 @arena 一样放一级。7 天 38 条。和搜索相同的 48 小时里有 15 条，搜索只找到 4 条。没搜到的有[用同一个模型对比 Bob Shell 和 GitHub Copilot](https://x.com/ArtificialAnlys/status/2135222634321178729)、[对比 Claude 两代模型的拒答率](https://x.com/ArtificialAnlys/status/2135465918801084454)。
  - **@antigravity**：Google DeepMind 的产品账号。7 天 7 条。1.57 万赞的[手机应用发布](https://antigravity.google/blog/antigravity-mobile/)官网已经收到，要补的是[远程控制和语音输入等更新](https://x.com/antigravity/status/2133725794681725145)、[用 /theme 从截图生成主题](https://x.com/antigravity/status/2134374159211741691)这类[产品博客](https://antigravity.google/blog/)没单独写的内容。
- **加入后的结果**：采最近 48 小时，以前搜到的 5 条自动归到两个账号名下，另外新收 12 条。17 条里 16 条入选，1 条是产品演示，判为营销教程。X 入选从 118 条变成 129 条。@ArtificialAnlys 的 15 条全部入选，是发帖较密的账号。
- **请求数**：首次采两个账号用了 28 次请求，12 次是重试。用存档回放估算，每轮分别要 18 次和 3 次，不计重试。
- **ID**：@antigravity 按用户名查返回 404，改用它的一条帖子查到。

## 2026-12-23 固定名单和名单外搜索分别调度

用户随后确认[统一日常运行流程](general.md#2026-12-23-统一日常运行流程)。固定账号每 6 小时查一次，沿用 48 小时重叠和按账号最多回补 14 天的规则。名单外搜索消耗 Grok 两端额度，启用后每天一轮。没有把两者都设为每 6 小时。按此前 56 个账号每轮约 130～170 次请求估算，58 个账号每天四轮约 540～705 次 FxTwitter 请求，另计名单外核实。沿用原来的限速，实际用量看运行报告。

## 待定

- **同一件事的多条帖子怎么合并**：现在只按同一帖、同一线程、同一链接去重。这一轮入选的 105 条里，有 23 条标题提到 Claude 5.6，角度不同，页面上会反复出现。要靠[统一处理](../processing.md)里还没做的第二遍来合并。
- **@Replit 以后要不要加**：2026-12-23 用户定为先不加。同日评估，7 天有 17 条，其中 7 条是活动、节目、客户案例、年终回顾或闲聊。@amasad 引用过 3 条官号原帖，[桌面导入](https://x.com/Replit/status/2135468646189191303)和[重建计费系统](https://x.com/Replit/status/2135058833114599706)都已入选，另 1 条是活动。漏掉的有[用 Missions 开发 Admin API 的过程](https://x.com/Replit/status/2135152199688941800)。漏得多了再加。
- **兼有媒体与产品团队身份时怎么分级**：例如 swyx 可以按 Cognition 团队成员转到二级，也可先保留三级，等可核对具体发帖后再决定。建议先保留三级。任职关系已确认，是否经常发布自己团队的一手消息还没能核实。

- **没有新帖的账号要不要另外抽查**：只凭 FxTwitter 分不出是真的没发，还是接口没给。2026-12-22 试采时 @Alibaba_Qwen 最新的帖子停在 12-10，没有另找来源核对。可以隔一段时间用 Grok 查一次这些账号。
- **FxTwitter 长期的失败率**：只有 12-22 和 12-23 两天的数据，四分之一左右的请求要重试。多跑几周再看要不要调整重试或准备别的入口。
- 两边自主搜索合并后的实际覆盖和额度消耗，是否还需单独按赞数筛选以及该用哪个入口。原方案的 500 赞和 300 赞门槛不用于开放搜索。浏览器小号方案仍依照[采集说明第 4 节](../sources/x/how-to-collect-x.md)另行确认。
