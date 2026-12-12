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

## 待定

- **兼有媒体与产品团队身份时怎么分级**：例如 swyx 可以按 Cognition 团队成员转到二级，也可先保留三级，等可核对具体发帖后再决定。建议先保留三级。任职关系已确认，是否经常发布自己团队的一手消息还没能核实。

- Grok 照新说明跑，搜索能不能按赞数筛。做不到的话，全站搜索要不要改用浏览器加小号，见 [how-to-collect-x.md](../sources/x/how-to-collect-x.md) 第 4 节。
- 转发数要不要包括引用转发。
