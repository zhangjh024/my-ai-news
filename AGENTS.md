# AGENTS.md

my-ai-news 是一个开源项目，目的是收集各种 AI 的信息和工具。这个文件记录所有 agent 在本项目里都要遵守的约定。

## 项目结构

- `AGENTS.md`：所有 agent 都要遵守的约定，就是这个文件。`CLAUDE.md` 只是引用它。
- `docs/sources/`：信源，按平台分文件夹。每个文件夹里：
  - 和文件夹同名的 md 是信源清单，只放信源；
  - 其他 md 放这类信源的方法、规则和调研。
- `docs/source-discovery.md`：怎么找全一家公司的官网来源。
- `docs/source-screening-criteria.md`：信源筛选标准。
- `docs/research/`：调研资料，比如同类项目调研。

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

- **官网**（`docs/sources/official-sites/official-sites.md`）：模型公司官方发布的内容。
- **GitHub**（`docs/sources/github-huggingface/github-huggingface.md`）：社区做出来的 AI 工具和项目。模型和推理框架不在这里收，因为公司官网会宣发。

## GitHub 收什么

收 6 类：agent 与框架、编程 agent / harness、skill 与插件、MCP、提示词、AI 应用与工具。

- 每一类都分两部分：盯固定名单的新版本，以及发现新走热的项目。
- 发现新项目的方法见 `docs/sources/github-huggingface/discover-new-projects.md`。
- 只收新版本和新项目，不收日常的代码提交。

## 默认收集的对象是网页，不是 RSS

- **信源默认指网页**：人在浏览器里能看到的页面，比如博客、新闻页、更新日志、榜单、帖子。收集信息的默认做法是打开网页去看。
- **有 RSS 更好，但只是加分项**：信源正好有 RSS、API 这类现成接口时，可以用来让抓取更省事、更稳定。没有也不影响这个信源该不该收。
- **不要围绕 RSS 来想问题**：
  - 选信源、评估信源时，看的是内容值不值得收，不要先问"有没有 RSS"。
  - 讨论方案、写文档时，以网页为主线来描述，RSS 只作为可选的优化手段。
  - 不要因为一个信源没有 RSS，就降低它的优先级，或者不收。

## 整理 official-sites.md 的流程

往 `docs/sources/official-sites/official-sites.md` 里添加或更新一家公司时，按这个顺序做，动手前先读对应文档：

1. 找全候选来源：按 `docs/source-discovery.md` 的步骤找。
2. 筛选：按 `docs/source-screening-criteria.md` 筛，列出选中清单和放弃清单。
3. 把选中的来源写进 `docs/sources/official-sites/official-sites.md` 里这家公司的小节。
