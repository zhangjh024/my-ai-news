import argparse
from contextlib import nullcontext
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import sqlite3
import sys
from urllib.parse import urlsplit

from . import briefs, catalog
from .discussions import FORUMS
from .http import CollectionError


def run_collection(entries, args, parser):
    from .http import Client
    from .report import (file_differs, published_draft, published_on, render, report_path,
                         restore, save, saved_copy, status)
    from .schedule import due, missed_checks, preview, stopped_hosts
    from .state import DEFAULT_DIR, database, read_database, update

    directory = args.data_dir or DEFAULT_DIR

    def verify_report(db, day):
        if file_differs(db, directory, day):
            print(f"{day} 日报文件与出报副本不一致，原文件已保留。"
                  f"使用相同数据目录执行 ./news report --saved {day} 可查看原版。", file=sys.stderr)

    # Build query results inside a consistent snapshot, then close the
    # database before a pager or slow pipe can block the next collection.
    if args.command == "discussions":
        from .discussions import (lookup, render_discussions, render_repositories,
                                  render_text_posts, repository_evidence)
        now = datetime.now(timezone.utc)
        day = args.date or now.date() - timedelta(days=1)
        if day > now.date():
            parser.error("不能查未来的发帖日期")
        archive = None
        if not (args.github_links or args.text_posts):
            with read_database(directory) as db:
                if args.repositories:
                    archive = repository_evidence(db)
                    if not archive:
                        raise CollectionError("本地没有可供核对的 GitHub 或论文榜仓库")
                elif not db.execute("SELECT 1 FROM entries WHERE eligible_news(source,item) LIMIT 1").fetchone():
                    raise CollectionError("本地没有官网条目可供核对")
        posts = lookup(Client(), day)
        observed = datetime.now(timezone.utc)
        if args.text_posts:
            body = render_text_posts(day, posts, observed)
        elif args.repositories or args.github_links:
            body = render_repositories(archive, day, posts, observed)
        else:
            with read_database(directory) as db:
                body = render_discussions(db, entries, day, posts, observed)
        print(body, end="")
        return 0
    if args.command == "papers":
        from .papers import capture, render_papers
        connection = read_database if args.on else database
        with connection(directory) as db:
            day = args.on or capture(db, Client(), args.date)
            body = render_papers(db, day)
        print(body, end="")
        return 0
    if args.command == "github-search":
        from .github_search import capture, render_search
        if args.pages < 1:
            parser.error("--pages 至少为 1")
        connection = read_database if args.on else database
        with connection(directory) as db:
            day = args.on or capture(db, Client(), args.pages)
            body = render_search(db, day, everything=args.all)
        print(body, end="")
        return 0
    if args.command == "trending":
        from .trending import capture, render_daily
        connection = read_database if args.on else database
        with connection(directory) as db:
            day = args.on or capture(db, Client(), datetime.now(timezone.utc))
            body = render_daily(db, day)
        print(body, end="")
        return 0
    if args.command == "status":
        with read_database(directory) as db:
            body = status(db, entries)
        print(body, end="")
        return 0
    if args.command == "report":
        writing = args.save or args.restore is not None
        if writing and not (directory / "news.sqlite3").is_file():
            parser.error(f"没有采集库，请核对数据目录：{directory}")
        connection = database if writing else read_database
        draft = None
        with connection(directory) as db:
            now = datetime.now().astimezone()
            if args.saved:
                body = saved_copy(db, args.saved)
                if body is None:
                    draft = published_draft(db, directory, args.saved)
                    if draft is None:
                        raise ValueError(f"没有这一天的日报副本：{args.saved}")
                    body = draft["markdown"]
            elif args.published_on:
                body = published_on(db, entries, args.published_on)
            elif args.restore:
                body = str(restore(db, directory, args.restore)) + "\n"
                verify_report(db, args.restore)
            elif args.save:
                if not db.execute("SELECT 1 FROM runs LIMIT 1").fetchone():
                    parser.error("尚无采集记录，先运行 ./news collect")
                body = str(save(db, entries, directory, now)) + "\n"
                verify_report(db, now.date())
            else:
                draft = published_draft(db, directory)
                body = render(db, entries, now, verified_draft=draft)
        if draft is not None:
            print(f"{draft['day']} 日报已写出，待补登记。已核对文件和草稿，本次只读。", file=sys.stderr)
        print(body, end="")
        return 0

    active = [s for s in entries if s.rule]
    ids = {s.id for s in active}
    if missing := set(args.source) - ids:
        parser.error("未接入或未知的来源：" + ", ".join(sorted(missing)))
    selected = [s for s in active if not args.source or s.id in args.source]
    if not selected:
        parser.error("没有可采集的来源")
    skip = set(args.skip_host)
    if skip:
        hosts = {urlsplit(url).hostname for s in active
                 for url in (s.url, s.listing_url, s.feed, s.lead_feed) if url}
        if "cursor-blog" in ids:
            hosts.add("x.ai")  # First hop checked for existing SpaceXSI articles.
        if unknown := skip - hosts:
            parser.error("未知的域名，请核对后再采集：" + ", ".join(sorted(unknown)))
    if args.command == "run" and args.dry_run:
        if (directory.exists() or directory.is_symlink()) and not directory.is_dir():
            parser.error(f"不是数据目录：{directory}")
        path = directory / "news.sqlite3"
        with (read_database(directory) if path.exists() or path.is_symlink() else nullcontext()) as db:
            plan = preview(db, directory, selected, datetime.now(), args.hour, args.interval)
        print(plan)
        if skip:
            print("本次指定跳过 · " + "、".join(sorted(skip)) + "。涉及的待采集请求将标为未核实。")
        return 0
    client = Client(browser=args.browser, official=True)
    if skip:
        client.skip_hosts(skip, explicit=True)
    failed = False
    with database(directory) as db:
        write_report = False
        if args.command == "run":
            started = datetime.now()
            client.skip_hosts(stopped_hosts(db, started, args.hour, args.interval))
            selected, write_report, failures = due(db, selected, started, args.hour, args.interval)
            if started.hour >= args.hour and not (directory / report_path(started.date())).is_file():
                write_report = True
            for sid, note in failures.items():
                print(f"{sid} 本时段仍有失败，未重试。{note}", file=sys.stderr, flush=True)
            failed = bool(failures)
        print(f"本轮 {len(selected)} 个来源，清单共 {len(entries)} 个，尚未接入 {len(entries) - len(active)} 个")
        for source in selected:
            now = datetime.now(timezone.utc).isoformat(timespec="seconds")
            result = update(db, source, client, now)
            if result.status in ("error", "partial"):
                failed = True
                label = "失败" if result.status == "error" else f"部分失败，保留 {result.count} 条"
                print(f"{source.id} {label}，{result.note}", file=sys.stderr, flush=True)
                continue
            title = "首次建基线" if result.status == "baseline" else "检查完成"
            print(f"{source.id} {title}，保留 {result.count}，新增 {result.new}，"
                  f"修订 {result.revised}，待核对 {result.review}。{result.note}", flush=True)
            for item in result.preview:
                print(f"  {item.date_label}  {item.title}  {source.reader_url(item.url)}", flush=True)
        if write_report:
            gaps = missed_checks(db, directory, active, started, args.hour, args.interval)
            print(save(db, entries, directory, datetime.now().astimezone(), scheduled=started,
                       schedule_note=gaps))
        if args.command == "run" and started.hour >= args.hour:
            verify_report(db, started.date())
    return int(failed)


def main() -> int:
    parser = argparse.ArgumentParser(prog="./news", description="AI 信息采集")
    commands = parser.add_subparsers(dest="command", required=True)
    doctor = commands.add_parser("doctor", help="检查本机环境、AI 客户端、可选工具和信源配置，不采集")
    doctor.add_argument("--data-dir", type=Path, help="要检查的数据目录，默认检查日常使用的目录")
    web = commands.add_parser("web", help="在本机浏览原始数据和筛选结果，不联网采集")
    web.add_argument("--data-dir", type=Path, help="采集库和筛选库所在的目录")
    web.add_argument("--port", type=int, default=8765, help="本机端口，默认 8765")
    web.add_argument("--no-translate", action="store_true", help="只读已有译文，不在后台生成新译文")
    briefs.add_commands(commands)
    translate = commands.add_parser("translate", help="离线翻译阅读页的英文标题和导语")
    translate.add_argument("--data-dir", type=Path, help="采集库和翻译缓存所在的目录")
    translate.add_argument("--install-model", type=Path, metavar="FILE", help="校验并安装本机 Argos 英译中模型包")
    translate.add_argument("--limit", type=int, help="本次最多翻译的不同文本数")
    translate.add_argument("--retry", action="store_true", help="同时重试之前未通过检查的译文")
    sources = commands.add_parser("sources", help="列出信源和接入状态")
    actions = sources.add_mutually_exclusive_group()
    actions.add_argument("--write", action="store_true", help="按配置生成官网清单")
    actions.add_argument("--check", action="store_true", help="检查清单与配置一致")
    status = commands.add_parser("status", help="只读查看各来源最近采集结果与发布日期覆盖")
    status.add_argument("--data-dir", type=Path, help="与采集命令使用同一个目录")
    audit = commands.add_parser("audit", help="按日期或关键词只读复核官网订阅中被分类筛掉的条目")
    audit.add_argument("--source", required=True, help="一个使用分类筛选的官网订阅 ID")
    audit.add_argument("--published-on", type=date.fromisoformat, metavar="YYYY-MM-DD",
                       help="在当前订阅页按发布日期复核，带时区的时间换算到 UTC")
    audit.add_argument("--contains", help="在标题和订阅文字中查找，不区分大小写")
    audit.add_argument("--whole-word", action="store_true", help="只匹配两侧不紧邻英文字母、数字或下划线的词")
    wechat = commands.add_parser("wechat", help="只读核对一个公众号的公开订阅，不访问微信正文")
    wechat.add_argument("--account", required=True, help="公众号清单里的完整名称")
    discussions = commands.add_parser("discussions", help="核对 Hacker News 主帖引用的本地官网原文")
    match = discussions.add_mutually_exclusive_group()
    match.add_argument("--repositories", action="store_true", help="改查主帖链接匹配的 GitHub 和论文榜仓库")
    match.add_argument("--github-links", action="store_true", help="列出主帖直接链接的 GitHub 项目和事件，无需本地库")
    match.add_argument("--text-posts", action="store_true", help="列出未给出主帖外链的讨论，不打开评论区，无需本地库")
    discussions.add_argument("--date", type=date.fromisoformat, metavar="YYYY-MM-DD",
                             help="联网查询指定 UTC 发帖日，默认前一天")
    discussions.add_argument("--data-dir", type=Path, help="已有官网采集库所在目录")
    thread = commands.add_parser("thread", help="只读核对一个讨论页里主帖和回复中的 GitHub 链接")
    thread.add_argument("--site", choices=("hn", "v2ex", *FORUMS), default="hn", help="默认 Hacker News")
    thread.add_argument("--id", required=True, type=int, help="主帖编号")
    thread.add_argument("--comments-on", type=date.fromisoformat, metavar="YYYY-MM-DD",
                        help="仅 Hacker News，按 UTC 日期只查本页当天的评论")
    models = commands.add_parser("models", help="只读抽查 Hugging Face 热门模型的量化关系")
    models.add_argument("--rank", type=int, action="append", help="首页名次，可重复指定，最多三项，默认前三")
    commands.add_parser("hf-blog", help="只读核对 Hugging Face 博客首页的署名")
    bench = commands.add_parser("terminal-bench", help="只读核对 Terminal-Bench 首页当前显示的成绩")
    bench.add_argument("--browser", action="store_true", help="使用未登录的 Chrome 等待成绩表显示")
    skills = commands.add_parser("skills", help="只读核对 skills.sh Trending 的可见项和折叠项")
    skills.add_argument("--name", help="按完整技能名称查不同来源，默认看前十项")
    papers = commands.add_parser("papers", help="单独核对 Hugging Face 每日论文榜")
    papers.add_argument("--data-dir", type=Path, help="本地状态目录")
    paper_mode = papers.add_mutually_exclusive_group()
    paper_mode.add_argument("--date", type=date.fromisoformat, metavar="YYYY-MM-DD",
                            help="联网核对指定榜单日，默认只检查榜单首页")
    paper_mode.add_argument("--on", type=date.fromisoformat, metavar="YYYY-MM-DD",
                            help="只读回看本地已有的指定榜单日")
    trending = commands.add_parser("trending", help="保存或查看独立的 GitHub 日榜快照")
    trending.add_argument("--data-dir", type=Path, help="本地状态目录")
    trending.add_argument("--on", type=date.fromisoformat, metavar="YYYY-MM-DD",
                          help="只读查看指定 UTC 观察日的已有快照")
    search = commands.add_parser("github-search", help="独立试查近期新建、超过 100 星的公开仓库")
    search.add_argument("--data-dir", type=Path, help="本地状态目录")
    search_mode = search.add_mutually_exclusive_group()
    search_mode.add_argument("--pages", type=int, default=2,
                             help="搜索接口用不了、改读网页时的页数上限，默认 2 页")
    search_mode.add_argument("--on", type=date.fromisoformat, metavar="YYYY-MM-DD",
                             help="只读查看指定 UTC 观察日的已有搜索快照")
    search.add_argument("--all", action="store_true", help="列出全部仓库，默认只列今天第一次出现的和涨得快的")
    news_text = commands.add_parser("news-text", help="按新闻清单试读各家文章正文并存档，供后续判断，不出报")
    news_text.add_argument("--data-dir", type=Path, help="本地状态目录，试跑请用临时目录")
    news_text.add_argument("--site", action="append", help="只读指定网站 ID，可重复，默认全部")
    news_text.add_argument("--limit", type=int, default=5, help="每家每次最多新读几篇文章页，默认 5")
    news_text.add_argument("--keep-pages-days", type=int, default=14, help="原始网页保留天数，默认 14")
    news_text.add_argument("--since", type=date.fromisoformat, metavar="YYYY-MM-DD",
                           help="与 --export 一起用，只导出这天及以后首次存下的")
    text_mode = news_text.add_mutually_exclusive_group()
    text_mode.add_argument("--replay", action="store_true", help="不联网，用存下的原始网页按现有规则重新提取")
    text_mode.add_argument("--summary", action="store_true", help="不联网，按网站看已存文章的完整度")
    text_mode.add_argument("--export", action="store_true", help="不联网，每行输出一篇已存文章的 JSON")
    x_task = commands.add_parser("x-task", help="从 X 清单生成独立的只读任务，不联网")
    x_task.add_argument("--handle", action="append", required=True, help="清单中的 X 账号，可重复")
    x_task.add_argument("--date", type=date.fromisoformat, help="已结束的 UTC 发帖日，默认昨天")
    x_task.add_argument("--output", type=Path, required=True, help="新建的任务目录")
    probe = commands.add_parser("x-build-probe", help="单独实测 Grok Build Auto 和 XSearch，不写库")
    probe.add_argument("--task", type=Path, required=True, help="x-task 创建的目录")
    probe.add_argument("--timeout", type=int, default=180, help="等待秒数，默认 180")
    discover = commands.add_parser("x-discover", allow_abbrev=False,
                                   help="用 Grok Bot 和 Build 独立搜索近 48 小时英文 X 帖，合并去重，不写库")
    action = discover.add_mutually_exclusive_group(required=True)
    action.add_argument("--check", action="store_true", help="离线检查 Webhook、已核对的例程版本和 Build 路径")
    action.add_argument("--preview", action="store_true", help="仅显示两个入口共用的搜索提示词")
    action.add_argument("--record-bot-rule", type=Path, metavar="FILE", help="离线核对从 Bot 读回的例程并登记版本")
    action.add_argument("--once", metavar="NAME", help="新任务，Bot 和 Build 各提交一次，消耗 Grok 额度")
    action.add_argument("--verify", metavar="NAME", help="离线核对已有任务并合并结果，不重发")
    discover.add_argument("--timeout", type=int, metavar="秒", help="两端共用的超时秒数，提交默认 1500 且需大于 0，复核默认 0")
    community = commands.add_parser("community-review", help="对社区初筛结果补正文、复核并保留前后判断")
    community.add_argument("--data-dir", type=Path)
    community.add_argument("--since", type=date.fromisoformat, help="起始日，默认含今天的七个 UTC 日")
    community.add_argument("--channel", action="append", dest="channels",
                           choices=("hn", "reddit", "linuxdo", "forum", "jike", "v2ex", "producthunt"))
    community.add_argument("--status", action="store_true", help="只读查看复核进度")
    community.add_argument("--collect-only", action="store_true", help="只补正文，不调用模型")
    community.add_argument("--offline", action="store_true", help="不请求信源，只使用已采材料，仍可调用模型")
    community.add_argument("--include-flagged", action="store_true", help="也复核其他标签中标为需要补材料的模型判断")
    community.add_argument("--bodies", action="append", type=Path, default=[], help="导入浏览器核对的正文 JSON，可重复")
    community.add_argument("--tasks", type=Path, help="导出待补清单，配合 --collect-only 使用可避免调用模型")
    community.add_argument("--client", choices=("codex", "claude", "local"), default="codex")
    community.add_argument("--limit", type=int, help="限制每阶段处理的条数")
    review = commands.add_parser("github-review", help="筛选已采集的 GitHub 日榜和搜索结果，生成阅读页标题和概括")
    review.add_argument("--on", type=date.fromisoformat, metavar="YYYY-MM-DD", help="UTC 观察日，默认最近一次成功采集日")
    review.add_argument("--status", action="store_true", help="只看已有结果和待处理数量，不调用模型")
    review.add_argument("--limit", type=int, help="限制本次交给模型的项目数，不限制规则预筛")
    review.add_argument("--recheck", metavar="OWNER/REPO", action="append", help="只复核指定仓库已有的模型判断，可重复")
    review.add_argument("--data-dir", type=Path, help="与 gather 使用同一目录")
    papers_ai = commands.add_parser("paper-review", help="用完整原始摘要初筛 HF 每日论文，只解读重点论文")
    papers_ai.add_argument("--on", type=date.fromisoformat, metavar="YYYY-MM-DD", help="上榜日，默认最新一期")
    papers_ai.add_argument("--stage", choices=("screen", "analysis", "both"), default="both", help="初筛、解读或依次处理")
    papers_ai.add_argument("--client", choices=("codex", "claude"), help="默认 Codex Astra medium")
    papers_ai.add_argument("--limit", type=int, help="每阶段最多处理的论文数")
    papers_ai.add_argument("--data-dir", type=Path, help="与 gather 使用同一目录")
    action = papers_ai.add_mutually_exclusive_group()
    action.add_argument("--status", action="store_true", help="只读进度，不调用模型")
    action.add_argument("--failures", action="store_true", help="只读该期校验失败历史，含补跑前的失败，可按 --stage 筛选")
    action.add_argument("--recheck", metavar="ID", help="按 --stage 重做一篇论文")
    action.add_argument("--show", metavar="ID", help="导出可人工修正的 JSON，默认初筛，解读用 --stage analysis")
    action.add_argument("--correct", type=Path, metavar="FILE", help="追加人工修正，文件来自 --show，仅修改 result")
    official_ai = commands.add_parser("official-review", help="用标题和导语初筛官网文章，写出中文标题和介绍")
    official_ai.add_argument("--since", type=date.fromisoformat, metavar="YYYY-MM-DD",
                             help="处理这天起发布或新发现的文章，按 UTC 计日，默认最近 7 天")
    official_ai.add_argument("--client", choices=("codex", "claude"),
                             help="默认 Claude Sonnet 5.6 high，Codex 用 Astra medium")
    official_ai.add_argument("--limit", type=int, help="最多处理的文章数，先处理最新的")
    official_ai.add_argument("--data-dir", type=Path, help="与 gather 使用同一目录")
    action = official_ai.add_mutually_exclusive_group()
    action.add_argument("--status", action="store_true", help="只看各档数量，不调用模型")
    action.add_argument("--list", action="store_true", dest="listing", help="列出已有结果的标题、介绍和理由，不调用模型")
    action.add_argument("--failures", action="store_true", help="列出没通过校验的记录，不调用模型")
    action.add_argument("--recheck", metavar="ID", help="重新初筛一篇，编号见 --list")
    gather = commands.add_parser("gather", help="统一采集多个渠道，分开保存原始出处，不出报")
    gather.add_argument("--review", action="store_true", help="单独采集 official、github 或 papers 后接着筛选")
    for action in (review, gather):
        action.add_argument("--readme", action="store_true",
                            help="补采并复核初筛入选或模型看不出的 GitHub 项目，gather 需同时加 --review")
        action.add_argument("--client", choices=("codex", "claude"), help="指定筛选使用的本机订阅客户端")
    channels = ("official", "github", "wechat", "hn", "v2ex", "reddit", "papers", "hf-blog")
    available = (*channels, "skills", "terminal-bench", "models", "jike", "news", "forum", "x", "linuxdo",
                 "producthunt", "arena")
    gather.add_argument("--channel", action="append", choices=available,
                        help="只采指定渠道，可重复，默认采 " + "、".join(channels))
    gather.add_argument("--source", action="append", help="限制官网采集到指定来源 ID，可重复")
    gather.add_argument("--github-pages", type=int, choices=(1, 2), default=2,
                        help="GitHub 搜索接口用不了、改读网页时的页数上限，默认 2 页")
    gather.add_argument("--check-repo", metavar="OWNER/NAME",
                        help="在 github 渠道另核对一个已由社区主帖直接链接的公开项目首页")
    gather.add_argument("--account", action="append", help="公众号清单中的完整名称，可重复，默认采清单里一级和二级的号")
    gather.add_argument("--forum", action="append", choices=("google", "grok"),
                        help="forum 渠道只采指定论坛，可重复，默认 Google AI 开发者论坛和 Grok 社区论坛")
    gather.add_argument("--circle", action="append", help="社区清单中的即刻圈子全名，可重复，默认 AI探索站")
    x_mode = gather.add_mutually_exclusive_group()
    x_mode.add_argument("--x-build", action="store_true", help="通过已登录的 Grok Build CLI 在 Auto 模式收集 X")
    x_mode.add_argument("--x-bot", action="store_true", help="通过 macOS 的 Grok Bot 专用对话收集 X")
    gather.add_argument("--x-handle", action="append", help="要查的 X 清单账号，可重复")
    gather.add_argument("--x-date", type=date.fromisoformat, help="X 发帖日，默认上个完整 UTC 日")
    gather.add_argument("--x-task", type=Path, help="已有任务目录，仅读回复，不重新提交")
    gather.add_argument("--x-timeout", type=int, metavar="秒", help="最长等待时间，Grok 默认 180 秒，文件默认立即读取")
    gather.add_argument("--hn-date", type=date.fromisoformat, metavar="YYYY-MM-DD",
                        help="仅查该 UTC 发帖日的 Hacker News，默认查最近两个完整 UTC 日")
    gather.add_argument("--linuxdo-file", type=Path, metavar="FILE",
                        help="agent 在浏览器里读 Linux.do 当天热门后写出的 JSON 文件，只做校验和入库")
    gather.add_argument("--producthunt-file", type=Path, metavar="FILE",
                        help="agent 在浏览器里读 Product Hunt 某天全部发布榜后写出的 JSON 文件")
    gather.add_argument("--arena-file", type=Path, metavar="FILE",
                        help="agent 在浏览器里读 Arena 各子榜后写出的 JSON 文件")
    gather.add_argument("--subreddit", action="append", metavar="NAME",
                        help="要采的 subreddit，不带 r/，可重复，默认采社区清单里列出的")
    gather.add_argument("--reddit-date", type=date.fromisoformat, metavar="YYYY-MM-DD",
                        help="Reddit 的 UTC 发帖日，默认回看前三个完整日")
    gather.add_argument("--papers-date", type=date.fromisoformat, metavar="YYYY-MM-DD",
                        help="只查这一个上榜日的每日论文，默认查首页显示的榜单")
    gather.add_argument("--check-paper-repo", metavar="ID",
                        help="另核对本地这篇论文和 GitHub 新仓库搜索结果是否双向关联")
    gather.add_argument("--data-dir", type=Path, help="本地采集目录")
    shortlist = commands.add_parser("shortlist", help="只读查看跨平台去重、筛选依据和全部出处")
    shortlist.add_argument("--data-dir", type=Path, help="与 gather 使用同一目录")
    shortlist.add_argument("--since", type=date.fromisoformat, metavar="YYYY-MM-DD",
                           help="起始日，默认最近七个 UTC 日，含当天")
    shortlist.add_argument("--new-since", metavar="TIME",
                           help="在日期范围内，只看从该时刻起本地首次见到的组，须含时区")
    shortlist.add_argument("--channel", action="append", choices=available,
                           help="仅看包含指定渠道的事件，保留其他出处，可重复")
    shortlist.add_argument("--cross-platform", action="store_true", help="仅看跨渠道关联的事件")
    shortlist.add_argument("--level", choices=("selected", "priority", "keep", "review", "skip", "all"),
                           default="selected", help="默认优先和保留，all 可查看全部判定")
    shortlist.add_argument("--limit", type=int, help="只显示排序后的前若干组")
    shortlist.add_argument("--json", action="store_true", help="输出含原始标题、地址、指标的 JSON")
    judge = commands.add_parser("judge", help="第一遍判断：交给 Claude Code 或 Codex 一次跑完，或导出素材再导入结果")
    judged = ("official", "wechat", "x", "news", "hn", "v2ex", "reddit", "linuxdo", "jike", "forum", "producthunt",
              "github", "hf-blog", "models", "papers")
    actions = judge.add_subparsers(dest="action", required=True)
    ran = actions.add_parser("run", help="一条命令判断全部待判断的条目，同时写中文标题，不含有专项初筛的官网、GitHub 和论文")
    ran.add_argument("--client", choices=("codex", "claude"),
                     help="默认 Claude Sonnet 5.6 high，Codex 用 Astra medium")
    ran.add_argument("--limit", type=int, metavar="N", help="本次最多判断 N 条，先处理最新的")
    given = actions.add_parser("export", help="把还没有判断的条目连同素材写成文件，命中规则预筛的直接记进筛选库")
    given.add_argument("--output", type=Path, required=True, metavar="FILE",
                       help="导出文件，含公众号和新闻正文，请放在仓库以外")
    given.add_argument("--per-channel", type=int, metavar="N", help="每个渠道最多抽 N 条，用来小批量试跑")
    given.add_argument("--limit", type=int, metavar="N", help="本次最多导出 N 条")
    given.add_argument("--again", action="store_true", help="已有判断的条目也导出，用来重判或对比")
    taken = actions.add_parser("import", help="校验判断结果并写进筛选库，通不过的行拒收并说明原因")
    taken.add_argument("file", type=Path, help="按 docs/processing.md 写的 JSONL 结果文件")
    taken.add_argument("--export-file", type=Path, metavar="FILE", help="导出文件换了位置时指定，默认用导出时的路径")
    state = actions.add_parser("status", help="按渠道看已判断、待判断和素材已变的条数")
    listed = actions.add_parser("show", help="列出生效的判断，含被略过的条目和理由")
    listed.add_argument("--label", action="append", choices=("V", "L", "E", "M", "A", "O", "?"),
                        help="只看指定标签，可重复")
    listed.add_argument("--limit", type=int, help="只显示前若干条")
    listed.add_argument("--json", action="store_true", help="输出 JSON")
    for action in (ran, given, state, listed):
        action.add_argument("--since", type=date.fromisoformat, metavar="YYYY-MM-DD",
                            help="起始日，默认最近七个 UTC 日，含当天")
        action.add_argument("--channel", action="append", choices=judged, help="只处理指定渠道，可重复")
    for action in (ran, given, taken, state, listed):
        action.add_argument("--data-dir", type=Path, help="与 gather 使用同一目录")
    collect = commands.add_parser("collect", help="采集并保存增量，首次只建基线")
    collect.add_argument("--source", action="append", default=[], help="限制到指定信源 ID，可重复")
    collect.add_argument("--data-dir", type=Path, help="本地状态目录，试跑请用临时目录")
    run = commands.add_parser("run", help="检查本地时段，只做本次到期的采集和出报")
    run.add_argument("--dry-run", action="store_true", help="只读预检当前时段的采集与出报状态，不联网")
    run.add_argument("--data-dir", type=Path, help="本地状态目录")
    run.add_argument("--hour", type=int, choices=range(24), default=8, help="本地出报小时，默认 8")
    run.add_argument("--interval", type=int, choices=(1, 2, 3, 4, 6, 8, 12, 24), default=6,
                     help="采集间隔小时数，默认 6")
    run.set_defaults(source=[])
    for command in (collect, run, gather):
        command.add_argument("--skip-host", action="append", default=[], type=str.lower, metavar="HOST",
                             help="跳过已知受限的完整主机名，记录未核实，可重复指定")
        command.add_argument("--browser", action="store_true",
                             help="用临时 Chrome 会话加载配置的动态栏目，需要安装 playwright")
    report = commands.add_parser("report", help="预览尚未出报的消息")
    report.add_argument("--data-dir", type=Path, help="与采集命令使用同一个目录")
    mode = report.add_mutually_exclusive_group()
    mode.add_argument("--save", action="store_true", help="保存并登记当天日报，同一天只出一次")
    mode.add_argument("--saved", type=date.fromisoformat, metavar="YYYY-MM-DD",
                      help="只读查看指定日期出报时保存的原始副本")
    mode.add_argument("--restore", type=date.fromisoformat, metavar="YYYY-MM-DD",
                      help="从本机采集库补回丢失的日报文件，不覆盖已有文件")
    mode.add_argument("--published-on", type=date.fromisoformat, metavar="YYYY-MM-DD",
                      help="按标注的发布日期回看本地记录，不登记出报")
    args = parser.parse_args()
    try:
        if args.command == "doctor":
            from .doctor import check
            return check(args.data_dir)
        if args.command == "briefs":
            print(briefs.execute(args))
            return 0
        if args.command == "translate":
            from . import reader_zh
            from .state import DEFAULT_DIR
            from .web import Library
            if args.install_model:
                reader_zh.install(args.install_model)
                print("本机英译中模型已就绪")
                return 0
            if args.limit is not None and args.limit < 1:
                raise ValueError("--limit 必须大于零")
            directory = args.data_dir or DEFAULT_DIR
            library = Library(directory)
            if library.cache_error:
                raise ValueError(library.cache_error)
            pending = reader_zh.pending(library.entries.values(), library.translations, retry=args.retry)
            done = reader_zh.populate(directory, pending[:args.limit], retry=args.retry,
                                      progress=lambda n, total: print(f"中文阅读缓存 {n}/{total}", flush=True))
            cache = reader_zh.read_cache(directory)
            missing = len(reader_zh.pending(library.entries.values(), cache))
            fallback = len(reader_zh.pending(library.entries.values(), cache, retry=True)) - missing
            print(f"本次处理 {done} 段，未处理 {missing} 段，另有 {fallback} 段保留原文")
            return 0
        if args.command == "web":
            from .state import DEFAULT_DIR
            from .web import serve
            return serve(args.data_dir or DEFAULT_DIR, args.port, translate=not args.no_translate)
        if args.command == "x-task":
            from .x_posts import create
            task = create(args.output, args.handle, args.date)
            print(task.prompt(), end="")
            return 0
        if args.command == "x-build-probe":
            from .grok_build import probe as probe_build
            probe_build(args.task, args.timeout)
            return 0
        if args.command == "x-discover":
            from .x_discover import execute
            return execute(args)
        if args.command == "community-review":
            from .community_review import execute
            from .state import DEFAULT_DIR
            print(execute(args.data_dir or DEFAULT_DIR, since=args.since, channels=args.channels,
                          status=args.status, collect_only=args.collect_only, offline=args.offline,
                          bodies=args.bodies, tasks=args.tasks, client=args.client, limit=args.limit,
                          include_flagged=args.include_flagged))
            return 0
        if args.command == "paper-review":
            from .paper_review import execute
            from .state import DEFAULT_DIR
            print(execute(args.data_dir or DEFAULT_DIR, on=args.on, status=args.status, client=args.client,
                          stage=args.stage, limit=args.limit, recheck=args.recheck, show=args.show,
                          correct=args.correct, failures=args.failures))
            return 0
        if args.command == "official-review":
            from .official_review import execute
            from .state import DEFAULT_DIR
            print(execute(args.data_dir or DEFAULT_DIR, since=args.since, client=args.client, limit=args.limit,
                          recheck=args.recheck, status=args.status, listing=args.listing, failures=args.failures))
            return 0
        if args.command == "github-review":
            from .github_review import execute
            from .state import DEFAULT_DIR
            print(execute(args.data_dir or DEFAULT_DIR, on=args.on, status=args.status,
                          client=args.client, limit=args.limit, recheck=args.recheck, readme=args.readme))
            return 0
        if args.command == "gather":
            from .gather import gather as collect_channels
            if args.readme and not args.review:
                raise ValueError("gather 使用 --readme 时需要加 --review")
            if args.client and not args.review:
                raise ValueError("gather 使用 --client 时需要加 --review")
            if args.review and args.channel not in (["official"], ["github"], ["papers"]):
                raise ValueError("--review 只用于单独采集 --channel official、github 或 papers")
            if args.readme and args.channel != ["github"]:
                raise ValueError("--readme 只用于单独采集 --channel github")
            sources = catalog.load() if not args.channel or "official" in args.channel else []
            result = collect_channels(args, sources, channels)
            if args.review and args.channel == ["official"]:
                from .official_review import execute
                from .state import DEFAULT_DIR
                # One unreachable site must not hold back the articles read from the others.
                print(execute(args.data_dir or DEFAULT_DIR, client=args.client))
                return result
            if args.review and not result and args.channel == ["papers"]:
                from .paper_review import execute
                from .state import DEFAULT_DIR
                print(execute(args.data_dir or DEFAULT_DIR, on=args.collected_papers_day, client=args.client))
                return result
            if args.review and not result:
                from .github_review import execute
                from .state import DEFAULT_DIR
                print(execute(args.data_dir or DEFAULT_DIR, client=args.client))
                if args.readme:
                    print(execute(args.data_dir or DEFAULT_DIR, client=args.client, readme=True))
            return result
        if args.command == "shortlist":
            from .shortlist import render, select
            from .state import DEFAULT_DIR, read_database
            with read_database(args.data_dir or DEFAULT_DIR) as db:
                result = select(db, catalog.load(), datetime.now(timezone.utc).date(), since=args.since,
                                channels=args.channel, level=args.level, limit=args.limit,
                                new_since=args.new_since, cross_platform=args.cross_platform)
            print(render(result, as_json=args.json))
            return 0
        if args.command == "judge":
            from .judge import main as judge_items
            return judge_items(args)
        if args.command == "skills":
            from .http import Client
            from .skills import check
            print(check(Client(), args.name), end="")
            return 0
        if args.command == "terminal-bench":
            from .http import Client
            from .terminal_bench import check
            print(check(Client(browser=args.browser)), end="")
            return 0
        if args.command == "hf-blog":
            from .hf_blog import check
            from .http import Client
            print(check(Client()), end="")
            return 0
        if args.command == "models":
            from .http import Client
            from .models import check
            print(check(Client(), args.rank or [1, 2, 3]), end="")
            return 0
        if args.command == "thread":
            from .discussions import forum_links, thread_links, v2ex_links
            from .http import Client
            if args.comments_on is not None:
                if args.site != "hn":
                    parser.error("--comments-on 只适用于 Hacker News")
                if args.comments_on > datetime.now(timezone.utc).date():
                    parser.error("不能查未来的评论日期")
            if args.site in FORUMS:
                result = forum_links(Client(), args.id, args.site)
            elif args.site == "v2ex":
                result = v2ex_links(Client(), args.id)
            else:
                result = thread_links(Client(), args.id, comments_on=args.comments_on)
            print(result, end="")
            return 0
        if args.command == "wechat":
            from .http import Client
            from .wechat import check
            print(check(Client(), args.account), end="")
            return 0
        if args.command == "news-text":
            from .news_text import main as read_news_text
            return read_news_text(args, parser)
        independent = (args.command in ("trending", "github-search", "papers")
                       or (args.command == "report" and (args.restore or args.saved))
                       or (args.command == "discussions" and
                           (args.repositories or args.github_links or args.text_posts)))
        entries = [] if independent else catalog.load()
        if args.command == "audit":
            from .audit import check
            from .http import Client
            if args.contains is None and (args.published_on is None or args.whole_word):
                audit.error("请指定 --published-on 或 --contains，--whole-word 需要 --contains")
            source = next((s for s in entries if s.id == args.source), None)
            if not source:
                parser.error(f"未知信源 {args.source}")
            print(check(Client(official=True), source, args.contains, whole_word=args.whole_word,
                        published_on=args.published_on), end="")
            return 0
        if args.command in ("collect", "report", "run", "status", "trending", "github-search", "papers",
                            "discussions"):
            return run_collection(entries, args, parser)
        if args.check:
            if catalog.LIST.read_text(encoding="utf-8") != catalog.markdown(entries):
                parser.error("清单和配置不一致，请检查差异后运行 ./news sources --write")
            print(f"{len(entries)} 个官网来源，清单与配置一致")
        elif args.write:
            catalog.LIST.write_text(catalog.markdown(entries), encoding="utf-8")
        else:
            for s in entries:
                print(f"{s.id:24} {s.rule or '未接入':12} {s.label}" + (f"（{s.deferred}）" if s.deferred else ""))
    except ModuleNotFoundError as exc:
        if exc.name != "lxml":
            raise
        print("缺少 lxml，请在虚拟环境中安装 requirements.txt", file=sys.stderr)
        return 1
    except (CollectionError, OSError, ValueError, sqlite3.Error) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
