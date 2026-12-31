"""Offline contracts from collected listings to stored screenings, for both clients."""

from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from my_ai_news import brief_clients, catalog, http, judge, official_body, official_review as review, state, web
from my_ai_news.__main__ import main
from my_ai_news.brief_clients import InvalidOutput
from my_ai_news.catalog import Source

NOW = datetime.now(timezone.utc)
TODAY, OLD = NOW.date().isoformat(), (NOW - timedelta(days=30)).date().isoformat()
NEWS = Source("lab-news", "Lab", "News（主发布渠道）", "https://lab.org/news", feed="https://lab.org/news.xml", rule="feed")
BLOG = Source("lab-blog", "Lab", "Blog", "https://lab.org/blog", feed="https://lab.org/blog.xml", rule="feed")
EVENTS = Source("lab-events", "Lab", "Events", "https://lab.org/events", feed="https://lab.org/events.xml", rule="feed")
PAPERS = Source("lab-papers", "Lab", "Papers", "https://lab.org/papers", feed="https://lab.org/papers.xml",
                rule="feed", review_only=True)
MIRROR = Source("other-lab", "Lab", "Mirror", "https://mirror.org/news", feed="https://mirror.org/news.xml", rule="feed")
LEAD = "We’re introducing GPT‑Ada, a model for   physics. " + "More detail. " * 40 + "It helps researchers."


def feed(*rows):
    return ("<rss><channel>" + "".join(
        f"""<item><title>{title}</title><link>{link}</link><pubDate>{day}</pubDate><category>{tag}</category>
        <description><![CDATA[{lead}]]></description></item>""" for title, link, day, tag, lead in rows)
        + "</channel></rss>").encode()


def answer(item, decision="普通收录", **changes):
    shown, more = decision in ("重点关注", "普通收录"), decision in ("重点关注", "待核对")
    return dict(dict(id=item["id"], quote=item["title"], reason="分档理由", decision=decision, title_zh="中文标题",
                     summary="一句中文介绍。" if shown else "", significance="", need_more=more,
                     check_points=["怎么使用？"] if more else []), **changes)


def page(title, text="Ada now solves problems it could not solve before. " * 20):
    return f"<html><head><title>{title} | Lab</title></head><body><nav>Products</nav><article><h1>{title}</h1>" \
           f"<p>{text}</p></article></body></html>".encode()


class OfficialReview(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.pages, self.asked = {}, []
        web_client = Mock()
        web_client.get.side_effect = self.fetch
        self.enterContext(patch.object(official_body.http, "Client", return_value=web_client))
        self.enterContext(patch.object(catalog, "load", return_value=[NEWS, BLOG, EVENTS, PAPERS]))
        self.enterContext(patch.object(brief_clients.subprocess, "run", side_effect=AssertionError))
        self.codex = self.enterContext(patch.object(brief_clients, "codex", side_effect=self.reply))
        self.claude = self.enterContext(patch.object(brief_clients, "claude", side_effect=self.reply))
        self.seen, self.answers, self.arrange = [], {}, lambda rows: rows

    def reply(self, prompt, model, effort, *, output_schema, timeout):
        self.assertNotIn("{{items}}", prompt)
        items = json.loads(prompt.split("待筛选官网消息：")[-1])
        self.seen.append(items)
        self.assertEqual(list(output_schema["properties"]["items"]["items"]["properties"]), list(review.ROW["properties"]))
        return {"items": self.arrange([self.answers.get(i["title"], answer)(i) for i in items])}

    def fetch(self, url, follow=True):
        self.asked.append(url)
        found = self.pages.get(url, http.NotFound("HTTP 404"))
        if isinstance(found, Exception):
            raise found
        return found

    def undecided(self, *titles):
        """Articles whose title says too little, the newest first. With the page before it the reader can tell."""
        self.collect(NEWS, *((t, f"https://lab.org/{t.lower()}", (NOW - timedelta(days=n)).date().isoformat(), "", "")
                             for n, t in enumerate(titles)))
        for title in titles:
            self.answers[title] = lambda i: answer(i, "重点关注", quote="Ada now solves problems") if i["lead"] \
                else answer(i, "待核对", reason="看不出是什么。")

    def later(self, hours):
        """As if the last tries had been made that much earlier."""
        with state.database(self.root, supplement=True) as raw, raw:
            for row in raw.execute("SELECT id, at FROM official_bodies").fetchall():
                at = datetime.fromisoformat(row["at"]) - timedelta(hours=hours)
                raw.execute("UPDATE official_bodies SET at=? WHERE id=?", (at.isoformat(timespec="seconds"), row["id"]))

    def collect(self, source, *rows, when=NOW):
        client = Mock()
        client.get.return_value = feed(*rows)
        with state.database(self.root) as db:
            return state.update(db, source, client, when.isoformat(timespec="seconds"))

    def cli(self, *args, code=0):
        out, err = StringIO(), StringIO()
        argv = ["news", *args, "--data-dir", str(self.root)]
        with patch("sys.argv", argv), redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(main(), code)
        return out.getvalue() + err.getvalue()

    def stored(self):
        with judge.screened(self.root, create=False) as db:
            return [dict(r) for r in db.execute("SELECT * FROM official_screenings ORDER BY id")]

    def test_listings_merge_and_only_recent_or_newly_found_articles_count(self):
        base = ("Base", "https://lab.org/base", OLD, "", "")
        self.collect(NEWS, ("Ada", "https://lab.org/ada/", TODAY, "Product", ""), ("No date", "https://lab.org/n", "", "", ""), base)
        self.collect(BLOG, ("Introducing Ada", "https://lab.org/ada?utm_source=x", TODAY, "Research", LEAD), base)
        self.collect(EVENTS, ("Meetup", "https://lab.org/meetup", TODAY, "", "Dec 9 • Paris"))
        self.collect(PAPERS, ("Proof", "https://lab.org/proof", TODAY, "", "TMLR (2026)"))
        # A post dated last month that a later check reports as new is a late discovery.
        self.collect(NEWS, ("Late", "https://lab.org/late", OLD, "", ""), ("Ada", "https://lab.org/ada/", TODAY, "Product", ""),
                     ("No date", "https://lab.org/n", "", "", ""), base)
        with state.read_database(self.root) as db:
            rows = {a.input["title"]: a for a in review.articles(db, catalog.load(), TODAY).values()}
        self.assertEqual(set(rows), {"Introducing Ada", "Meetup", "Proof", "Late"})
        ada = rows["Introducing Ada"].input
        self.assertEqual((ada["section"], ada["tags"], ada["published"]), ("Blog", ["Product", "Research"], TODAY))
        self.assertTrue(ada["lead"].endswith("It helps researchers."))
        self.assertEqual((rows["Meetup"].input["lead"], rows["Meetup"].input["info"]), ("", "Dec 9 • Paris"))
        self.assertEqual((rows["Proof"].input["lead"], rows["Proof"].input["info"]), ("", "TMLR (2026)"))
        self.assertEqual(rows["Late"].input["section"], "News")

    def test_an_old_article_listed_today_is_not_news(self):
        base = ("Base", "https://lab.org/base", "2020-01-01", "", "")
        self.collect(NEWS, base)
        ago = lambda days: (NOW - timedelta(days=days)).date().isoformat()
        rows = {"Last year": ago(400)[:7], "Year only": ago(800)[:4], "Exact": ago(45), "This month": TODAY[:7],
                "This year": TODAY[:4], "Weeks late": ago(20), "Undated": ""}
        result = self.collect(NEWS, *((t, f"https://lab.org/{t.replace(' ', '-')}", d, "", "") for t, d in rows.items()), base)
        self.assertEqual(result.new, 7)
        self.cli("official-review")
        self.assertEqual({i["title"] for items in self.seen for i in items},
                         {"This month", "This year", "Weeks late", "Undated"})
        # A result stored before this rule existed stays out of the reader too.
        with state.read_database(self.root) as raw:
            old = next(a for a in review.articles(raw, [NEWS], "").values() if a.input["title"] == "Last year")
            known = {(old.link, old.material): {"decision": "重点关注"}}
            self.assertEqual((old.day, review.reading_results(raw, [NEWS], known)), ("", {}))

    def test_both_clients_store_once_and_rescreen_only_changed_material(self):
        self.collect(NEWS, ("Ada", "https://lab.org/ada", TODAY, "", LEAD), ("Tips", "https://lab.org/tips", TODAY, "", ""))
        self.answers["Ada"] = lambda i: answer(i, "重点关注", quote="we're introducing GPT-Ada, a model for physics.")
        self.assertIn("重点关注 1，普通收录 1，待核对 0，略过 0", self.cli("official-review"))
        self.assertEqual(self.claude.call_args.args[1:], ("claude-sonnet-5-6", "high"))
        ada = next(r for r in self.stored() if r["decision"] == "重点关注")
        # Loose matching, but the stored quote is the publisher's own text.
        self.assertEqual(ada["quote"], "We’re introducing GPT‑Ada, a model for physics.")
        self.assertEqual((ada["model"], ada["prompt_version"]), ("claude-sonnet-5-6 high", "screening-v3"))
        self.cli("official-review")
        self.assertEqual(self.claude.call_count, 1)
        # Another label is not new material. Text beyond the old 280 character excerpt is.
        self.collect(NEWS, ("Ada", "https://lab.org/ada", TODAY, "Product", LEAD), ("Tips", "https://lab.org/tips", TODAY, "", ""))
        self.assertIn("待初筛 0", self.cli("official-review", "--status"))
        general = self.cli("judge", "status")
        self.assertNotIn("official |", general)
        self.assertIn("official-review --status", general)
        self.collect(NEWS, ("Ada", "https://lab.org/ada", TODAY, "", LEAD + " Open to all."), ("Tips", "https://lab.org/tips", TODAY, "", ""))
        self.assertIn("待初筛 1", self.cli("official-review", "--status"))
        self.cli("official-review", "--client", "codex")
        self.assertEqual(self.codex.call_args.args[1:], ("gpt-6.3-astra", "medium"))
        self.assertEqual([[i["title"] for i in items] for items in self.seen[1:]], [["Ada"]])
        text = self.cli("official-review", "--list")
        self.assertIn("## 重点关注　1 条", text)
        self.assertIn("[中文标题](https://lab.org/ada)", text)
        self.assertIn("要核对：怎么使用？", text)
        key = next(i["id"] for i in self.seen[0] if i["title"] == "Tips")
        self.answers["Tips"] = lambda i: answer(i, "略过")
        self.assertIn("略过 1", self.cli("official-review", "--recheck", key))
        self.assertIn("没有这个编号", self.cli("official-review", "--recheck", "0" * 12, code=1))

    def screen_for_reader(self):
        """Six originals, one of them listed twice. The fuller listing is read, and one article stays unscreened."""
        self.collect(NEWS, ("Undated", "https://lab.org/u", "", "", ""), ("Older", "https://lab.org/older", OLD, "", ""))
        self.collect(NEWS, *((t, f"https://lab.org/{t.lower()}", TODAY, "", "") for t in ("Ada", "Tips", "Vague", "Case")),
                     ("Undated", "https://lab.org/u", "", "", ""), ("Older", "https://lab.org/older", OLD, "", ""))
        self.collect(BLOG, ("Introducing Ada", "https://lab.org/ada/?utm_source=x", TODAY, "", LEAD))
        self.answers.update({
            "Introducing Ada": lambda i: answer(i, "重点关注", title_zh="实验室发布 Ada", summary="Ada 是物理模型。",
                                                significance="做物理的人可以用。", quote="It helps researchers."),
            "Vague": lambda i: answer(i, "待核对", check_points=["改了什么？", "谁能用？"]),
            "Case": lambda i: answer(i, "略过", reason="纯客户案例。")})
        self.cli("official-review")

    def test_reader_shows_one_result_for_every_listing_and_counts_like_the_cli(self):
        self.screen_for_reader()
        lib = web.Library(self.root)
        home = lib.feed({"source": "@official"})
        self.assertEqual((home["tab"], home["label"], home["matched"], home["total"]), ("screened", "selected", 2, 7))
        self.assertIn("，".join(f"{tier} {home['labels'][tier]}" for tier in review.DECISIONS),
                      self.cli("official-review", "--status"))
        ada, tips = home["items"]
        self.assertEqual((ada["title"], ada["brief"]["title_zh"], ada["preview"], ada["official"]["sections"]),
                         ("Introducing Ada", "实验室发布 Ada", "Ada 是物理模型。", ["Blog", "News"]))
        self.assertEqual(tips["official"], dict(decision="普通收录", sections=["News"], note=""))
        # Both columns carry the same result, each with its own original title and link.
        for feed, title, url in (("lab-news", "Ada", "https://lab.org/ada"),
                                 ("lab-blog", "Introducing Ada", "https://lab.org/ada/?utm_source=x")):
            row = lib.feed({"source": "official/" + feed, "label": "重点关注"})["items"][0]
            detail = lib.entries[row["id"]].detail
            self.assertEqual((detail["title"], detail["url"], detail["brief"]), (title, url, ada["brief"]))
            screening = detail["screening"]
            self.assertEqual((screening["significance"], screening["quote"], screening["check_points"]),
                             ("做物理的人可以用。", "It helps researchers.", ["怎么使用？"]))
            self.assertTrue(screening["lead"].endswith("It helps researchers."))
            self.assertNotIn("It helps researchers.", detail["body"])
        # The lower tiers stay out of the picks, but can be opened and searched.
        for tier, title, note in (("待核对", "Vague", "要核对：改了什么？谁能用？"), ("略过", "Case", "理由：纯客户案例。")):
            row, = lib.feed({"source": "@official", "tab": "screened", "label": tier})["items"]
            self.assertEqual((row["title"], row["preview"], row["label"]), (title, note, ""))
        self.assertEqual(lib.feed({"source": "@official", "q": "客户案例"})["labels"]["略过"], 1)
        raw = lib.feed({"source": "@official", "tab": "raw"})
        self.assertEqual((raw["matched"], raw["labels"]), (7, home["labels"]))
        self.assertEqual({r["title"] for r in raw["items"] if "official" not in r}, {"Undated", "Older"})

    def test_reader_counts_match_what_each_source_opens(self):
        self.screen_for_reader()
        lib = web.Library(self.root)
        for tab, label in (("raw", ""), *(("screened", tier) for tier in web.TIERS)):
            counts = lib.feed({"source": "@official", "tab": tab, "label": label})["counts"]
            for key in ("company/Lab", "official/lab-news", "official/lab-blog", "official/lab-events"):
                shown = lib.feed({"source": key, "tab": tab, "label": label})["matched"]
                self.assertEqual(counts[key], shown, (tab, label, key))
        # In mixed feeds the first two tiers count as valuable, again once per original.
        mixed = lib.feed({"tab": "screened"})
        self.assertEqual((mixed["matched"], mixed["counts"]["@official"], lib.feed({})["matched"]), (2, 2, 7))
        all_rows = lib.feed({"tab": "screened", "label": "all"})
        self.assertEqual((mixed["judged"], all_rows["matched"], all_rows["screened_count"]), (4, 4, 4))
        self.assertEqual({row["official"]["decision"] for row in all_rows["items"] if not row["label"]},
                         {"略过", "待核对"})
        self.assertEqual(lib.feed({"tab": "screened", "label": "?"})["matched"], 0)
        self.assertEqual(lib.feed({"source": "@papers", "tab": "screened"})["counts"]["@official"], 2)
        with judge.screened(self.root, create=False) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM judgments").fetchone()[0], 0)

    def test_reader_keeps_a_manual_verdict_in_mixed_feeds(self):
        self.screen_for_reader()
        with state.read_database(self.root) as raw:
            tips = next(m for m in judge.materials(raw, catalog.load(), TODAY, TODAY, ["official"]) if m.title == "Tips")
        with judge.screened(self.root) as db, db:
            judge._store(db, judge._snapshot(tips), judge.standard(), "human", "tester", NOW.isoformat(), None, dict(
                label="M", role="", subjects=[], what="", facts=[], points_to=[], need_more=False, reason="其实是营销"))
        lib = web.Library(self.root)
        self.assertEqual([r["title"] for r in lib.feed({"tab": "screened"})["items"]], ["Introducing Ada"])
        self.assertEqual(lib.entries[tips.id].detail["review"]["reason"], "其实是营销")
        self.assertEqual(lib.feed({"source": "@official"})["labels"]["普通收录"], 1)

    def test_reader_hides_results_for_changed_material(self):
        self.screen_for_reader()
        self.collect(BLOG, ("Introducing Ada", "https://lab.org/ada/", TODAY, "", LEAD + " Open to all."))
        lib = web.Library(self.root)
        self.assertEqual(lib.feed({"source": "@official"})["labels"]["重点关注"], 0)
        stale = [e for e in lib.entries.values() if "Ada" in e.info["title"]]
        self.assertEqual([(e.info["state"], "brief" in e.info, "screening" in e.detail) for e in stale],
                         [("待判断", False, False)] * 2)
        self.cli("official-review")
        self.assertEqual(web.Library(self.root).feed({"source": "@official"})["labels"]["重点关注"], 1)

    def test_reader_opens_raw_listings_until_something_is_screened(self):
        self.collect(NEWS, ("Ada", "https://lab.org/ada", TODAY, "", LEAD))
        for _ in range(2):  # Without a screening database, then without the official tables in it.
            feed = web.Library(self.root).feed({"source": "@official"})
            self.assertEqual((feed["tab"], feed["matched"], feed["judged"]), ("raw", 1, 0))
            with judge.screened(self.root):
                pass

    def test_briefs_leave_out_what_the_screening_already_wrote(self):
        first = ("First", "https://lab.org/first", TODAY, "", "")
        self.collect(NEWS, first)
        self.cli("briefs", "init")
        self.collect(NEWS, first, ("Ada", "https://lab.org/ada", TODAY, "", LEAD))
        self.assertIn("新增 1 条", self.cli("briefs", "status"))
        self.cli("official-review")
        self.assertIn("新增 0 条", self.cli("briefs", "status"))

    def test_bad_rows_are_retried_and_never_hold_back_the_rest(self):
        self.collect(NEWS, *((t, f"https://lab.org/{t}", TODAY, "", "") for t in ("Good", "Flaky", "Bad")))
        tries = iter(({"summary": ""}, {}))
        self.answers["Flaky"] = lambda i: answer(i, **next(tries))
        self.answers["Bad"] = lambda i: answer(i, quote="Never written")
        text = self.cli("official-review", code=1)
        self.assertEqual([sorted(i["title"] for i in items) for items in self.seen], [["Bad", "Flaky", "Good"], ["Bad", "Flaky"]])
        self.assertEqual(len(self.stored()), 2)
        self.assertIn("待初筛 1", text)
        self.assertEqual(text.count("quote 在标题和导语里找不到这段原文"), 2)
        self.assertIn("校验失败 3 次", self.cli("official-review", "--failures"))
        del self.answers["Bad"]
        self.assertIn("待初筛 0", self.cli("official-review"))
        self.assertEqual([i["title"] for i in self.seen[-1]], ["Bad"])

    def test_order_does_not_matter_but_mixed_up_ids_do(self):
        self.collect(NEWS, *((t, f"https://lab.org/{t}", TODAY, "", "") for t in ("One", "Two", "Three")))

        def swap(rows):
            self.arrange = lambda rows: rows
            by_quote = {r["quote"]: r for r in rows}
            by_quote["One"]["id"], by_quote["Two"]["id"] = by_quote["Two"]["id"], by_quote["One"]["id"]
            return rows[::-1]

        self.arrange = swap
        self.cli("official-review")
        self.assertEqual([len(items) for items in self.seen], [3, 2])
        quotes = {r["link"].rpartition("/")[2]: r["quote"] for r in self.stored()}
        self.assertEqual(quotes, {"One": "One", "Two": "Two", "Three": "Three"})

    def test_large_backlog_splits_evenly_and_limit_takes_the_newest(self):
        rows = [(f"T{n}", f"https://lab.org/{n}", TODAY if n < 60 else OLD, "", "") for n in range(61)]
        self.collect(NEWS, *rows)
        self.cli("official-review", "--since", OLD, "--limit", "60")
        self.assertEqual(sorted(map(len, self.seen)), [20, 20, 20])
        self.assertNotIn("T60", {i["title"] for items in self.seen for i in items})
        self.assertIn("待初筛 1", self.cli("official-review", "--since", OLD, "--status"))

    def test_readers_never_see_the_prompt_section_number(self):
        for written, shown in {
            "属于第五节第三种情况：称 AI 帮了忙，但没说做了什么。": "称 AI 帮了忙，但没说做了什么。",
            "第五节第 2 种情况。只说更新了准则。": "只说更新了准则。",
            "属于第五节第1种情况": "属于第五节第1种情况",
            "全新产品，值得展开讲。": "全新产品，值得展开讲。",
            "标题没说改了什么，属于第五节第二种情况。": "标题没说改了什么，属于第五节第二种情况。",
        }.items():
            self.assertEqual(review._plain_reason(written), shown)
        self.collect(NEWS, ("Ada", "https://lab.org/ada", TODAY, "", ""))
        self.answers["Ada"] = lambda i: answer(i, "待核对", reason="属于第五节第一种情况：看不出 Ada 是什么。")
        self.cli("official-review")
        text = self.cli("official-review", "--list")
        self.assertIn("理由：看不出 Ada 是什么。", text)
        self.assertNotIn("第五节", text)
        self.assertIn("第五节", self.stored()[0]["reason"])
        library = web.Library(self.root)
        screening, = (e.detail["screening"] for e in library.entries.values() if e.detail.get("screening"))
        self.assertEqual(screening["reason"], "看不出 Ada 是什么。")

    def test_read_page_only_reads_the_named_selected_version_and_keeps_the_lead_verdict(self):
        link = "https://lab.org/ada"
        self.collect(NEWS, ("Ada", link, TODAY, "", "Update"),
                     ("Else", "https://lab.org/else", TODAY, "", "No review"))
        self.answers["Ada"] = lambda i: answer(i, summary="团队实测了两种方案的显存占用。")
        self.answers["Else"] = lambda i: answer(i, "待核对")
        self.cli("official-review", "--stage", "screen")
        key, other = [next(i["id"] for i in self.seen[0] if i["title"] == name) for name in ("Ada", "Else")]
        self.assertIn("--read-page " + key, self.cli("official-review", "--list"))
        self.assertFalse(self.asked)
        self.assertIn("只能补读", self.cli("official-review", "--read-page", other, code=1))
        self.assertIn("没有这个编号", self.cli("official-review", "--read-page", "unknown", code=1))
        self.assertIn("--read-page", self.cli("official-review", "--read-page", key, "--stage", "review", code=1))
        self.collect(BLOG, ("Later", "https://lab.org/later", TODAY, "", "Not screened yet"))
        self.pages[link] = page("Ada")
        self.answers["Ada"] = lambda i: answer(i, summary="测试中节省了 20% 的显存。")
        self.assertIn("指定入选文章 1 篇，读到 1 篇", self.cli("official-review", "--read-page", key, "--client", "codex"))
        self.assertIn("已读过原文", self.cli("official-review", "--read-page", key))
        self.assertEqual(self.asked, [link])
        self.assertEqual(len(self.seen), 2)
        self.assertEqual([i["title"] for i in self.seen[1]], ["Ada"])
        self.assertIn("Ada now solves", self.seen[1][0]["lead"])
        self.assertEqual([r["basis"] for r in self.stored() if r["link"] == link], [review.LISTED, review.PAGE])
        self.assertNotIn("--read-page " + key, self.cli("official-review", "--list"))
        entry = next(e for e in web.Library(self.root).entries.values() if e.detail["url"] == link)
        self.assertIn("20%", entry.info["brief"]["summary_zh"])
        self.assertIn("Ada now solves", entry.detail["official_body"])

    def test_result_hint_does_not_treat_a_model_or_gpu_number_as_a_measurement(self):
        def hint(summary, decision="普通收录", basis=review.LISTED):
            return review._missing_result(dict(summary=summary, decision=decision, basis=basis))
        self.assertTrue(hint("测试了 8 张 B300 上的峰值显存。"))
        for summary in ("发布新版本。", "测试中每秒生成 30 个词。", "延迟测试降至 3.5 ms。", "推理耗时测试从 7 秒降至 4 秒。",
                        "测试节省显存 23.5 GiB。", "测试时延基本不变。", "未披露速度测试结果。"):
            self.assertFalse(hint(summary), summary)
        self.assertFalse(hint("测试了推理延迟。", decision="略过"))
        self.assertFalse(hint("实测了内存。", basis=review.PAGE))

    def test_an_undecided_article_is_judged_once_more_with_its_page(self):
        self.undecided("Ada")
        self.collect(BLOG, ("Tips", "https://lab.org/tips", TODAY, "", ""))
        self.pages["https://lab.org/ada"] = page("Ada")
        text = self.cli("official-review")
        self.assertEqual([sorted(i["title"] for i in items) for items in self.seen], [["Ada", "Tips"], ["Ada"]])
        again, = self.seen[1]
        self.assertTrue(again["lead"].startswith("Ada now solves problems"))
        self.assertEqual(self.asked, ["https://lab.org/ada"])  # Only the undecided one.
        self.assertIn("补读原文：待核对 1 篇，读到 1 篇", text)
        self.assertIn("重点关注 1，普通收录 1，待核对 0，略过 0", text)
        self.assertEqual([(r["decision"], r["basis"]) for r in self.stored() if r["link"].endswith("/ada")],
                         [("待核对", "标题和导语"), ("重点关注", "原文")])
        self.assertEqual({r["prompt_version"] for r in self.stored()}, {"screening-v3"})
        # The reader follows the later verdict, and still shows the lead as it was collected.
        entry, = (e.detail for e in web.Library(self.root).entries.values() if e.detail["title"] == "Ada")
        self.assertEqual((entry["screening"]["decision"], entry["screening"]["basis"], entry["screening"]["lead"], entry["label"]),
                         ("重点关注", "原文", "", "V"))
        self.assertIn("读过原文", self.cli("official-review", "--list"))
        calls = len(self.seen)
        self.cli("official-review")
        self.assertEqual((len(self.seen), len(self.asked)), (calls, 1))
        # Asked for by hand it starts over from the title, and the page it already has is used again.
        self.cli("official-review", "--recheck", again["id"])
        self.assertEqual((len(self.seen), len(self.asked)), (calls + 2, 1))
        self.assertIn("重点关注 1", self.cli("official-review", "--status"))

    def test_a_matching_article_heading_can_confirm_a_short_metadata_title(self):
        self.undecided("Ada")
        url = "https://lab.org/ada"
        self.pages[url] = (
            f'<head><title>Research | Lab</title><link rel="canonical" href="{url}"></head>'
            '<main><h1><span>Ada</span></h1><article><p>' + "Ada now solves problems. " * 20 +
            '</p></article></main>').encode()
        self.assertIn("待核对 1 篇，读到 1 篇", self.cli("official-review"))
        self.assertEqual(self.asked, [url])
        self.assertEqual([row["basis"] for row in self.stored()], ["标题和导语", "原文"])

    def test_a_matching_heading_in_the_wrong_place_does_not_confirm_the_article(self):
        url = "https://lab.org/ada"
        canonical = f'<link rel="canonical" href="{url}">'
        story = '<article><p>' + "This is a different article. " * 20 + '</p></article>'
        h1 = "<h1>Ada</h1>"
        for meta, content in [
            ("", h1 + story), (canonical.replace("/ada", "/other"), h1 + story),
            (canonical, h1 + story * 2), (canonical, h1 * 2 + story), (canonical, story + h1),
            (canonical, "<h1 hidden>Ada</h1>" + story), (canonical, "<h1>Ada 2</h1>" + story),
            (canonical, '<div style="display: none"><h1>Ada</h1></div>' + story),
            (canonical, '<h1><span style="VISIBILITY:hidden">Ada</span></h1>' + story),
            (canonical, '<h1 aria-hidden="true">Ada</h1>' + story),
            (canonical, '<nav><h1>Ada</h1></nav>' + story),
        ]:
            with self.subTest(meta=meta, content=content[:40]):
                data = f"<head><title>Other</title>{meta}</head><main>{content}</main>".encode()
                self.pages[url] = data
                outcome, _, body = official_body._read(http.Client(), url, "Ada", {"lab.org"})
                self.assertEqual((outcome, body), (official_body.UNSURE, ""))

    def test_one_that_stays_undecided_with_its_page_is_not_asked_about_again(self):
        self.undecided("Ada")
        self.pages["https://lab.org/ada"] = page("Ada")
        self.answers["Ada"] = lambda i: answer(i, "待核对", reason="还是看不出。")
        self.assertIn("待核对 1，略过 0。待核对里读过原文的 1 篇", self.cli("official-review"))
        self.cli("official-review")
        self.assertEqual((len(self.seen), len(self.asked)), (2, 1))

    def test_a_page_that_was_read_is_kept_when_the_second_verdict_fails_its_checks(self):
        self.undecided("Ada")
        self.pages["https://lab.org/ada"] = page("Ada")
        good, self.answers["Ada"] = self.answers["Ada"], lambda i: answer(
            i, "重点关注", quote="Never written") if i["lead"] else answer(i, "待核对")
        text = self.cli("official-review", code=1)
        self.assertIn("读原文后再判", text)
        self.assertIn("待核对 1", text)
        self.assertNotIn("没读到", text + self.cli("official-review", "--status") + self.cli("official-review", "--list"))
        self.answers["Ada"] = good
        self.assertIn("重点关注 1", self.cli("official-review"))
        self.assertEqual(len(self.asked), 1)

    def test_a_page_that_cannot_be_read_says_why_and_is_not_asked_for_without_end(self):
        self.undecided("Gone", "Moved", "Other", "Quiet", "Shy")
        self.pages.update({"https://lab.org/shy": http.Restricted("HTTP 403 访问受限，已停止", host="lab.org"),
                           "https://lab.org/quiet": page("Quiet", "Short."), "https://lab.org/other": page("Page not found"),
                           "https://lab.org/moved": http.Redirect("https://elsewhere.net/moved")})
        text = self.cli("official-review")
        self.assertIn("补读原文：待核对 5 篇，读到 0 篇", text)
        for reason in ("HTTP 404", "清单以外的网站", "页面标题是「Page not found | Lab」", "没有可读的正文", "HTTP 403"):
            self.assertIn(reason, text)
        self.assertEqual((len(self.asked), len(self.seen)), (5, 1))
        self.assertIn("原文没读到的 5 篇", self.cli("official-review", "--status"))
        self.cli("official-review")
        self.assertEqual(len(self.asked), 5)  # Nothing is due again so soon.
        self.later(13)
        self.pages["https://lab.org/shy"] = page("Shy")
        self.cli("official-review")  # The missing page is left for good.
        self.assertEqual(self.asked[5:], [f"https://lab.org/{t}" for t in ("moved", "other", "quiet", "shy")])
        for _ in range(3):
            self.later(13)
            self.cli("official-review")
        self.assertEqual(len(self.asked), 5 + 4 + 3)  # Three tries each, no more.

    def test_a_refusing_site_is_not_asked_for_its_other_pages(self):
        self.undecided("One", "Two")
        self.pages.update({f"https://lab.org/{t}": http.Restricted("HTTP 403 访问受限，已停止", host="lab.org") for t in ("one", "two")})
        self.cli("official-review")
        self.assertEqual(len(self.asked), 1)
        self.later(2)
        self.cli("official-review")
        self.assertEqual(len(self.asked), 1)

    def test_a_page_may_have_moved_to_another_official_site_only(self):
        with patch.object(catalog, "load", return_value=[NEWS, MIRROR]):
            self.undecided("Ada")
            self.pages.update({"https://lab.org/ada": http.Redirect("https://mirror.org/ada/?utm_source=lab"),
                               "https://mirror.org/ada/?utm_source=lab": page("Ada")})
            self.assertIn("重点关注 1", self.cli("official-review"))
        self.assertEqual(len(self.asked), 2)

    def test_results_from_before_pages_were_read_are_carried_on(self):
        self.undecided("Ada")
        self.cli("official-review")
        with judge.screened(self.root) as db, db:  # As an older version left it.
            db.execute("ALTER TABLE official_screenings DROP COLUMN basis")
        with state.database(self.root, supplement=True) as raw, raw:
            raw.execute("DROP TABLE official_bodies")
        self.assertIn("待核对 1", self.cli("official-review", "--status"))
        self.assertIn("看不出是什么", self.cli("official-review", "--list"))
        self.pages["https://lab.org/ada"] = page("Ada")
        self.assertIn("重点关注 1", self.cli("official-review"))
        self.assertEqual(len(self.seen), 2)  # The first verdict stood. Only the second look was new.

    def test_subscribed_article_enriches_only_the_reader_and_refreshes_without_a_revision(self):
        blog = replace(BLOG, keep_feed_body=True)
        catalog.load.return_value = [blog]
        yesterday = (NOW - timedelta(days=1)).date().isoformat()
        raw = feed(("Recent", "https://lab.org/blog/news", TODAY, "", "Overview"),
                   ("Earlier", "https://lab.org/blog/info", yesterday, "", "Needle"))

        def collect(word):
            article = f'<c:encoded xmlns:c="http://purl.org/rss/1.0/modules/content/"><![CDATA[' \
                      f'<p>{word} {"Some further context. " * 12}</p>]]></c:encoded>'
            client = Mock()
            client.get.return_value = raw.replace(b"</item>", article.encode() + b"</item>", 1)
            with state.database(self.root) as db:
                return state.update(db, blog, client, NOW.isoformat(timespec="seconds"))

        self.assertEqual(collect("Needle").status, "baseline")
        self.cli("official-review")
        self.assertEqual({i["lead"] for i in self.seen[0]}, {"Overview", "Needle"})
        first = web.Library(self.root, raw_marker="one")
        for tab in ("raw", "screened", "events"):
            params = dict(tab=tab, q="Needle")
            earlier, recent = first.feed(params)["items"]
            self.assertEqual(earlier["day"], yesterday)
            self.assertNotIn("feed_blocks", recent)
            self.assertEqual(first.feed(dict(params, order="newest"))["items"][0]["day"], TODAY)
            self.assertEqual(first.feed(dict(params, q="Overview Needle"))["matched"], 1)
        record, = first.feed(dict(tab="raw", q="Overview"))["items"]
        detail = first.item(record["id"])
        self.assertEqual(detail["body"], "Overview")
        self.assertTrue(detail["feed_blocks"][0][1].startswith("Needle "))
        self.assertNotIn("feed_blocks", web.Library(self.root, entries_only=True).entries[record["id"]].detail)
        self.assertEqual(collect("Replacement").revised, 0)
        self.cli("official-review")
        self.assertEqual((len(self.seen), self.asked), (1, []))
        second = web.Library(self.root, previous=first, raw_marker="two")
        self.assertEqual(second.feed(dict(q="Needle", tab="events"))["matched"], 1)
        self.assertEqual(second.feed(dict(q="Replacement", tab="events"))["matched"], 1)
        self.assertTrue(second.same_pages(web.Library(self.root)))
        self.assertNotIn("Replacement", str(detail))

    def test_reader_shows_the_page_for_this_verdict_without_replacing_the_listing(self):
        self.undecided("Ada")
        self.pages["https://lab.org/ada"] = page("Ada", "Ada now solves problems. " * 20 + "Notebook access.")
        self.cli("official-review")
        lib = web.Library(self.root)
        entry, = lib.entries.values()
        self.assertEqual((entry.detail["body"], entry.detail["screening"]["lead"]), ("", ""))
        self.assertTrue(entry.detail["official_body"].endswith("Notebook access."))
        self.assertTrue(entry.detail["official_at"])
        for tab in ("raw", "screened", "events"):
            hit, = lib.feed(dict(tab=tab, q="Notebook"))["items"]
            self.assertNotIn("official_body", hit)
        compact, = web.Library(self.root, entries_only=True).entries.values()
        self.assertNotIn("official_body", compact.detail)

        # The same URL with another lead cannot supply the evidence. Old libraries may lack pages.
        with state.database(self.root, supplement=True) as raw, raw:
            raw.execute("UPDATE official_bodies SET material='other'")
        for missing in (False, True):
            if missing:
                with state.database(self.root, supplement=True) as raw, raw:
                    raw.execute("DROP TABLE official_bodies")
            refreshed = web.Library(self.root, previous=lib)
            self.assertNotIn("official_body", refreshed.entries[entry.info["id"]].detail)
            self.assertEqual(refreshed.feed({"q": "Notebook"})["matched"], 0)
            self.assertFalse(refreshed.same_pages(lib))
        self.assertEqual(self.asked, ["https://lab.org/ada"])

    def test_a_long_page_is_handed_over_as_an_outline_with_the_lead_it_lacks(self):
        long = "\n".join(f"Paragraph {n} says something new about Ada." + " More." * 40 for n in range(200))
        text = review._with_page("The lead only the listing has.", long)
        self.assertTrue(text.startswith("The lead only the listing has.\n\nParagraph 0"))
        self.assertIn("此处省略约", text)
        self.assertLess(len(text), 12_000)
        self.assertEqual(review._with_page("says something", "Ada says something."), "Ada says something.")

    def test_page_keeps_each_table_with_its_own_heading(self):
        self.undecided("Ada")
        table = ('<table><thead><tr><th>Model</th><th>Code<br>agent</th><th>Other</th></tr></thead>'
                 '<tbody><tr><td>Ada</td><td>{}</td><td></td></tr></tbody></table>')
        url = "https://lab.org/ada"
        self.pages[url] = page("Ada").replace(b"</article>", (
            "<p>Score</p>" + table.format("87") + "<p>Cost</p>" + table.format("$12") + "</article>").encode())
        self.cli("official-review")
        text = self.seen[1][0]["lead"]
        self.assertIn("Score\n\nModel\tCode agent\tOther\nAda\t87\t\n\nCost\n\nModel\tCode agent\tOther\nAda\t$12\t", text)
        self.assertEqual(review._source_text(self.seen[1][0], "Ada $12"), "Ada\t$12")
        entry, = (e.detail for e in web.Library(self.root).entries.values() if e.detail["title"] == "Ada")
        self.assertEqual(entry["official_body"], text)
        self.assertEqual(self.asked, [url])

    def test_tables_do_not_prove_readability_or_promote_layout_to_data(self):
        url = "https://lab.org/ada"
        table = "<table><tr><th>Name</th><th>Cost</th></tr><tr><td>Ada</td><td>$12</td></tr></table>"
        def read(data):
            self.pages[url] = data
            return official_body._read(http.Client(), url, "Ada", {"lab.org"})
        short = page("Ada", "Too short.").replace(b"</article>", table.encode() * 20 + b"</article>")
        self.assertEqual(read(short)[0], official_body.UNSURE)
        plain = read(page("Ada"))
        for bad in (
            table.replace("<table>", '<table role="presentation">'), table.replace("<table>", "<table hidden>"),
            table.replace("<table>", '<table style="display:none">'), table.replace("th>", "td>"),
            table.replace("Ada", table), table.replace("<td>Ada</td>", ""),
            table.replace("<td>", '<td colspan="2">'), "<figure>" + table + "</figure>",
        ):
            with self.subTest(bad=bad):
                self.assertEqual(read(page("Ada").replace(b"</article>", bad.encode() + b"</article>")), plain)
        named = table.replace("<table>", "<table><caption>Cost per run</caption>")
        text = read(page("Ada").replace(b"</article>", named.encode() + b"</article>"))[2]
        self.assertIn("Cost per run\nName\tCost\nAda\t$12", text)

    def test_tables_use_only_the_room_left_after_the_original_prose(self):
        row = "Name\tCost\nAda\t$12"
        huge = row + "\nAda\t$999" * 1800
        before = "All cost figures in dollars."
        prose = "Sentence. " * 1100
        text = review._with_page("", "\n\n".join((before, row, prose, huge)))
        self.assertEqual(text, "\n\n".join((before, row, prose)))
        long = "\n\n".join(f"Paragraph {n}. " + "More. " * 40 for n in range(150))
        original = review._with_page("", long + "\n\n" + before)
        text = review._with_page("", "\n\n".join((long, before, row, huge)))
        self.assertEqual(text, original + "\n\n" + before + "\n" + row)
        self.assertLessEqual(len(text), 12_000)

    def test_output_contract(self):
        item = dict(id="1", title="Meet Ada", lead="Ada is “new”.")
        self.assertEqual(review.validate(item, answer(item, quote='ada is "new"'))["quote"], "Ada is “new”")
        self.assertEqual(review.validate(item, answer(item, "略过"))["summary"], "")
        for field, row in {
            "summary": answer(item, "略过", summary="不该有介绍"), "significance": answer(item, "待核对", significance="不该有"),
            "need_more": answer(item, "重点关注", need_more=False), "decision": answer(item, decision="重点"),
            "check_points": answer(item, "重点关注", check_points=["一", "二", "三", "四"]),
            "title_zh": answer(item, title_zh="Meet Ada"), "id": answer(item, id="2"), "quote": answer(item, quote="Ada is old"),
            "reason": answer(item, reason=" "),
        }.items():
            with self.subTest(field=field), self.assertRaises(InvalidOutput) as error:
                review.validate(item, row)
            self.assertEqual(error.exception.field, field)
        with self.assertRaisesRegex(InvalidOutput, "提到了导语"):
            review.validate(item, answer(item, summary="按照导语，Ada 是新的。"))

    def test_gather_reviews_what_it_could_read(self):
        self.collect(NEWS, ("Ada", "https://lab.org/ada", TODAY, "", ""))
        with patch("my_ai_news.gather.gather", return_value=1):
            text = self.cli("gather", "--channel", "official", "--review", code=1)
        self.assertIn("普通收录 1", text)
        self.assertIn("--review 只用于", self.cli("gather", "--review", code=1))
