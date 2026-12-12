# AGENTS.md

my-ai-news 是一个开源项目，目的是收集各种 AI 的信息和工具。这个文件记录所有 agent 在本项目里都要遵守的约定。

## 项目结构

- `AGENTS.md`：所有 agent 都要遵守的约定，就是这个文件。`CLAUDE.md` 只是引用它。
- `docs/sources/`：信源，按平台分文件夹。每个文件夹里：
  - 和文件夹同名的 md 是信源清单，只放信源；
  - 其他 md 放这类信源的方法、规则和调研。
- `docs/source-screening-criteria.md`：信源筛选标准。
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

## 整理 official-sites.md 的流程

往 `docs/sources/official-sites/official-sites.md` 里添加或更新一家公司时，按这个顺序做，动手前先读对应文档：

1. 找全候选来源：按 `docs/sources/official-sites/source-discovery.md` 的步骤找。
2. 筛选：按 `docs/source-screening-criteria.md` 筛，列出选中清单和放弃清单。
3. 把选中的来源写进 `docs/sources/official-sites/official-sites.md` 里这家公司的小节。
