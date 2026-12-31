# 六家新闻媒体的浏览器补采

在项目根目录给 Codex 或 Claude Code 同一句话就能开始。

> 按 news-chrome 流程增量补采六家媒体。先用本机 Chrome，受阻时按约定转用 Firefox。核对日期，与已有新闻去重入库。报告每家新增、合并、待核日期和未完成的栏目，注明哪些页换了浏览器。

两个客户端共用同一份栏目配置、提取脚本、数据库和断点。列表补采和原文复核都按[本机浏览器约定](../../browser-rules.md#仅新闻网站在-chrome-受阻时转用-firefox)选浏览器。由当前 agent 操作浏览器，`./news news-chrome` 的命令名不变，程序不会自动切换。换电脑后按 [README](../../../README.md) 安装，运行 `./news doctor`，再检查浏览器授权。续采旧数据时沿用原来的数据目录，包括采集库、筛选库和未完成的列表文件。

## 1. 找到要补的栏目

```sh
./news news-chrome status
./news news-chrome plan
```

- 按 [各站收录范围和翻页规则](how-to-collect-news.md#用用户自己的-chrome) 执行。媒体编号是 `bloomberg reuters wsj ft nyt wapo`。单站或补指定日期可用 `./news news-chrome plan --site wsj --since 2026-12-20 --until 2026-12-23`。日期含首尾，路透用 UTC，FT 用伦敦时间，其他四家用纽约时间。首次默认昨天到今天，之后重查最后完成的那天，防止漏掉晚发稿。
- [配置](../../../config/news-chrome.toml)给出栏目与逐日档案。`search` 是 Google News 查漏起点，按各站规则追加主题和相关机构。[彭博新闻地图](how-to-collect-news.md#bloomberg-采集流程)用于列表后的补漏，不单列断点。回媒体原站确认原址和日期，搜索摘要、索引时间和网址日期只能作线索。
- 需要一起更新常规订阅时，可先运行 `./news news-text --site bloomberg --site reuters --site wsj --site ft --site nyt --site wapo --site techmeme`。Techmeme 按原有规则覆盖整个新闻清单。只做六家补采可跳过这条命令。`gather --channel news` 不执行浏览器补采。

## 2. 在本机浏览器读取列表

先用本机 Chrome。Codex 用 Chrome DevTools MCP（连不上时不回退内置 Browser Use，否则会拦纽约时报），Claude Code 用 Claude in Chrome。两个浏览器都只读，同站两次开页至少间隔 10 秒，换浏览器也要算上前一次。按[约定](../../browser-rules.md)处理验证和访问限制。补采或复核结束时，自己新开的标签页中只保留仍需手动人机验证的页面，其余关闭。

### 用 Firefox 续采

1. **确认能读用户的窗口。** 符合[切换条件](../../browser-rules.md#仅新闻网站在-chrome-受阻时转用-firefox)时，选用获准的桌面操作工具或已连接用户配置的 Firefox 工具。Chrome DevTools 和 Claude in Chrome 都不能控制 Firefox。调试工具若另开独立配置，改用桌面工具选中用户日常使用的普通窗口，核对地址和可见内容。[本机试读](../../research/browser-collection.md#2026-12-24-firefox-复测路透科技栏目)用的是 Firefox Developer Edition。不要复制 Cookie、安装或调整扩展。
2. **从中断处继续。** 保留 Chrome 已读的页面文件，按原来的媒体、栏目、日期范围在 Firefox 打开未读页。例如路透 Technology 的“加载更多”失效且网址不变，就在 Firefox 打开同一栏目，找到最后核对过的链接，接着读下一条。原文复核直接打开队列里的 `url`，按第 4 节做。
3. **合并两个浏览器的列表。** 在同一工作目录按页续编号，一起预览、去重和导入。程序对新收的浏览器补采记录统一标“本机 Chrome”，报告中单列 Firefox 实际读到的范围。栏目未读全时按第 3 节记 `partial` 和续采位置，等待人工验证才记 `blocked`。原文复核不改栏目进度。

### 读取栏目和档案

```sh
umask 077
root="$HOME/.local/share/my-ai-news/news-chrome"
mkdir -p "$root"
work=$(mktemp -d "$root/run-XXXXXX")
./news news-chrome script --site reuters --section ai
```

1. 按 `plan` 的 `urls` 打开对应栏目，核对页名和日期。每次翻页、展开或切换日期后再取一份，按页写到 `$work/page-001.json` 等文件。
   - **能执行脚本时**，在栏目页执行对应 `site` 和 `section` 的 `script` 输出。需要函数的工具用 `() => 表达式`，例如 Chrome DevTools 的 `evaluate_script`。只保留返回的 JSON，去掉工具外层说明。脚本只读可见卡片，不翻页、不发请求、不取正文。
   - **只能操作窗口时**，逐屏读可见卡片，用“复制链接”或辅助功能核实原文网址，按下方格式整理。两种方式共用相同的字段，不加 `browser` 字段。
2. 核对首尾、置顶、相邻标题和导语。混排时翻到整批都早于起点或列表结束。脚本若漏掉可见条目，按下方格式手工补。空结果、验证页、卡片缺失不能当成采完。保留原始文件和待核项在库外的工作目录，不保存正文、账号信息或整页 HTML。
3. 日期优先查列表时间、官方订阅、按日档案或原文标注。WSJ 补查 News Archive，FT 补查 News Feed，纽约时报和华盛顿邮报按日查 Site Map。只有日期就存日期，禁止编造时刻。相对时间可能跨日就留待核实。核对出的同一原文可另建一页输入，与原来的页面一起预览。

每份文件是一页或多页组成的数组。例如下列虚构条目只示意字段。

```json
{
  "site": "reuters", "section": "ai",
  "source": "https://www.reuters.com/technology/artificial-intelligence/",
  "seen": "2026-12-23T07:00:00Z",
  "items": [{
    "url": "https://www.reuters.com/technology/example-2026-12-22/",
    "title": "Example company publishes a new model",
    "lead": "The model is available to invited developers.",
    "published": "2026-12-22", "basis": "listing"
  }]
}
```

每条必填原文 `url` 和 `title`。可附可见导语 `lead` 和自己翻译的 `title_zh`。`published` 与 `basis` 同时给出或同时省略。依据用 `listing`、`feed`、`archive`、`article` 或 `relative`，最后一种另带可核验的 `marker` 如 `2 hours ago`。`seen` 和精确发布时间必须带时区。可选抽读字段 `access` 和 `evidence` 同时填写。不要传入正文。

## 3. 预览、去重和正式入库

```sh
./news news-chrome preview "$work"/page-*.json > "$work/preview.json"
# 按各站收录范围把要保留的 id 写入 $work/pick.txt，每行一个。
./news news-chrome import --dry-run --pick "$work/pick.txt" "$work"/page-*.json
./news news-chrome import --pick "$work/pick.txt" "$work"/page-*.json
./news news-chrome status
```

- 指定日期时在预览和两次导入里使用相同的 `--since`、`--until`。试跑可给每个子命令加相同的 `--data-dir 目录`。`--dry-run` 在内存副本里计算。只有文件已按范围选好时才用 `--all` 替代 `--pick 文件`。
- 输入按规范化原文网址合并，去掉跟踪参数、锚点和末尾斜线，与 RSS、Techmeme 复用 `news_articles`。已知链接也可以选，让新入口、导语或更准的时间补进旧记录。保留首次发现和已有正文。不同原文报道同一事件时分别保留。
- `added` 为新增，`merged` 为更新，`unchanged` 为无变化。读到的材料、原文链接和发现入口在 Web 的“新闻媒体 → 原始数据”里检查。只补采时记好下面的进度即可，不启动模型。
- `pending` 中缺日期的条目不入库。将对应的页面记录按输入格式保存在 `$work/pending.json`。`plan` 会列出历次 `pending_files`。续采时对照保存的页面记录复核原采集时段，和补到日期的页面一起预览，再按编号导入。整份核完后改名归档，保留原始文件。
- 按栏目分别记进度。下例为三种情况，用实际栏目、日期和位置替换。完成日只在覆盖该时段且已核对入库结果后记录。部分完成或验证中不推进完成日，第一次中断用 `--since` 记录原起点，之后 `plan` 会沿用。

```sh
./news news-chrome mark --site wsj --section archive --state done --until 2026-12-23
./news news-chrome mark --site ft --section news --state partial --since 2026-12-20 --cursor "Chrome 第 3 页空白，Firefox 已核对第 3 页，接第 4 页"
./news news-chrome mark --site reuters --section legal --state blocked --since 2026-12-20 --cursor "第 2 页等待用户验证"
```

## 4. 另外要求筛选和复核时

复核也先用 Chrome，受阻时[用 Firefox 续采](#用-firefox-续采)。只做原文复核时从 `queue` 开始，沿用同一条队列任务，不重跑初筛。

```sh
./news news-chrome screen --client codex
./news news-chrome queue
./news news-chrome review "$work/reviews.json"
```

初筛只选一个客户端。用 Claude Code 时把 `codex` 换成 `claude`，用本机 API 时换成 `local`。默认只处理六家最近七个 UTC 日的待判断文章，支持 `--site`、`--since` 和 `--limit`。与 [news-review](review.md) 共用新闻 V2 和筛选库。人工结论优先，材料或初筛变化后重新取任务。

完整的 `queue` 也包含暂停中的报道。日常复核先看 `./news daily todo`，有媒体等待人工验证时只执行其中“可继续复核”的命令。按[人工验证流程](../../daily-run.md#遇到人机验证)逐站登记和恢复。工具没有读页权限、网站拒绝访问、文章要求订阅时分别记明原因，没有验证控件就不要求用户点击。

刚打开时页面空白或只有两段和版权行，先在原页等内容稳定，再看正文中段、末段及后面的署名或更正。路透正文有时在普通文本块里，只数段落标签会漏掉。排除图注、推荐和广告后再判定可读范围。见[五家原文抽查](../../research/browser-collection.md#2026-12-27-五家原文加载过程和纽约时报订阅范围)。

- V2 只有 `need_more=true` 的报道进入队列。先列 `重点关注`，再列普通收录中需要补读的 `待核对` 任务。逐条查看 `check_points`，核实是否能读到末段及下方署名、版权行或相关阅读。手动验证先暂停，保留任务。材料充分的普通收录和略过项不进队列。
- 旧通用筛选的 `判断是否重点` 任务仍可用 `未打开` 和依据确认普通收录。V2 补读任务不能这样完成。
- `review` 输入 JSON 数组，每项原样带回任务里的 `id`、`version`、`url`，再填 `access`、`evidence`、`decision`、`summary`、`analysis`。`evidence` 写实际使用的浏览器和判断依据，例如“Chrome 加载不全，Firefox 可见末段、采编署名和新闻准则”。`decision` 选重点关注、普通收录、待核对或略过。读到文末才写完整概括，重点另用自己的话写解读。未打开时概括和解读都填空字符串。
- 只读到开头填 `仅开头`，最多概括开头。无正文填 `正文未核实`，概括留空。这两种都填待核对，解读留空，保留初筛结论。`queue --retry` 可以重查。浏览器正文只用于当场理解，绝不写入文件或转发全文。

### FT 原文复核

1. 原页加载稳定后仍空白、只见开头或出现 `BPC > open full article (app)` 时，先在同一浏览器打开这条指向 `app.ft.com` 的链接。提示条本身不能判定正文是否可读。没有提示条或重查上次未读全的稿件时，可用原文 `/content/<文章编号>` 对应的 `https://app.ft.com/content/<文章编号>`。同篇本轮只试一次，已读到文末的跳过。
2. [验证、登录、订阅和限流规则](../../browser-rules.md#仅新闻网站在-chrome-受阻时转用-firefox)对两个入口都有效。要求手动验证时按约定暂停。明确限制访问时停下，不换入口或浏览器重试。仅在没有访问限制且仍加载不全时，按约定考虑 Firefox。
3. App 会同时加载相邻文章。核对地址里的文章编号和目标标题，只读该标题下的正文，排除推荐卡、图注和相邻稿件。确认中段、末段以及后面的相关报道、评论或版权栏，再填 `读到文末`。仍不完整就按实际情况填 `仅开头` 或 `正文未核实`。
4. 重查用 `./news news-chrome queue --site ft --retry`，与上次未读全的记录按原文和版本核对，排除首次待读项。复核沿用队列里的 `id`、`version`、`url`，在 `evidence` 写明浏览器、FT App 和文末依据。App 链接只用于阅读，不另建新闻，不保存正文。
