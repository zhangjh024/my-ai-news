# AGENTS.md

my-ai-news 是一个开源项目，目的是收集各种 AI 的信息和工具。这个文件记录所有 agent 在本项目里都要遵守的约定。

## 项目结构

- `AGENTS.md`：所有 agent 都要遵守的约定，就是这个文件。`CLAUDE.md` 只是引用它。
- `docs/sources/`：信源，按平台分文件夹。每个文件夹里：
  - 和文件夹同名的 md 是信源清单，只放信源；
  - 其他 md 放这类信源的方法、规则和调研。
- `docs/source-screening-criteria.md`：信源筛选标准。
- `docs/processing.md`：采集后的统一处理，所有渠道共用。讲条目怎么判断、怎么合成事件，以及结果文件的格式。还是草稿。
- `docs/daily-run.md`：日常运行。讲各渠道按什么频率采、每天两次的集中处理、缺口和人工待办怎么看。频率和范围写在 `config/daily.toml`。
- `docs/research/`：调研资料，比如同类项目调研。
- `docs/decisions/`：决定记录。记讨论中定下的事、原因和没选的方案。`general.md` 记跨平台的决定，其余一个平台一份，文件名和 `docs/sources/` 下的平台文件夹同名。

## 讨论中定下的事要写进文档

讨论的内容不能只留在聊天记录或某个 agent 自己的记忆里，换一个 agent 就看不到了。

- **什么时候记**：讨论中定下一件事，或者明确放弃一个方案时，当时的 agent 就把它写进 `docs/decisions/` 里对应的文件，并在回复里说明记了什么。
- **每条记什么**：日期、定了什么、为什么、考虑过但没选的方案、当时用到的数据。
- **还没定的问题**：列在文件末尾的"待定"里，定了之后挪上去。
- **调研到的竞品做法**：写进 `docs/research/`，不要只在聊天里讲一遍。
- **什么时候读**：讨论某个平台、或者想改一个已有的决定之前，先读对应的决定记录。日常采集时不用读。

信源清单和方法文档只放结论，原因和过程都放在决定记录里。

## 尽量能换 agent 用（不是硬性要求）

这个项目会在多种 agent 里用，比如 Claude Code、Codex、Grok Build、Antigravity、dsh，以后还会换。优先选换一个 agent 也能用的做法：

- 能写成普通命令行程序和配置文件的，就不要做成某个 agent 专属的功能，比如 skill、斜杠命令、专属的 MCP、会话里的定时任务。
- 定时运行用系统自带的（launchd、cron），不用 agent 自带的定时。
- 约定和方法写在 AGENTS.md 和 `docs/` 里。

做不到也可以，但要提醒：

- 讨论方案时、写文档或程序时，只要一个做法依赖某个 agent 的专属功能，就在回复里说明依赖的是什么、换别的 agent 会怎样。
- 这个做法写进文档时，在文档里也注明。

## "AI 相关"的范围很广，不只是大模型

收集范围包括整个 AI 生态：

- 模型和模型公司的动态
- agent 和 agent 框架
- 编程 agent / harness（Claude Code、Codex、OpenCode 等）
- skill 和插件
- MCP
- 提示词
- AI 应用和工具

列信源、举例子、判断内容是否对口时，都按这个范围来，不要只盯着模型。

## 各类信源的分工

- **官网**（`docs/sources/official-sites/official-sites.md`）：收集模型公司的新闻、博客、研究等。明确标为更新日志、Changelog、Change Log、Release Notes 或版本说明的来源一律不收，重要发布从独立的新闻或博客文章获取。保留 Gemma 模型发布年表、Claude 系统提示词和 Anthropic 负责任扩展政策页，不能只凭网址或按日期排列就排除。
- **GitHub**（`docs/sources/github-huggingface/github-huggingface.md`）：社区做出来的 AI 工具和项目。模型和推理框架不在这里收，因为公司官网会宣发。

## GitHub 收什么

收 6 类：agent 与框架、编程 agent / harness、skill 与插件、MCP、提示词、AI 应用与工具。

- 每一类都分两部分：盯固定名单的新版本，以及发现新走热的项目。
- 发现新项目的方法见 `docs/sources/github-huggingface/discover-new-projects.md`。
- 只收新版本和新项目，不收日常的代码提交。

## 默认收集的对象是网页，不是 RSS

- **信源默认指网页**：人在浏览器里能看到的页面，比如博客、新闻页、研究页、榜单、帖子。收集信息的默认做法是打开网页去看。
- **有 RSS 更好，但只是加分项**：信源正好有 RSS、API 这类现成接口时，可以用来让抓取更省事、更稳定。没有也不影响这个信源该不该收。
- **不要围绕 RSS 来想问题**：
  - 选信源、评估信源时，看的是内容值不值得收，不要先问"有没有 RSS"。
  - 讨论方案、写文档时，以网页为主线来描述，RSS 只作为可选的优化手段。
  - 不要因为一个信源没有 RSS，就降低它的优先级，或者不收。

## 本机浏览器采集

- 用户说“补采六家新闻媒体”时，Codex 和 Claude Code 都先运行 `./news news-chrome plan`，按[六家媒体补采流程](docs/sources/news/chrome.md)读取列表、核对日期、去重入库并记录进度。只采集时不启动 AI 筛选。
- 用户说“处理日常待办”时，先运行 `./news daily todo --json`，按每一项列出的方法文档操作。做完不用另外登记，[日常运行](docs/daily-run.md#浏览器任务和人工待办)下次会从采集库里看到。
- 常规 HTTP 请求、RSS 或 API 拿不到公开内容时，可以用本机浏览器只读核对或补采。已有平台约定的，按该平台规定的顺序和范围操作。
- 优先使用经用户授权的本机 Chrome 现有用户配置，保留已有登录状态。Skydive、Claude、Codex 等 agent 都可以尝试，先确认能操作获准使用的浏览器和网站。
- 遇到 Cloudflare 等自动检查页，保留当前标签页，先等页面自行加载。内容出现后继续只读采集。等待后仍未加载就记录等待时长和页面状态，标为“本次未能核实”。
- **需要手动人机验证时，只暂停这个网站。** 在用户的 Chrome 里保留验证标签页，立即告诉用户是哪家网站、哪个页面，请用户亲自完成验证。不要刷新、关页或重复请求，agent 不操作验证码或验证控件。
- 做日常待办时遇到手动验证，另外运行 `./news daily todo --block 待办编号 --page 页面地址 --note 情况` 记下来。用户不在场也一样：记下、保留页面、去做别的，不等待也不重试。用户完成验证后运行 `./news daily todo --resume 待办编号`。六家媒体补采例外：一条待办管六个网站，哪一家遇到验证就按[补采流程](docs/sources/news/chrome.md)把那个栏目记成 `blocked`，只停这一家，其余五家接着做。
- 等待期间，在本次任务范围内继续采其他信源、整理或去重已采内容。用户说已完成，或看到原页已恢复时，先确认目标内容可读，再从中断处继续，跳过已采条目。如果其他工作都已完成，告知用户还剩哪一页待验证，保留进度和标签页。
- 不主动登录、登出或注册。要求登录或明确拒绝访问且没有手动验证入口时，停止该站操作并记录原因。不绕过访问限制。
- 分开记录浏览器能读到什么、程序能否稳定自动采集。试跑方法和各站结果见[本机浏览器采集调研](docs/research/browser-collection.md)。

## 整理 official-sites.md 的流程

往 `docs/sources/official-sites/official-sites.md` 里添加或更新一家公司时，按这个顺序做，动手前先读对应文档：

1. 找全候选来源：按 `docs/sources/official-sites/source-discovery.md` 的步骤找。
2. 筛选：按 `docs/source-screening-criteria.md` 筛，列出选中清单和放弃清单。
3. 把选中的来源写进 `docs/sources/official-sites/official-sites.md` 里这家公司的小节。
