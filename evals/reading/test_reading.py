"""Offline checks for the reading and timing protocols, independent of local news."""
from datetime import date
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from my_ai_news.events import utc_time
import score as reading
import slots
import timing
from score import packet, ranking, report, score, visits, with_ratios
from stories import report as story_report
from timing import Hit, compare, identity, polling, summary, timeline_polls


class ReadingTest(TestCase):
    def test_missing_screening_copy_is_not_treated_as_zero_selections(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        (root / "news.sqlite3").touch()
        span = ["--data-dir", str(root), "--start", "2026-12-27", "--end", "2026-12-27"]
        cases = [(reading, ["prepare", *span, "--output", str(root / "out")]),
                 (slots, span), (timing, [*span, "dates.json"])]
        for script, args in cases:
            with self.subTest(script=script.__name__), patch("sys.argv", [script.__name__, *args]), \
                    patch("sys.stderr"), self.assertRaises(SystemExit) as error:
                script.main()
            self.assertEqual(error.exception.code, 2)

    def test_questions_hide_the_group_and_refuse_incomplete_or_changed_answers(self):
        items = [(str(i), "标题" + str(i), "") for i in range(5)]
        tasks, key = packet([("day", "articles", items), ("day", "digest", items[::-1])])
        self.assertEqual(len(tasks), 5)
        self.assertEqual(set(tasks[0]), {"id", "title", "summary", "grade", "same"})
        with self.assertRaises(ValueError):
            report(key, tasks)
        for t in tasks:
            t["grade"] = 1 if t["title"] == "标题0" else 3
        results = report(key, tasks)["day"]
        self.assertEqual(results["articles@1"]["useful"], 0)
        self.assertEqual(results["digest@1"]["major"], 1)
        self.assertEqual(results["articles@3"]["major"], 2)
        self.assertEqual(results["digest@3"]["major"], 3)
        self.assertEqual(results["digest@4"]["major"], 4)
        self.assertEqual(results["articles@4"]["major"], 3)
        self.assertNotIn("articles@10", results)
        for listing in (tasks[:-1], tasks + tasks[:1], [dict(t, title="改题") for t in tasks]):
            with self.assertRaises(ValueError):
                report(key, listing)

    def test_a_second_title_or_a_second_event_for_the_same_story_takes_a_slot(self):
        grades = {"a": (2, "x"), "b": (3, ""), "c": (3, "x"), "d": (3, "")}
        rows = [("a", "e1"), ("b", "e1"), ("c", "e2"), ("d", "e3")]
        self.assertEqual(score(rows, grades, 3), dict(slots=3, repeats=2, useful=1, major=0, points=2))
        self.assertEqual(score(rows, grades, 4)["major"], 1)

    def test_order_uses_the_full_pool_and_only_credits_the_first_mention(self):
        grades = {"a": (1, "x"), "b": (3, "x"), "c": (2, ""), "d": (2, "")}
        pool = list(zip("abcd", "1234"))
        poor = ranking(pool, pool, grades, 3)
        self.assertEqual(poor["gain"], 0.5)
        self.assertAlmostEqual(poor["ideal"], 3 + 0.630929754 + 0.5)
        good = ranking(pool, pool[1:], grades, 3)
        self.assertEqual(good["gain"], good["ideal"])
        self.assertEqual(ranking(pool, pool[1:2], grades, 1)["ideal"], 3)
        zero = ranking(pool[:1], pool[:1], grades, 5)
        self.assertEqual(zero["unscored"], 1)
        self.assertIsNone(with_ratios({"quiet": zero})["quiet"]["ndcg"])
        summed = {k: poor[k] + good[k] for k in good}
        self.assertEqual(with_ratios({"all": summed})["all"]["ndcg"], 0.5605)

    def test_return_counts_first_exposure_after_merges_and_starts_over_on_a_new_day(self):
        morning, noon, tomorrow = (f"2026-12-{d}T{h}:00:00+08:00" for d, h in [(27, "08"), (27, "12"), (28, "08")])
        provisional = [("tmp", "首报", "")]
        merged = [("joined", "补充", ""), ("different", "另一件", "")]
        fresh = [("other", "同一进展", ""), ("new", "新消息", "")]
        tasks, key = packet((stamp, name, rows)
                            for stamp, top, recent in [(noon, merged, fresh), (tomorrow, provisional, []),
                                                       (morning, provisional, [])]
                            for name, rows in [("articles", []), ("digest", top), ("recent", recent)])
        members = {morning: {"tmp": ["a"]}, tomorrow: {"tmp": ["a"]},
                   noon: {"joined": ["b", "a"], "different": ["c"], "other": ["d"], "new": ["e"]}}
        for task in tasks:
            task["grade"] = 1 if task["title"] == "首报" else 3
            if task["title"] in ("首报", "同一进展"):
                task["same"] = "一次发布"
        result = report(key, tasks, members)
        today = result["2026-12-27"]
        self.assertEqual(today["digest@5"], dict(views=2, capacity=10, slots=3, empty=0,
                                                repeats=1, useful=1, major=1, points=4))
        self.assertEqual(today["switch@5"], today["digest@5"])
        self.assertEqual(today["recent@5"]["empty"], 1)
        self.assertEqual(today["wide@8"]["repeats"], 2)
        self.assertEqual(result["2026-12-28"]["switch@5"]["repeats"], 0)
        with self.assertRaisesRegex(ValueError, "时间不一致"):
            report(key, tasks, {morning: members[morning]})

    def test_wide_view_skips_current_ids_before_taking_three_and_counts_the_same_stories(self):
        stamp = "2026-12-27T10:00:00Z"
        events = [(str(i), str(i), "") for i in range(10)]
        tasks, key = packet([(stamp, "articles", []), (stamp, "digest", events),
                             (stamp, "recent", [events[2], events[1], *events[5:][::-1]])])
        for task in tasks:
            task["grade"] = 3 if task["title"] in ("8", "9") else 1
        members = {stamp: {k: [k] for k, _, _ in events}}
        row = report(key, tasks, members)["2026-12-27"]
        self.assertEqual(row["wide@8"]["slots"], 8)
        self.assertEqual(row["wide@8"]["major"], 2)
        self.assertEqual(row["digest@8"]["major"], 0)
        self.assertEqual(row["articles@5"]["empty"], 1)

    def test_visit_includes_blank_short_and_preview_without_crediting_today_for_yesterday(self):
        one = [("e", "新进展", "")]
        tasks, key = packet([("empty", "articles", []), ("empty", "home", []),
                             ("preview", "articles", []), ("preview", "digest", []), ("preview", "home", one),
                             ("now", "articles", one), ("now", "home", one)])
        tasks[0]["grade"] = 2
        result = report(key, tasks)
        self.assertEqual(result["empty"]["home@visit"]["empty"], 1)
        self.assertEqual(result["preview"]["digest@visit"]["useful"], 0)
        self.assertEqual(result["preview"]["home@visit"]["preview"], 1)
        self.assertNotIn("home@5", result["now"])
        row = result["now"]["home@visit"]
        self.assertEqual((row["capacity"], row["slots"], row["short"], row["preview"]), (5, 1, 1, 0))

    def test_promoted_followup_is_in_the_common_ranking_and_coverage_pool(self):
        early = [("root", "早期报道", "")]
        followup = [("later", "重要后续", "")]
        tasks, key = packet([("now", "pool", early), ("now", "events", early), ("now", "digest", followup)])
        for task in tasks:
            task["grade"] = 3 if task["title"] == "重要后续" else 2
        result = with_ratios(report(key, tasks)["now"])
        self.assertEqual(result["digest@coverage5"], dict(available=1, found=1, missed=0))
        self.assertEqual(result["events@coverage5"]["missed"], 1)
        self.assertEqual(result["digest@order5"]["ideal"], result["events@order5"]["ideal"])
        self.assertLessEqual(result["digest@order5"]["ndcg"], 1)

    def test_wide_replay_skips_the_parent_and_links_already_shown_with_a_digest_story(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        for filename in ("news.sqlite3", "screened.sqlite3"):
            (root / filename).touch()
        (root / "capture.json").write_text('{"done":"2026-12-27T12:00:00Z"}')
        lib = SimpleNamespace(entries={}, selected_at={}, told={}, feed=lambda params: {"items": []})
        picks = [dict(event=True, id="later", title="后续", root="old", also=[dict(id="link")], summary="")]
        recent = [dict(event=True, id=k, title=k, summary="") for k in ("old", "link", "a", "b", "c")]
        members = {}
        with patch("score.web.Library", return_value=lib), patch("score.web_overview.overview",
                return_value=dict(items=[], digest=picks, recent=recent)):
            tasks, key = packet(visits([root], members=members))
        for task in tasks:
            task["grade"] = 3 if task["title"] in ("a", "b", "c") else 1
        day, = report(key, tasks, members).values()
        self.assertEqual(day["wide@8"]["major"], 3)

    def test_coverage_uses_all_visible_events_and_separates_mention_from_quality(self):
        events = [(str(i), str(i), "") for i in range(13)]
        tasks, key = packet([("now", "pool", events), ("now", "digest", events[:10]),
                             ("now", "articles", [("7", "短标题", ""), ("old", "旧闻", "")]),
                             ("now", "home", events[:5]), ("empty", "pool", []),
                             ("empty", "articles", []), ("empty", "home", events[:5])])
        for t in tasks:
            t["grade"] = 3 if t["title"] in ("0", "2", "7", "12", "旧闻") else 1
            if t["title"] in ("0", "2"):
                t["same"] = "同一发布"
        result = report(key, tasks)
        now = result["now"]
        self.assertEqual(now["digest@coverage5"], dict(available=3, found=1, missed=2))
        self.assertEqual(now["digest@coverage10"], dict(available=3, found=2, missed=1))
        self.assertEqual(now["articles@coverage5"]["found"], 1)
        self.assertNotIn("articles@order5", now)
        self.assertAlmostEqual(now["digest@order5"]["gain"], 3)
        self.assertGreater(now["digest@order10"]["gain"], 3)
        self.assertNotIn("articles@coverage10", now)
        self.assertNotIn("pool@visit", now)
        self.assertNotIn("home@coverage5", result["empty"])
        self.assertEqual(result["empty"]["articles@coverage5"]["available"], 0)

    def test_visit_requires_a_dated_snapshot_and_rejects_later_decisions(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        for filename in ("news.sqlite3", "screened.sqlite3"):
            (root / filename).touch()
        stamp = root / "capture.json"
        stamp.write_text('{"done":"2026-12-27"}')
        with self.assertRaisesRegex(ValueError, "时区"):
            list(visits([root]))
        stamp.write_text('{"done":"2026-12-27T23:00:00Z"}')
        lib = SimpleNamespace(entries={}, selected_at={"a": utc_time("2026-12-27T23:01:00Z")})
        with patch("score.web.Library", return_value=lib), self.assertRaisesRegex(ValueError, "晚于"):
            list(visits([root]))


class StoryTest(TestCase):
    def setUp(self):
        self.item = {"AIHOT精选稿编号": "a", "精选稿发现": "2026-12-24T16:00:00+08:00",
                     "核对后编号": "b", "核对后发现": "2026-12-24T04:00:00Z",
                     "本机出处编号": "x", "本机收到时间": "2026-12-24T07:00:00Z",
                     "本机入选记录": "2026-12-24T10:00:00.001Z", "同一进展归组题号": "1"}

    def test_shifted_discovery_keeps_the_original_denominator_and_uses_exact_instants(self):
        missing = {"AIHOT精选稿编号": "c", "精选稿发现": self.item["精选稿发现"],
                   "核对后编号": "", "核对后发现": "", "本机出处编号": "", "本机收到时间": "",
                   "本机入选记录": "", "同一进展归组题号": ""}
        result = story_report([self.item, missing])
        self.assertEqual(result["shifted"], 1)
        self.assertEqual(result["article"]["earlier"], 1)
        self.assertEqual(result["first_report"]["earlier"], 0)
        self.assertEqual(result["first_report"]["total"], 2)
        self.assertEqual(result["article"]["by_hour"]["6"]["admitted"], 1)
        self.assertEqual(result["first_report"]["by_hour"]["6"], dict(received=1, admitted=0))
        self.assertEqual(result["grouped_rows"], 1)

    def test_story_can_be_received_and_selected_first_from_different_articles(self):
        other = dict(self.item, AIHOT精选稿编号="b", 精选稿发现=self.item["核对后发现"],
                     本机出处编号="y", 本机收到时间="2026-12-24T08:00:00Z",
                     本机入选记录="2026-12-24T10:00:00Z")
        result = story_report([dict(self.item, 本机入选记录=""), other])
        self.assertEqual(result["grouped_rows"], 2)
        group = result["grouped"]
        self.assertEqual(group["total"], 1)
        self.assertEqual(group["receipt_gap_hours"]["p50"], 3)
        self.assertEqual(group["selection_gap_hours"]["p50"], 6)
        self.assertEqual(group["by_hour"]["6"]["admitted"], 1)

    def test_ambiguous_or_inconsistent_clocks_cannot_improve_the_result(self):
        for change in ({"精选稿发现": "2026-12-24"}, {"核对后发现": "2026-12-24T09:00:00Z"},
                       {"核对后编号": ""}, {"本机入选记录": "2026-12-24T06:00:00Z"},
                       {"核对后编号": "a"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                story_report([self.item | change])
        for rows in ([], [self.item, self.item],
                     [self.item, dict(self.item, AIHOT精选稿编号="c", 本机入选记录="")]):
            with self.assertRaises(ValueError):
                story_report(rows)


class TimingTest(TestCase):
    def setUp(self):
        self.addCleanup(time.tzset)
        self.enterContext(patch.dict(os.environ, TZ="Asia/Shanghai"))
        time.tzset()

    def test_only_specific_links_and_explicit_timestamps_can_establish_delays(self):
        self.assertEqual(identity("https://twitter.com/user/status/12"), "post:12")
        self.assertFalse(identity("https://example.org"))
        self.assertFalse(identity("https://www.producthunt.com/products/dashboard"))
        self.assertNotEqual(identity("https://example.org/p"), identity("https://example.org/q"))
        day = date(2026, 12, 21)
        item = dict(id="a", selected=True, publishedAt="2026-12-20T16:00:00Z",
                    discoveredAt="2026-12-20T17:00:00Z", links={"original": "https://x.com/u/status/12"})
        page = dict(items=[item, dict(item, id="b", discoveredAt="2026-12-20"),
                           dict(item, id="c", links={"original": "https://example.org"}),
                           dict(item, id="d", publishedAt="2026-12-20T15:59:59Z")])
        matches = {"post:12": {
            "x": Hit(utc_time("2026-12-20T20:00:00Z"), utc_time("2026-12-20T10:00:00Z"), True,
                     utc_time("2026-12-20T21:00:00Z")),
            "y": Hit(utc_time("2026-12-20T20:30:00Z"), None, True, None),
        }}
        values = compare([page, page], matches, day, day)
        result = summary(values)
        self.assertEqual((result["total"], result["matched"], result["timed"]), (3, 2, 1))
        self.assertTrue(values[0]["after"])
        self.assertEqual(result["hours"]["gap"]["p50"], 3)
        self.assertEqual(result["selection_gap_hours"]["p50"], 4)
        self.assertIsNone(summary([])["hours"]["local"])

    def test_cutoff_keeps_unmatched_in_total_and_counts_arrival_and_admission_separately(self):
        def row(seen, admitted):
            return dict(matched=seen is not None, kept=admitted is not None, local=1, other=1,
                        gap=seen, selected_gap=admitted)

        end = 6 * 3600
        result = summary([row(-5, 0), row(end, end + 1), row(None, None), row(1, None)])
        self.assertEqual(result["total"], 4)
        self.assertEqual(result["by_hour"]["0"], dict(received=1, admitted=1))
        self.assertEqual(result["by_hour"]["6"], dict(received=3, admitted=1))
        self.assertEqual(result["by_hour"]["12"], dict(received=3, admitted=2))

    def test_receipt_to_selection_requires_ordered_pairs_of_the_same_original(self):
        def pair(received, selected):
            return dict(matched=True, kept=True, local=0, other=0, gap=received, selected_gap=selected)

        result = summary([pair(-120, 0), pair(60, 60), pair(1200, 1380),
                          pair(180, None), pair(None, 20), pair(300, 0)])
        self.assertEqual(result["receipt_to_admission"], dict(paired=3, minutes=dict(p50=2, p90=3)))
        self.assertEqual(summary([])["receipt_to_admission"], dict(paired=0, minutes=None))

    def test_only_completed_timeline_reads_are_poll_opportunities(self):
        import sqlite3

        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE channel_runs(feed, observed, status, note)")
        note = "读 1 页，回读到 12-19 10:00 UTC"
        db.executemany("INSERT INTO channel_runs VALUES(?, ?, ?, ?)", [
            ("x/fixed", "2026-12-20T14:00:00Z", "ok", note),
            ("x/fixed", "2026-12-20T11:00:00Z", "ok", "Grok 搜索任务 test 找到，正文由 FxTwitter 重读"),
            ("x/fixed", "2026-12-20T11:30:00Z", "error", note),
            ("x/fixed", "2026-12-20T09:00:00Z", "ok", note),
            ("x/fixed", "2026-12-20T12:00:00Z", "ok", note),
            ("x/outside-list", "2026-12-20T12:00:00Z", "ok", note),
        ])
        polls = timeline_polls(db)
        times = polls["x/fixed"]
        self.assertEqual((list(polls), [t.hour for t in times]), (["x/fixed"], [9, 12, 14]))
        page = dict(items=[dict(id=i, selected=False, publishedAt="2026-12-20T10:00:00Z",
                                discoveredAt="2026-12-20T10:02:00Z",
                                links={"original": f"https://x.com/u/status/{i+10}"}) for i in range(4)])
        instants = [times[1], times[2], utc_time("2026-12-20T11:00:00Z"), times[0]]
        hits = {f"post:{i+10}": {"k": Hit(t, times[0], False, None, times)} for i, t in enumerate(instants)}
        day = date(2026, 12, 20)
        result = polling(compare([page], hits, day, day))
        self.assertEqual((result["timed"], result["on_first"]), (2, 1))
        self.assertEqual(result["wait_minutes"]["p50"], 120)
        self.assertEqual(result["after_poll_minutes"]["p50"], 60)
        page["items"][0]["publishedAt"] = "2026-12-20T08:00:00Z"
        self.assertEqual(polling(compare([page], hits, day, day))["on_first"], 0)
