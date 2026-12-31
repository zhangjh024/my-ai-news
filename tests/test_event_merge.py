"""Offline runs of the second pass: from selected items to events, their sources and the reader."""

from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import fcntl
from io import StringIO
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import patch

from my_ai_news import brief_clients, event_merge, judge, news_text, web, web_overview
from my_ai_news.__main__ import main
from my_ai_news.event_merge import Card, Likeness, Unit, check, draft, hints, rank, readings, requests, weight
from my_ai_news.gather import _SCHEMA
from my_ai_news.state import database, read_database

NOW = datetime.now(timezone.utc)
SEEN = NOW.isoformat(timespec="seconds")


def day(ago):
    return (NOW - timedelta(days=ago)).isoformat(timespec="seconds")


def card(ident, title, *, channel="hn", role="转述", summary="", ago=0, tier="", top=False, origin="", **heat):
    stamp = day(ago)
    return Card(ident, channel, channel, origin or channel, title, summary, title, "https://example.org/" + ident, role,
                (), (), stamp[:10], stamp, stamp, stamp[:10], heat, top, tier)


class Candidates(TestCase):
    def test_only_cards_that_read_alike_within_a_few_days_are_put_together(self):
        found = {c.id: c for c in (
            card("a", "Acme 发布 Model X，上下文 100 万"), card("b", "Acme 发布新模型 Model X，支持 100 万上下文"),
            card("c", "一个开源的终端文件管理器"), card("d", "Acme 发布 Model X，上下文 100 万", ago=9))}
        near = Likeness(found).near("a")
        self.assertEqual(set(near), {"b"})
        self.assertGreater(near["b"], event_merge.FLOOR)

    def test_date_windows_keep_ties_in_source_order_and_include_unknown_dates(self):
        found = {key: replace(card(key, "Acme 开源模型"), day=day)
                 for key, day in [("a", "2026-12-20"), ("z", "2026-12-24"), ("b", "2026-12-24"),
                                  ("c", "2026-12-25"), ("x", "未知")]}
        likeness = Likeness(found)
        self.assertEqual(list(likeness.near("a")), ["z", "b", "x"])
        self.assertEqual(list(likeness.near("a", gap=3)), ["x"])
        self.assertEqual(list(likeness.near("x", gap=0)), ["a", "z", "b", "c"])
        self.assertEqual(list(likeness.near("z", gap=0)), ["b", "x"])
        self.assertEqual(list(likeness.near("b")), ["a", "z", "c", "x"])

    def test_a_shared_link_joins_without_a_reader_and_the_rest_become_units(self):
        found = {c.id: c for c in (
            card("old", "Acme 发布 Model X"), card("same", "Model X 讨论帖"), card("new", "Acme 发布 Model X 新模型"),
            card("pair", "Model X 镜像帖"), card("far", "完全无关的数据库工具"))}
        keys = {"old": ("url", "u1"), "same": ("url", "u1"), "new": ("url", "u2"), "pair": ("url", "u2"),
                "far": ("url", "u3")}
        rows = {7: dict(id=7, title="", summary="", parent=None)}
        members = {"old": dict(event_id=7)}
        new = [found[k] for k in ("same", "new", "pair", "far")]
        attach, units, edges, beside = draft(new, found, rows, members, keys, Likeness(found))
        self.assertEqual([(c.id, number) for c, number in attach], [("same", 7)])
        fresh = {ref: [c.id for c in u.cards] for ref, u in units.items() if not u.event}
        self.assertEqual(sorted(map(sorted, fresh.values())), [["far"], ["new", "pair"]])
        joined = next(ref for ref, ids in fresh.items() if "new" in ids)
        self.assertIn((*sorted((joined, "e7")),), edges)
        self.assertEqual(beside[joined][0], "e7")
        alone, calls = requests(units, edges)
        self.assertEqual([[c.id for c in u.cards] for u in alone], [["far"]])
        self.assertEqual([sorted(u.ref for u in call) for call in calls], [sorted((joined, "e7"))])
        # An event already made is never asked about by itself.
        self.assertEqual(requests({"e7": units["e7"]}, {}), ([], []))

    def test_a_group_too_large_for_one_request_is_cut_at_its_weakest_likeness(self):
        units = {f"n{n}": Unit(f"n{n}", [card(str(n), f"条目 {n}")]) for n in range(1, 7)}
        edges = {("n1", "n2"): .9, ("n2", "n3"): .8, ("n3", "n4"): .16, ("n4", "n5"): .9, ("n5", "n6"): .8}
        alone, calls = requests(units, edges, most=3)
        self.assertEqual(alone, [])
        self.assertEqual(sorted(sorted(u.ref for u in call) for call in calls), [["n1", "n2", "n3"], ["n4", "n5", "n6"]])
        # Small groups share a request.
        _, calls = requests(units, {("n1", "n2"): .9, ("n3", "n4"): .9}, most=4)
        self.assertEqual([len(call) for call in calls], [4])
        # What one reading of titles named together is all equally alike. It is divided, never scattered.
        star = {("n1", f"n{n}"): 1.0 for n in range(2, 7)}
        alone, calls = requests(units, star, most=4)
        self.assertEqual((alone, sorted(len(call) for call in calls)), ([], [2, 4]))
        # Two such groups that only one faint likeness connects part there, however few the faint ones are.
        units = {f"n{n}": Unit(f"n{n}", [card(str(n), f"条目 {n}")]) for n in range(1, 13)}
        stars = {("n1", f"n{n}"): 1.0 for n in range(2, 7)} | {("n7", f"n{n}"): 1.0 for n in range(8, 13)}
        alone, calls = requests(units, stars | {("n6", "n7"): .2}, most=8)
        self.assertEqual(alone, [])
        self.assertEqual(sorted(sorted(int(u.ref[1:]) for u in call) for call in calls),
                         [list(range(1, 7)), list(range(7, 13))])

    def test_titles_are_read_with_each_new_unit_next_to_what_is_most_like_it(self):
        units = {ref: Unit(ref, [card(ref, "标题 " + ref)], dict(id=1, title="") if ref[0] == "e" else None)
                 for ref in ("n1", "n2", "n3", "e1", "e2")}
        beside = {"n1": ["e1", "n2"], "n2": ["n1"], "n3": ["e2"]}
        self.assertEqual([[u.ref for u in part] for part in readings(units, beside)], [["n1", "e1", "n2", "n3", "e2"]])
        self.assertEqual([[u.ref for u in part] for part in readings(units, beside, most=3)],
                         [["n1", "e1", "n2"], ["n3", "e2"]])
        self.assertEqual(hints(units, {"groups": [["n1", "e1", "zz"], ["n3"], "x", ["n2", "n1"]]}),
                         [("e1", "n1"), ("n1", "n2")])
        with self.assertRaisesRegex(ValueError, "groups"):
            hints(units, {"items": []})

    def test_a_long_backlog_is_worked_off_a_few_days_at_a_time(self):
        waiting = [card(f"{ago}-{n}", "标题", ago=ago) for ago, count in ((3, 2), (2, 2), (1, 1), (0, 3))
                   for n in range(count)]
        first, second, third, last = sorted({c.day for c in waiting})
        self.assertEqual(event_merge._rounds(waiting, most=4), [second, last])
        self.assertEqual(event_merge._rounds(waiting, most=1), [first, second, third, last])  # A day is never split.
        self.assertEqual(event_merge._rounds(waiting), [last])  # A usual run is one round.
        self.assertEqual(event_merge._rounds([]), [])

    def test_the_publisher_speaks_for_an_event_and_notice_only_breaks_ties(self):
        site = card("o", "发布", channel="official", role="一手", origin="Acme · Blog")
        main_site = card("m", "发布", channel="official", role="一手", origin="Acme · News（主发布渠道）")
        account = card("x", "发布", channel="x", role="一手", tier="一级")
        staff = card("s", "发布", channel="x", role="一手", tier="二级")
        paper = card("n", "报道", channel="news")
        quiet, loud = card("q", "转帖", points=3), card("l", "转帖", ago=1, points=900)
        talk = card("t", "讨论", role="讨论", points=5000)
        view = card("v", "分析", channel="news", role="讨论", ago=1)  # Still the paper's own reporting.
        brief = card("b", "一句话", channel="news", role="", ago=2)  # Earliest, but too thin to tell its role.
        order = sorted((talk, quiet, loud, paper, staff, account, site, main_site, view, brief), key=rank)
        self.assertEqual([c.id for c in order], ["m", "o", "x", "s", "v", "n", "b", "l", "q", "t"])
        self.assertGreater(weight([site, paper, loud]), weight([paper, loud]))
        self.assertGreater(weight([paper, loud]), weight([quiet]))
        self.assertGreater(weight([card("k", "要闻", channel="news", top=True)]), weight([paper]))


class Answers(TestCase):
    def setUp(self):
        self.units = [Unit("n1", [card("a", "Acme 发布 Model X，上下文 100 万")]),
                      Unit("n2", [card("b", "Acme 新模型 Model X 上线", summary="价格 3 美元")]),
                      Unit("e5", [card("c", "Model X 评测")], dict(id=5, title="", summary=""))]

    def answer(self, **changes):
        events = [dict(key="g1", members=[dict(ref="n1", adds=""), dict(ref="n2", adds="价格 3 美元")],
                       title="Acme 发布 Model X", summary="上下文 100 万。", parent="", relation=""),
                  dict(key="g2", members=[dict(ref="e5", adds="")], title="", summary="", parent="g1", relation="评测")]
        events[0].update(changes)
        return {"events": events}

    def test_a_sound_answer_becomes_groups_with_what_each_source_adds(self):
        first, second = check(self.units, self.answer())
        self.assertEqual((first["title"], first["summary"], first["adds"]),
                         ("Acme 发布 Model X", "上下文 100 万。", {"n1": "", "n2": "价格 3 美元"}))
        self.assertEqual((second["parent"], second["relation"], second["title"]), ("g1", "评测", ""))

    def test_a_key_that_mentions_a_timeout_is_not_a_client_timeout(self):
        bad = self.answer(key="订阅超时", members=[])
        replies = iter([bad, bad, self.answer()])
        with patch.object(event_merge, "WORKERS", 1):
            steps = list(event_merge._read_batches([self.units, self.units], lambda batch: (next(replies), "test", {})))
        self.assertEqual([step[4] for step in steps], [2, 1])
        self.assertFalse(event_merge._fatal(steps[0][5]))
        self.assertIsNone(steps[1][5])

    def test_later_answers_are_counted_while_the_first_is_still_waiting_but_returned_in_order(self):
        unblock = Event()
        taken, logged = [], []
        with TemporaryDirectory() as folder:
            ledger = Path(folder) / "usage.jsonl"
            ledger.touch()

            def batches():
                for number in range(8):
                    taken.append(number)
                    yield [Unit(str(number), [])]

            def answer(batch):
                key = batch[0].ref
                if key == "0":
                    self.assertTrue(unblock.wait(timeout=5))
                elif key == "2":
                    logged.extend(json.loads(row) for row in ledger.read_text(encoding="utf-8").splitlines())
                    unblock.set()
                return {"groups": []}, "test", dict(input_tokens=int(key), output_tokens=0)

            with patch.dict(os.environ, MY_AI_NEWS_USAGE=str(ledger)), patch.object(event_merge, "WORKERS", 2):
                results = event_merge._read_batches(batches(), answer, titles=True)
                first = next(results)
                submitted = len(taken)
                all_results = [first, *results]
            self.assertEqual([r["input_tokens"] for r in logged], [1])
            self.assertEqual(submitted, 3)
            self.assertEqual([int(r[0][0].ref) for r in all_results], list(range(8)))
            rows = [json.loads(row) for row in ledger.read_text(encoding="utf-8").splitlines()]
            self.assertCountEqual([r["input_tokens"] for r in rows], list(range(8)))

    def test_an_event_already_titled_keeps_its_words_when_a_reader_adds_none(self):
        self.units[2].event.update(title="Model X 评测出炉", summary="评测称上下文 100 万够用。")
        answer = {"events": [dict(key="g1", members=[dict(ref="e5", adds=""), dict(ref="n1", adds="")], title="",
                                  summary="", parent="", relation=""),
                             dict(key="g2", members=[dict(ref="n2", adds="")], title="", summary="", parent="",
                                  relation="")]}
        first, second = check(self.units, answer)
        self.assertEqual((first["title"], first["summary"]), ("Model X 评测出炉", "评测称上下文 100 万够用。"))
        self.assertEqual(second["title"], "")

    def test_figures_no_member_has_are_not_kept(self):
        group = check(self.units, self.answer(summary="上下文 200 万。"))[0]
        self.assertEqual((group["title"], group["summary"]), ("", ""))
        self.assertEqual(sorted(group["adds"]), ["n1", "n2"])  # The grouping itself still stands.
        noted = self.answer()
        noted["events"][0]["members"][1]["adds"] = "价格 9 美元"
        self.assertEqual(check(self.units, noted)[0]["adds"]["n2"], "")

    def test_an_answer_that_does_not_hold_together_is_refused(self):
        def broken(change):
            data = self.answer()
            change(data["events"])
            return data

        cases = {
            "没有归入": lambda e: e[0]["members"].pop(),
            "出现了两次": lambda e: e[1]["members"].append(dict(ref="n1", adds="")),
            "不认识的卡片": lambda e: e[1]["members"].append(dict(ref="n9", adds="")),
            "标题应为": lambda e: e[0].update(title=""),
            "概括不能为空": lambda e: e[0].update(summary=""),
            "要么都填": lambda e: e[1].update(relation=""),
            "不是本次输出里的另一个事件": lambda e: e[1].update(parent="g2"),
            "连成了环": lambda e: e[0].update(parent="g2", relation="后续"),
            "key 为空或重复": lambda e: e[1].update(key="g1"),
            "字段和约定不符": lambda e: e[0].pop("summary"),
        }
        for message, change in cases.items():
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                check(self.units, broken(change))
        with self.assertRaisesRegex(ValueError, "不认识的卡片"):
            check(self.units, broken(lambda e: e[0]["members"][0].update(ref=["n1"])))
        with self.assertRaisesRegex(ValueError, "parent"):
            check(self.units, broken(lambda e: e[1].update(parent={"key": "g1"})))
        with self.assertRaisesRegex(ValueError, "events"):
            check(self.units, {"groups": []})

    def test_the_prompts_come_from_the_method_document(self):
        text, first = event_merge.rules(), event_merge.titles()
        for part in ("一、什么算同一件事", "二、相关但不合并", "三、输出", "汇总稿", "评测", "cards："):
            self.assertIn(part, text)
        self.assertIn("lines：", first)
        self.assertIn("汇总稿", first)
        self.assertNotIn("拿不准的不合并", first)  # The reading of cards settles doubt, not the reading of titles.
        doc = Path(self.enterContext(TemporaryDirectory())) / "method.md"
        doc.write_text("### 什么算同一件事\n标准\n## 别的\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "相关但不合并"):
            event_merge.rules(doc)


class Joins(TestCase):
    def setUp(self):
        self.sdb = self.enterContext(judge.screened(Path(self.enterContext(TemporaryDirectory()))))
        event_merge.ensure(self.sdb)

    def events(self, *parents):
        """New events, numbered on from the last one, each given the number of the event it is about, or None."""
        numbers = [event_merge._event(self.sdb, "rule", "", SEEN) for _ in parents]
        for number, parent in zip(numbers, parents):
            if parent:
                self.sdb.execute("UPDATE events SET parent=?, relation='评测' WHERE id=?", (parent, number))

    def stands(self):
        return {r["id"]: (r["parent"], r["relation"]) for r in self.sdb.execute(
            "SELECT id, parent, relation FROM events WHERE merged_into IS NULL")}

    def test_changed_news_title_only_compares_active_originals_across_the_join(self):
        self.events(None)
        key = judge.item_id("news/test", "one")
        first = card(key, "最早译文", channel="news/test")
        second = card("two", "相关报道")
        event_merge._join(self.sdb, first, 1, "model", day(2))
        event_merge._join(self.sdb, second, 1, "model", day(2))

        def add(title, ago):
            snap = dict(feed="news/test", uid="one", material=title, level="标题", channel="news", origin="报纸",
                        title=title, url="https://example.org/a", day=day(9)[:10])
            row = dict(label="V", role="转述", subjects=[], what="说明", facts=[], points_to=[], need_more=False, reason="依据")
            judge._store(self.sdb, snap, "3", "model", "test", day(ago), None, row)

        def check(title, start=day(1)[:10], keep=True):
            current = replace(first, title="新译文", original=title, channel="news")
            found = {key: current}
            if keep:
                found[second.id] = second
            stories = event_merge.stories(self.sdb, found)
            return event_merge._changed_titles(self.sdb, stories, start, day(0)[:10])

        add("Initial", 5)
        add("Will sign", 3)
        add("WILL sign!", 1)
        self.assertFalse(check("WILL sign!"))
        add("Will not sign", 1)
        self.assertFalse(check("Will sign"))
        self.assertFalse(check("Will not sign", keep=False))
        self.assertFalse(check("Will not sign", start=day(0)[:10]))
        line, = check("Will not sign")
        self.assertIn(key, line)
        self.assertIn("Will sign → Will not sign", line)
        self.sdb.execute("UPDATE event_items SET added_at=?", (day(0),))
        self.assertFalse(check("Will not sign"))

    def test_reassigned_editions_need_a_revision_before_the_move_and_an_independent_anchor(self):
        self.events(None)
        feed = "news/test"
        key = judge.item_id(feed, "one")
        current = replace(card(key, "译文", channel=feed), channel="news", original="New development")
        second = card("other", "独立报道")
        event_merge._join(self.sdb, current, 1, "human", day(2))
        event_merge._join(self.sdb, second, 1, "alone", day(3))

        def add(title, ago):
            snap = dict(feed=feed, uid="one", material=title, level="标题", channel="news", origin="报纸",
                        title=title, url=current.url, day=day(9)[:10])
            row = dict(label="V", role="转述", subjects=[], what="新进展", facts=[], points_to=[], need_more=False, reason="依据")
            judge._store(self.sdb, snap, "3", "model", "test", day(ago), None, row)

        def check(*others, title=current.original):
            found = {key: replace(current, original=title), **{c.id: c for c in others}}
            return event_merge.reassigned_editions(self.sdb, event_merge.stories(self.sdb, found))

        add("Initial", 5)
        add("INITIAL!", 4)
        self.assertEqual(check(second, title="INITIAL!"), set())
        add(current.original, 1)
        self.assertEqual(check(second), set())
        self.sdb.execute("UPDATE event_items SET added_at=?, basis='model' WHERE item=?", (day(0), key))
        self.assertEqual(check(second), set())
        self.sdb.execute("UPDATE event_items SET basis='human' WHERE item=?", (key,))
        self.assertEqual(check(), set())
        self.assertEqual(check(second, title="Another edition"), set())
        self.assertEqual(check(second), {key})

    def test_later_news_readings_do_not_overwrite_or_redate_the_joint_summary(self):
        self.events(None)
        self.sdb.execute("UPDATE events SET title='当时的标题', summary='概括', updated_at=?", (day(2),))
        found = {}
        for key, when, channel, text in (
                ("new", day(1), "news", "文章读到文末"),
                ("old", day(3), "news", "过去的判断"),
                ("same", day(1), "news", "概括"),
                ("unknown", day(1)[:19], "news", "时间不准"),
                ("community", day(1), "hn", "另一份材料")):
            source = replace(card(key, key, channel=channel, summary=text), supplemented_at=when)
            event_merge._join(self.sdb, source, 1, "model", day(3))
            found[key] = source
        story = event_merge.stories(self.sdb, found)["1"]
        self.assertEqual(story.summary, "概括")
        self.assertFalse(story.after_summary)
        self.assertEqual(story.later_reviews, {"new"})
        self.sdb.execute("UPDATE events SET updated_at=?", (day(1),))
        self.assertFalse(event_merge.stories(self.sdb, found)["1"].later_reviews)

    def test_what_stood_beside_an_event_that_is_joined_stands_beside_the_one_that_remains(self):
        self.events(None, None, 2, 5, None)  # 3 is about 2. 2 is about 5 once it has a parent below.
        self.sdb.execute("UPDATE events SET parent=5, relation='后续' WHERE id=2")
        event_merge._fold(self.sdb, 2, 1, SEEN)
        # 1 takes over what 2 was about, and what was about 2 is now about 1.
        self.assertEqual(self.stands(), {1: (5, "后续"), 3: (1, "评测"), 4: (5, "评测"), 5: (None, "")})

    def test_an_event_keeps_what_it_is_about_when_it_takes_in_another(self):
        self.events(3, 4, None, None)
        event_merge._fold(self.sdb, 2, 1, SEEN)
        self.assertEqual(self.stands(), {1: (3, "评测"), 3: (None, ""), 4: (None, "")})

    def test_joining_never_leaves_events_about_each_other(self):
        self.events(2, None)  # 1 is about 2, and a reader now says the two are one event.
        event_merge._fold(self.sdb, 2, 1, SEEN)
        self.assertEqual(self.stands(), {1: (None, "")})
        self.events(None, 5, 3)  # 5 is about 3, 4 is about 5. Joining 3 into 4 would make 4 and 5 each other's.
        event_merge._fold(self.sdb, 3, 4, SEEN)
        self.assertEqual({k: v for k, v in self.stands().items() if k > 2}, {4: (None, ""), 5: (4, "评测")})

    def test_an_event_that_took_in_only_part_of_a_group_is_not_given_the_words_for_all_of_it(self):
        self.events(None, None, None)
        self.sdb.execute("UPDATE events SET title='原来的标题', summary='原来的概括' WHERE id=1")
        for number in 1, 2, 3:
            event_merge._join(self.sdb, card(f"c{number}", f"报道 {number}"), number, "alone", SEEN)
        self.sdb.execute("INSERT INTO event_tasks (id,at,kind,model,prompt,cards,seconds) VALUES (9,?,'cards','','',2,0)", (SEEN,))
        self.sdb.executemany("INSERT INTO event_task_members VALUES (9,?)", [(1,), (2,)])  # 1 and 2 were kept apart.

        def settle(*numbers):
            rows = event_merge._stored(self.sdb)[0]
            units = [Unit(f"e{n}", [card(f"c{n}", f"报道 {n}")], rows[n]) for n in numbers]
            group = dict(key="g1", adds={u.ref: "" for u in units}, title="合在一起的标题", summary="合在一起的概括",
                         parent="", relation="")
            counts = event_merge.settle(self.sdb, units, [group], "tester", SEEN, "", 1.0)
            return counts["merged"], {r["id"]: r["title"] for r in self.sdb.execute(
                "SELECT id, title FROM events WHERE merged_into IS NULL")}

        self.assertEqual(settle(1, 2, 3), (1, {1: "原来的标题", 2: ""}))  # 3 went into 1, 2 did not.
        self.events(None)
        event_merge._join(self.sdb, card("c4", "报道 4"), 4, "alone", SEEN)
        self.assertEqual(settle(1, 4), (1, {1: "合在一起的标题", 2: ""}))  # All of this group is in 1 now.

    def test_parent_check_is_read_only_and_honours_dates_related_groups_and_human_splits(self):
        self.events(None, None, 1, 2)
        found = {}
        for n in range(1, 5):
            item = card(str(n), f"消息 {n}")
            found[item.id] = item
            event_merge._join(self.sdb, item, n, "alone", SEEN)
        event_merge._fold(self.sdb, 4, 3, SEEN)

        def checks(end=SEEN[:10]):
            return event_merge._parent_checks(self.sdb, event_merge.stories(self.sdb, found), day(3)[:10], end)

        before = self.sdb.total_changes
        self.assertIn("[4] 已并入 [3]。原先关联 [2] 消息 2，现在关联 [1] 消息 1。", checks()[0])
        self.assertFalse(checks(day(1)[:10]))
        self.assertEqual(before, self.sdb.total_changes)
        self.sdb.execute("UPDATE events SET parent=1 WHERE id=2")
        self.assertFalse(checks())
        self.sdb.execute("UPDATE events SET parent=NULL WHERE id=2")
        self.sdb.execute("INSERT INTO event_tasks VALUES (1,?,'human','','',2,0)", (SEEN,))
        self.sdb.executemany("INSERT INTO event_task_members VALUES (1,?)", [(1,), (2,)])
        self.assertFalse(checks())

    def test_same_title_compares_distinct_feeds_once_and_respects_prior_decisions(self):
        self.events(None, None, 1, 3, None)
        title = "Introducing Gemini Helium"
        found = {}
        for key, n, feed in (("a", 1, "hn"), ("b", 1, "reddit/news"), ("c", 2, "hf-blog"),
                             ("d", 3, "hn"), ("e", 4, "wechat/news"), ("f", 5, "hf-blog")):
            c = replace(card(key, "各自的中文标题 " + key, ago=10), feed=feed, original=title)
            found[key] = c
            event_merge._join(self.sdb, c, n, "alone", SEEN if key == "c" else day(3))

        def matches():
            lines = event_merge._same_titles(self.sdb, event_merge.stories(self.sdb, found), SEEN[:10], SEEN[:10])
            return [int(n) for line in lines for n in re.findall(r"\[(\d+)\]", line)]

        # Event 2 matches 1, 3 and 4. These three belong together already. Event 5 shares 2's feed.
        self.assertEqual(matches(), [1, 2, 2, 3, 2, 4])
        self.sdb.execute("UPDATE event_items SET added_at=? WHERE item='c'", (day(3),))
        self.sdb.execute("UPDATE event_items SET added_at=? WHERE item='a'", (SEEN,))
        self.assertEqual(matches(), [1, 2, 1, 5])
        self.sdb.execute("INSERT INTO event_tasks VALUES (1,?,'human','','',2,0)", (SEEN,))
        self.sdb.executemany("INSERT INTO event_task_members VALUES (1,?)", [(1,), (2,)])
        self.assertEqual(matches(), [1, 5])
        found["a"] = replace(found["a"], original="X" * 200)
        found["f"] = replace(found["f"], original="X" * 200)
        self.assertFalse(matches())  # Equal clipped prefixes do not establish equal titles.
        shared = dict.fromkeys("acf", ("model", "TelegramMessenger/TinyASR"))
        lines = event_merge._same_titles(self.sdb, event_merge.stories(self.sdb, found), SEEN[:10], SEEN[:10], shared)
        self.assertIn("相同来源标识", lines[0])
        self.assertEqual([int(n) for line in lines for n in re.findall(r"\[(\d+)\]", line)], [1, 5])

    def test_the_fuller_event_is_named_first_so_that_its_words_are_kept(self):
        self.events(None, None, None)
        found = {ident: card(ident, f"报道 {ident}") for ident in "abcd"}
        for ident, number in ("a", 1), ("b", 2), ("c", 2), ("d", 3):
            event_merge._join(self.sdb, found[ident], number, "alone", SEEN)
        self.sdb.executemany("INSERT INTO event_doubts VALUES (?,?,1)", [(1, 2), (1, 3)])
        told = event_merge.stories(self.sdb, found)
        lines = event_merge.doubts(self.sdb, told, {"1"})
        self.assertEqual([line.split("./news ")[1] for line in lines], ["events merge 2 1", "events merge 1 3"])
        self.assertEqual(event_merge.doubts(self.sdb, told, {"9"}), [])  # Neither is in the days asked about.
        event_merge._fold(self.sdb, 3, 2, SEEN)  # What is said of 3 is now said of 2, once.
        told = event_merge.stories(self.sdb, found)
        self.assertEqual([line.split("./news ")[1] for line in event_merge.doubts(self.sdb, told, {"2"})], ["events merge 2 1"])

    def test_an_old_suggestion_cannot_undo_a_split_after_one_side_gets_a_new_id(self):
        self.events(None, None, None)
        found = {ident: card(ident, f"报道 {ident}") for ident in "abc"}
        for ident, number in (("a", 1), ("b", 2), ("c", 3)):
            event_merge._join(self.sdb, found[ident], number, "alone", SEEN)
        self.sdb.execute("INSERT INTO event_doubts VALUES (1,2,1)")
        self.sdb.execute("INSERT INTO event_tasks VALUES (2,?,'human','','',2,0)", (SEEN,))
        self.sdb.executemany("INSERT INTO event_task_members VALUES (2,?)", [(1,), (3,)])
        # A person separated 3 from 1, then joined it to 2. The old suggestion now refers to this pair.
        event_merge._fold(self.sdb, 3, 2, SEEN)
        self.assertEqual(event_merge.doubts(self.sdb, event_merge.stories(self.sdb, found), {"1"}), [])


class Runs(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(brief_clients.subprocess, "run", side_effect=AssertionError))
        self.claude = self.enterContext(patch.object(brief_clients, "claude", side_effect=self.reply))
        self.codex = self.enterContext(patch.object(brief_clients, "codex", side_effect=self.reply))
        self.same, self.scans, self.reads, self.spoil = [], [], [], None
        self.related = {}  # A pattern and the pattern its event is about.
        with database(self.root) as db, db:
            db.executescript(_SCHEMA + news_text.SCHEMA)
            db.execute("INSERT INTO channel_runs(feed,observed,status,accepted,note,stopped_host) "
                       "VALUES ('test',?,'ok',1,'','')", (SEEN,))

    def add(self, feed, title, *, ago=0, url=None, label="V", what=None, role="转述", **metrics):
        url = url or "https://example.org/" + re.sub(r"\W+", "-", title)
        item = dict(uid=title, title=title, url=url, published=day(ago), metrics=metrics)
        with database(self.root) as db, db:
            db.execute("INSERT OR REPLACE INTO channel_entries VALUES (?,?,?,1,1)", (feed, title, json.dumps(item)))
        start = (NOW - timedelta(days=30)).date().isoformat()
        with read_database(self.root) as raw:
            post = next(m for m in judge.materials(raw, [], start, NOW.date().isoformat()) if m.uid == title)
        result = dict(label=label, role=role, subjects=[], what=what or title + " 的概括", facts=[], points_to=[],
                      need_more=False, reason="判断理由", title_zh=title)
        with judge.screened(self.root) as db, db:
            judge._store(db, judge._snapshot(post), judge.standard(), "model", "tester", SEEN, None, result)
        return post.id

    def group(self, title):
        return next((n for n, pattern in enumerate(self.same) if pattern in title), None)

    def reply(self, prompt, model, effort, *, output_schema, timeout):
        if "\nlines：\n" in prompt:
            rows = [line.split("｜") for line in prompt.split("\nlines：\n")[1].splitlines()]
            self.scans.append([row[3] for row in rows])
            if self.spoil == "titles":
                return {"nothing": []}
            found = {}
            for row in rows:
                if (key := self.group(row[3])) is not None:
                    found.setdefault(key, []).append(row[0])
            return {"groups": [refs for refs in found.values() if len(refs) > 1]}
        cards = json.loads(prompt.split("\ncards：\n")[1])
        self.reads.append([c["标题"] for c in cards])
        if self.spoil == "cards":
            return {"events": []}
        found, names = {}, {}
        for c in cards:
            key = self.group(c["标题"])
            found.setdefault(("p", key) if key is not None else ("r", c["ref"]), []).append(c)
        for n, key in enumerate(found, 1):
            names[key] = f"g{n}"
        events = []
        for key, group in found.items():
            several = len(group) > 1
            above = next((names[("p", self.same.index(target))] for pattern, target in self.related.items()
                          if key[0] == "p" and self.same[key[1]] == pattern and ("p", self.same.index(target)) in names),
                         "")
            events.append(dict(
                key=names[key], members=[dict(ref=c["ref"], adds="" if c.get("已有") else "补充 " + c["标题"])
                                         for c in group],
                title="事件：" + self.same[key[1]] if several else "",
                summary="几家都报道了 " + self.same[key[1]] if several else "",
                parent=above, relation="评测" if above else ""))
        return {"events": events}

    def cli(self, *args, code=0):
        out = StringIO()
        with patch("sys.argv", ["news", *args, "--data-dir", str(self.root)]), redirect_stdout(out), redirect_stderr(out):
            self.assertEqual(main(), code, out.getvalue())
        return out.getvalue()

    def events(self):
        shown = json.loads(self.cli("events", "show", "--json"))["events"]
        return {e["title"]: e for e in shown}

    def test_one_run_joins_sources_across_channels_and_later_runs_only_ask_about_what_is_new(self):
        self.same = ["Model X"]
        self.add("hf-blog", "Acme 发布 Model X，上下文 100 万")
        self.add("wechat/测试号", "Acme 的新模型 Model X 来了，支持 100 万上下文")
        self.add("hn", "一个开源的终端文件管理器", points=120)
        self.add("reddit/test", "无关的闲聊", label="L")
        self.assertIn("3 条还没有处理", self.cli("events", "status"))
        text = self.cli("events", "run", "--client", "claude")
        self.assertIn("入选 3 条，其中 3 条还没有归入事件", text)
        self.assertIn("经模型核对后并入多出处事件 2 条", text)
        self.assertIn("没有相近条目、直接单独成事件 1 条", text)
        self.assertEqual(self.claude.call_args.args[1:], ("claude-sonnet-5-6", "high"))
        # The file manager resembles nothing, so no reading of cards ever sees it.
        self.assertEqual([sorted(titles) for titles in self.reads],
                         [sorted(["Acme 发布 Model X，上下文 100 万", "Acme 的新模型 Model X 来了，支持 100 万上下文"])])
        told = self.events()
        self.assertEqual(set(told), {"事件：Model X", "一个开源的终端文件管理器"})
        event = told["事件：Model X"]
        self.assertEqual((event["summary"], event["source"], len(event["members"])), ("几家都报道了 Model X", "model", 2))
        self.assertEqual({m["channel"] for m in event["members"]}, {"hf-blog", "wechat"})
        self.assertTrue(all(m["adds"].startswith("补充 ") and m["basis"] == "model" for m in event["members"]))
        self.assertEqual(told["一个开源的终端文件管理器"]["source"], "rule")
        self.assertIn("多出处事件 1 个，共 2 条，跨渠道的 1 个", self.cli("events", "status"))

        # Nothing new, nothing asked, whichever client comes next.
        calls = self.claude.call_count
        self.assertIn("未调用模型", self.cli("events", "run", "--client", "codex"))
        self.codex.assert_not_called()

        # A later report joins the event already made. Only it and the event go to a reader.
        self.add("v2ex", "转：Model X 发布了，100 万上下文")
        self.reads.clear()
        self.cli("events", "run", "--client", "codex")
        self.assertEqual(self.codex.call_args.args[1:], ("gpt-6.3-astra", "medium"))
        self.assertEqual(self.claude.call_count, calls)
        self.assertEqual([sorted(titles) for titles in self.reads], [sorted(["事件：Model X", "转：Model X 发布了，100 万上下文"])])
        event = self.events()["事件：Model X"]
        self.assertEqual(len(event["members"]), 3)
        # What the first sources added is kept, and the event keeps its number.
        self.assertEqual(sum(m["adds"].startswith("补充 Acme") for m in event["members"]), 2)
        self.assertEqual(event["id"], told["事件：Model X"]["id"])
        text = self.cli("events", "show")
        self.assertIn("3 个出处", text)
        self.assertIn("主 ", text)

    def test_titles_find_what_wording_hides_and_related_events_stay_apart(self):
        self.same = ["布林", "评测"]
        self.related = {"评测": "布林"}
        self.add("wechat/测试号", "报道称布林介入谷歌算力分配")
        self.add("hn", "Sergey Brin reshapes Google（布林重塑谷歌）", points=50)
        self.add("v2ex", "对这件事的一篇独立评测")
        self.add("hf-blog", "对这件事的另一篇评测文章")
        self.cli("events", "run", "--client", "claude")
        self.assertEqual(len(self.scans), 1)
        told = self.events()
        self.assertEqual({t: len(e["members"]) for t, e in told.items()}, {"事件：布林": 2, "事件：评测": 2})
        self.assertEqual((told["事件：评测"]["parent"], told["事件：评测"]["relation"]), (told["事件：布林"]["id"], "评测"))
        self.assertIn("评测，关联事件", self.cli("events", "show"))

        # Without the reading of titles only what reads alike is asked about.
        other = Runs("test_one_run_joins_sources_across_channels_and_later_runs_only_ask_about_what_is_new")
        other.setUp()
        self.addCleanup(other.doCleanups)
        other.same = ["布林"]
        other.add("wechat/测试号", "报道称布林介入谷歌算力分配")
        other.add("hn", "Sergey Brin reshapes Google（布林重塑谷歌）")
        other.cli("events", "run", "--client", "claude", "--no-sweep")
        self.assertEqual((other.scans, other.reads), ([], []))
        self.assertEqual(len(other.events()), 2)

    def test_a_shared_link_needs_no_reader_and_offline_runs_never_call_one(self):
        link = "https://acme.example/blog/model-x"
        self.add("hf-blog", "Acme 发布 Model X", url=link, role="一手")
        self.add("hn", "Model X is out", url=link, points=300)
        self.add("v2ex", "Acme 发布 Model X 的讨论")
        text = self.cli("events", "run", "--offline")
        self.assertIn("未调用模型", text)
        self.assertIn("按相同原文将 2 条归为 1 个新事件。直接单独成事件 1 条", text)
        self.assertNotIn("没有相近条目", text)
        self.claude.assert_not_called()
        told = self.events()
        self.assertEqual(sorted(len(e["members"]) for e in told.values()), [1, 2])
        joined = next(e for e in told.values() if len(e["members"]) == 2)
        self.assertEqual((joined["source"], {m["basis"] for m in joined["members"]}), ("rule", {"hard"}))
        self.assertEqual(joined["members"][0]["channel"], "hf-blog")  # Its title and summary stand for the event.
        # One collected later with the same link joins at once, also without a reader.
        self.add("reddit/test", "Model X 来了", url=link)
        later = self.cli("events", "run", "--offline")
        self.assertIn("按相同原文并入已有事件 1 条", later)
        self.assertNotIn("归为", later)
        self.assertIn("新建事件 0 个", later)
        self.assertEqual(max(len(e["members"]) for e in self.events().values()), 3)
        self.assertIn("--client", self.cli("events", "run", code=1))

    def test_direct_groups_are_counted_before_card_comparison_and_across_rounds(self):
        for ago, size in ((6, 3), (0, 2)):
            for num, feed in enumerate(("hf-blog", "hn", "reddit/test")[:size]):
                self.add(feed, f"新项目 {ago} 介绍 {num}", ago=ago, url=f"https://acme.example/project/{ago}")
        with patch.object(event_merge, "_rounds", return_value=[day(6)[:10], day(0)[:10]]):
            text = self.cli("events", "run", "--client", "codex", "--no-sweep")
        self.assertIn("按相同原文将 5 条归为 2 个新事件", text)
        self.assertIn("直接单独成事件 0 条", text)
        self.assertIn("新建事件 2 个", text)
        self.codex.assert_not_called()

    def test_what_one_reading_kept_apart_stays_apart_and_a_person_has_the_last_word(self):
        self.add("hf-blog", "Acme 发布 Model X，上下文 100 万")
        self.add("wechat/测试号", "Acme 发布 Model X 实测，上下文 100 万")
        self.cli("events", "run", "--client", "claude")  # The reader saw both and left them apart.
        self.assertEqual(len(self.reads), 1)
        first, second = sorted(int(e["id"]) for e in self.events().values())
        self.same = ["Model X"]
        self.add("v2ex", "Acme 发布 Model X 了，上下文 100 万")
        self.assertNotIn("以前分开过", self.cli("events", "status"))
        self.assertIn("以前分开过的 1 对没有合并", self.cli("events", "run", "--client", "claude"))
        told = self.events()
        self.assertEqual(sorted(len(e["members"]) for e in told.values()), [1, 2])  # The new one joined only the older.
        self.assertTrue(self.cli("events", "status").endswith(f"./news events merge {first} {second}\n"))
        self.assertEqual(max(told.values(), key=lambda e: len(e["members"]))["id"], str(first))

        self.assertIn(f"并入事件 {first}", self.cli("events", "merge", str(first), str(second)))
        merged, = self.events().values()
        self.assertEqual((merged["id"], len(merged["members"])), (str(first), 3))
        self.assertNotIn("以前分开过", self.cli("events", "status"))
        # Only what the person moved is marked as theirs.
        self.assertEqual(sorted(m["basis"] for m in merged["members"]), ["alone", "human", "model"])
        self.assertIn("同一个事件", self.cli("events", "merge", str(first), str(second), code=1))
        item = merged["members"][-1]["id"]
        self.assertIn("新事件编号", self.cli("events", "split", item))
        self.assertEqual(sorted(len(e["members"]) for e in self.events().values()), [1, 2])
        # A later reading that wants them together again is not followed.
        self.add("hn", "又一篇：Acme 发布 Model X，上下文 100 万")
        self.assertNotIn("以前分开过", self.cli("events", "run", "--client", "claude"))
        self.assertNotIn("以前分开过", self.cli("events", "status"))  # Nor is the person asked again.
        told = self.events()
        self.assertEqual(sorted(len(e["members"]) for e in told.values()), [1, 3])
        self.assertEqual(next(e for e in told.values() if len(e["members"]) == 1)["members"][0]["id"], item)
        for args, message in ((("merge", "1"), "至少要给两个"), (("merge", "1", "999"), "没有编号为 999"),
                              (("split", "nothing"), "还没有归入"), (("split", item), "只有这一条")):
            self.assertIn(message, self.cli("events", *args, code=1))

    def test_words_written_for_events_that_stay_apart_go_to_neither(self):
        self.same = ["Model X 实测"]
        self.add("hf-blog", "Acme 发布 Model X，上下文 100 万")
        self.add("hn", "Acme 的 Model X 实测，上下文 100 万")
        self.add("wechat/测试号", "又一篇 Model X 实测，上下文 100 万")
        self.cli("events", "run", "--client", "claude")

        def told():
            return {e["id"]: (title, e["summary"]) for title, e in self.events().items()}

        apart = told()
        self.assertEqual(sorted(title for title, _ in apart.values()), ["Acme 发布 Model X，上下文 100 万", "事件：Model X 实测"])
        # Later readings take the two for one event, first beside something new and then together with it.
        self.same = ["Model X"]
        for title, sizes in ("Acme 发布 Model Y，上下文 100 万", [1, 1, 2]), ("Acme 发布 Model X 了，上下文 100 万", [1, 1, 3]):
            self.add("v2ex", title)
            text = self.cli("events", "run", "--client", "claude")
            self.assertEqual("以前分开过的 1 对" in text, "Model Y" in title)  # The pair is news only once.
            self.assertLessEqual({words[0] for words in apart.values()}, set(self.reads[-1]))
            self.assertEqual(sorted(len(e["members"]) for e in self.events().values()), sizes)
            self.assertLessEqual(apart.items(), told().items())

    def test_an_answer_that_fails_twice_leaves_its_items_for_the_next_run(self):
        self.same = ["Model X"]
        self.add("hf-blog", "Acme 发布 Model X，上下文 100 万")
        self.add("wechat/测试号", "Acme 发布 Model X 了，上下文 100 万")
        self.add("hn", "一个开源的终端文件管理器")
        self.spoil = "cards"
        text = self.cli("events", "run", "--client", "claude", code=1)
        self.assertIn("补问一次后仍不符合约定", text)
        self.assertIn("没有归入的条目下次运行会再处理", text)
        self.assertEqual(len(self.reads), 2)
        self.assertIn("2 条还没有处理", self.cli("events", "status"))
        self.spoil = "titles"
        text = self.cli("events", "run", "--client", "claude", code=1)
        self.assertIn("标题没有读完", text)
        self.assertEqual(len(self.reads), 2)  # Without the titles read, the day is not placed at all.
        self.spoil = None
        self.assertIn("并入多出处事件 2 条", self.cli("events", "run", "--client", "claude"))
        self.assertIn("0 条还没有处理", self.cli("events", "status"))
        with (self.root / ".events.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.assertIn("已有事件合并任务在运行", self.cli("events", "run", "--client", "claude", code=1))
        self.assertIn("正整数", self.cli("events", "run", "--client", "claude", "--limit", "0", code=1))

    def test_status_counts_new_coverage_even_when_it_joins_an_older_event(self):
        for ago in (2, 0):
            self.add("hn", f"相同原文，第{ago}天", ago=ago, url="https://example.org/same")
        self.cli("events", "run", "--offline")
        latest = self.cli("events", "status", "--since", day(0)[:10])
        self.assertIn("入选 1 条，其中 0 条还没有处理", latest)
        self.assertIn("范围内有 0 个事件", latest)
        early = self.cli("events", "status", "--through", day(1)[:10])
        self.assertIn("入选 1 条", early)
        self.assertIn("范围内有 1 个事件，共 2 条", early)

    def test_bad_batches_are_counted_and_never_reappear_in_later_rounds_of_this_run(self):
        for ago in (1, 0):
            for place, author in (("hf-blog", "甲"), ("hn", "乙")):
                self.add(place, f"Acme 发布 Model X，上下文 100 万，{author}报道第{ago}篇", ago=ago)
        self.spoil = "cards"
        bill = self.root / "usage.jsonl"
        with patch.object(event_merge, "_rounds", return_value=[day(1)[:10], day(0)[:10]]), \
                patch.dict(os.environ, MY_AI_NEWS_USAGE=str(bill)):
            text = self.cli("events", "run", "--no-sweep", "--client", "codex", code=1)
        self.assertEqual([len(batch) for batch in self.reads], [2, 2, 2, 2])
        self.assertIn("核对卡片 4 次", text)
        self.assertEqual(sum(json.loads(line)["calls"] for line in bill.read_text().splitlines()), 4)
        self.assertIn("4 条还没有处理", self.cli("events", "status"))
        self.spoil = None
        self.cli("events", "run", "--no-sweep", "--client", "codex", "--limit", "2")
        self.assertIn("2 条还没有处理", self.cli("events", "status"))

    def test_a_dead_client_stops_queued_requests_and_the_title_attempt_is_counted(self):
        self.add("hf-blog", "Acme 发布 Model X，上下文 100 万")
        self.add("hn", "Acme 发布 Model X 了，上下文 100 万")
        self.codex.side_effect = ValueError("Codex 未完成，退出码 1")
        original = event_merge.readings
        with patch.object(event_merge, "WORKERS", 1), \
                patch.object(event_merge, "readings", lambda *args: original(*args) * 6):
            text = self.cli("events", "run", "--client", "codex", code=1)
        self.assertEqual(self.codex.call_count, 1)
        self.assertIn("通读标题 1 次，核对卡片 0 次", text)
        self.assertIn("2 条还没有处理", self.cli("events", "status"))

    def test_usage_covers_a_malformed_reply_and_a_successful_local_retry(self):
        self.add("hf-blog", "Acme 发布 Model X，上下文 100 万")
        self.add("hn", "Acme 发布 Model X 了，上下文 100 万")
        bill = self.root / "usage.jsonl"

        def ask(path, task, timeout):
            result = {"events": []} if local.call_count == 1 else {
                "events": [dict(key="g", members=[dict(ref=c["ref"], adds="") for c in task["items"]],
                                title="模型发布", summary="发布模型", parent="", relation="")]}
            return result, "test", {"input_tokens": 20, "output_tokens": 4}

        with patch.dict(os.environ, MY_AI_NEWS_USAGE=str(bill)), \
                patch.object(brief_clients, "local_reader", return_value="test"), \
                patch.object(brief_clients, "local", side_effect=ask) as local:
            text = self.cli("events", "run", "--no-sweep", "--client", "local")
        self.assertIn("核对卡片 2 次", text)
        usage = [json.loads(line) for line in bill.read_text().splitlines()]
        self.assertEqual(tuple(sum(row[key] for row in usage) for key in ("calls", "input_tokens", "output_tokens")),
                         (2, 40, 8))

    def test_same_title_status_is_opt_in_read_only_and_finds_late_arrivals(self):
        title = "Introducing Gemini Helium"
        self.add("hn", title, ago=10, url="https://example.org/a")
        self.add("reddit/test", title.lower(), ago=12, url="https://example.org/b")
        self.assertIn("未发现分开的同题事件", self.cli("events", "status", "--same-title"))
        self.cli("events", "run", "--offline", "--since", day(14)[:10])
        before = self.cli("events", "show", "--json", "--since", day(14)[:10])
        self.assertNotIn(title, self.cli("events", "status"))
        check = self.cli("events", "status", "--same-title")
        self.assertEqual(check.count("- 原题"), 1)
        self.assertIn("取日 " + day(10)[:10], check)
        self.assertIn("取日 " + day(12)[:10], check)
        self.assertNotIn("events merge", check)
        self.assertIn("未发现分开的同题事件", self.cli("events", "status", "--same-title", "--through", day(1)[:10]))
        self.assertEqual(before, self.cli("events", "show", "--json", "--since", day(14)[:10]))
        self.claude.assert_not_called()
        self.codex.assert_not_called()

    def test_status_and_empty_queue_do_not_regroup_the_archive_or_open_a_model_client(self):
        self.add("hn", "一则新闻")
        with patch.object(event_merge, "Likeness", side_effect=AssertionError):
            self.cli("events", "run", "--offline")
            with patch.object(event_merge, "hard_keys", side_effect=AssertionError), \
                    patch.object(event_merge, "_reader", side_effect=AssertionError):
                self.assertIn("未调用模型", self.cli("events", "run", "--client", "local"))
                self.assertIn("0 条还没有处理", self.cli("events", "status"))
                self.assertIn("一则新闻", self.events())

    def test_refreshing_only_events_does_not_rewrite_previous_details_or_keep_a_split_link(self):
        left = self.add("hn", "一篇发布")
        right = self.add("hf-blog", "另一篇报道")
        self.cli("events", "run", "--offline")
        before = web.Library(self.root, raw_marker="stable")
        event_merge.merge(self.root, [1, 2])
        joined = web.Library(self.root, previous=before, raw_marker="stable")
        event_merge.split(self.root, right)
        split = web.Library(self.root, previous=joined, raw_marker="stable")
        for item in (left, right):
            with self.subTest(item=item):
                self.assertNotIn("event", before.entries[item].detail)
                self.assertEqual(joined.entries[item].detail["event"]["count"], 2)
                self.assertNotIn("event", split.entries[item].detail)
        self.assertTrue(split.same_pages(web.Library(self.root)))

    def test_matching_link_is_provisional_then_later_than_the_saved_summary(self):
        self.same = ["Model X"]
        url = "https://example.org/launch-x"
        self.add("hf-blog", "Model X 开放试用", url=url, role="一手")
        self.add("hn", "Model X 开始试用")
        self.cli("events", "run", "--client", "codex")
        late = self.add("reddit/test", "用户转发试用地址", url=url)
        key = "event:i" + late
        before = web.Library(self.root, raw_marker="stable")
        shown = before.event(key)
        self.assertTrue(shown["synthesized"])
        self.assertFalse(shown["pending"])
        self.assertEqual([m["id"] for m in shown["members"] if m.get("pending")], [late])
        with patch.object(event_merge, "_now", return_value=day(-1)):
            self.cli("events", "run", "--offline")
        after = web.Library(self.root, previous=before, raw_marker="stable")
        self.assertFalse(after.same_pages(before))
        self.assertEqual(before.event(key), shown)
        updated = after.event(key)
        self.assertEqual(shown["summary"], updated["summary"])
        self.assertFalse(any(m.get("pending") for m in updated["members"]))
        self.assertEqual([m["id"] for m in updated["members"] if m.get("after_summary")], [late])
        # Equal times, a date, or a time without a zone cannot prove the source joined later.
        with judge.screened(self.root) as db, db:
            saved = db.execute("SELECT updated_at FROM events").fetchone()[0]
            for stamp in (saved, day(-2)[:10], day(-2)[:19]):
                db.execute("UPDATE event_items SET added_at=? WHERE item=?", (stamp, late))
                story = event_merge.stories(db, event_merge.cards(after))[updated["id"].split(":")[1]]
                self.assertFalse(story.after_summary, stamp)

    def test_old_event_links_follow_pending_items_and_successive_merges_without_listing_aliases(self):
        item = self.add("hn", "最早的一条")
        self.add("hf-blog", "另一条")
        self.add("wechat/测试号", "最新的一条")
        pending = "event:i" + item
        self.assertTrue(web.Library(self.root).event(pending)["pending"])
        self.cli("events", "run", "--offline")
        first = int(self.events()["最早的一条"]["id"])
        second, third = sorted({1, 2, 3} - {first})
        for keep, drop in ((second, first), (third, second)):
            event_merge.merge(self.root, [keep, drop])
        library = web.Library(self.root)
        current = library.event(f"event:{third}")
        self.assertEqual(len(current["members"]), 3)
        self.assertEqual(library.feed({"tab": "events"})["matched"], 1)
        for old in (pending, f"event:{first}", f"event:{second}"):
            self.assertEqual(library.event(old), current)
        self.add("hn", "最早的一条", label="L")
        self.assertIsNone(web.Library(self.root).event(pending))

    def test_a_manual_change_cannot_race_a_reader_using_the_old_members(self):
        item = self.add("hn", "第一篇")
        self.add("hf-blog", "第二篇")
        self.cli("events", "run", "--offline")
        with (self.root / ".events.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            for args in (("merge", "1", "2"), ("split", item)):
                self.assertIn("已有事件合并任务在运行", self.cli("events", *args, code=1))
        self.assertEqual(len(self.events()), 2)

    def test_a_single_surviving_source_does_not_keep_a_summary_of_removed_sources(self):
        self.same = ["Model X"]
        title = "Model X 发布"
        self.add("hf-blog", title)
        other = self.add("hn", "Model X 实测")
        self.cli("events", "run", "--client", "codex")
        self.assertIn("事件：Model X", self.events())
        self.add("hn", "Model X 实测", label="L")
        self.assertEqual(self.events()[title]["summary"], title + " 的概括")
        self.assertFalse(web.Library(self.root).event("event:" + self.events()[title]["id"])["synthesized"])
        self.add("hn", "Model X 实测")
        self.assertIn("事件：Model X", self.events())
        event_merge.split(self.root, other)
        self.assertEqual(set(self.events()), {title, "Model X 实测"})

    def test_related_dates_describe_the_oldest_source_even_when_the_lead_is_newer(self):
        self.same = ["评测", "Model X"]
        self.related = {"评测": "Model X"}
        with patch(__name__ + ".day", return_value=day(0)[:10]):
            lead = self.add("hf-blog", "Acme 发布 Model X", role="一手")
        early = self.add("hn", "试用 Model X", ago=2)
        review = self.add("v2ex", "Model X 评测", ago=1)
        self.add("hf-blog", "Model X 评测之二")
        self.cli("events", "run", "--client", "codex")
        lib = web.Library(self.root)
        child = lib.event(lib.entries[review].detail["event"]["id"])
        parent = lib.event(child["above"]["id"])
        self.assertEqual(parent["members"][0]["id"], lead)
        self.assertNotEqual(parent["members"][0]["day"], parent["day"])
        for target, sources in [(child["above"], (lead, early)), (parent["near"][0], (review,))]:
            expected = []
            for source in sources:
                entry = lib.entries[source]
                expected.append(dict(value=entry.published or entry.info["day"], basis=entry.info["basis"]))
            self.assertCountEqual(target["source_dates"], expected)
            self.assertNotIn("source_dates", lib.told[target["id"]].info)

    def test_the_list_folds_a_chain_but_the_detail_and_cli_link_the_actual_target(self):
        first = self.add("hn", "发布预告")
        second = self.add("hf-blog", "正式发布")
        third = self.add("v2ex", "评论正式发布")
        self.cli("events", "run", "--offline")
        with judge.screened(self.root) as db, db:
            ids = {item: number for item, number in db.execute("SELECT item,event_id FROM event_items")}
            db.execute("UPDATE events SET parent=?, relation='后续' WHERE id=?", (ids[first], ids[second]))
            db.execute("UPDATE events SET parent=?, relation='评论' WHERE id=?", (ids[second], ids[third]))
        a, b, c = ["event:" + str(ids[item]) for item in (first, second, third)]
        library = web.Library(self.root)
        self.assertEqual(library.feed({"tab": "events"})["matched"], 1)
        rows = library.feed({"tab": "events", "related": "flat"})["items"]
        self.assertCountEqual([r["id"] for r in rows], [a, b, c])
        self.assertEqual({t["id"] for t in library.event(a)["near"]}, {b, c})
        self.assertEqual([t["id"] for t in library.event(b)["near"]], [c])
        self.assertEqual(library.event(c)["above"]["id"], b)
        self.assertEqual(self.events()["评论正式发布"]["parent"], str(ids[second]))
        self.add("hf-blog", "正式发布", label="L")
        library = web.Library(self.root)
        self.assertIsNone(library.event(c)["above"])
        self.assertEqual(library.feed({"tab": "events"})["matched"], 2)

    def test_firsthand_sources_must_belong_to_the_selected_feed(self):
        link = "https://example.org/model"
        lead = self.add("hf-blog", "发布模型", url=link, role="一手")
        self.add("hn", "讨论模型", url=link, role="讨论")
        self.add("reddit/share", "转载发布", url=link)
        self.add("reddit/teamA", "介绍模型", url=link, role="一手", ago=2)
        target = self.add("reddit/teamB", "联合发布", url=link, role="一手")
        self.add("v2ex", "其他消息", role="")
        lib = web.Library(self.root)
        scope = dict(tab="events", event_kind="firsthand")
        result = lib.feed(scope)
        row, = result["items"]
        self.assertTrue(row["pending"])
        self.assertEqual((row["count"], result["events"]["firsthand"]), (5, 3))
        self.assertEqual(result["counts"]["@reddit"], 1)
        self.assertEqual(lib.feed(dict(scope, source="@reddit"))["events"]["firsthand"], 2)
        for source in ("hn", "reddit/share", "v2ex"):
            self.assertNotIn(source, result["counts"])
            self.assertEqual(lib.feed(dict(scope, source=source))["matched"], 0)
        params = dict(scope, source="reddit/teamB")
        query = dict(params, q="转载发布")
        selected, = lib.feed(query)["items"]
        self.assertEqual(selected["id"], row["id"])
        before = lib.event(row["id"])
        members = lib.event(row["id"], params)["members"]
        self.assertEqual([m["id"] for m in members[:2]], [lead, target])
        self.assertEqual([m["id"] for m in members if m.get("firsthand_match")], [target])
        self.assertEqual(len(members), 5)
        search = lib.event(row["id"], query)["members"]
        self.assertFalse(any(m.get("firsthand_match") for m in search))
        self.assertEqual([m["id"] for m in search], [m["id"] for m in before["members"]])
        self.assertEqual(lib.event(row["id"]), before)

    def test_late_selections_use_first_admission_even_on_a_day_without_arrivals(self):
        first = self.add("hn", "读完才入选")
        self.add("v2ex", "当时已入选")
        self.add("hf-blog", "没有入选", label="M")
        with database(self.root) as db, db:
            db.execute("UPDATE channel_runs SET observed=?", (day(2),))
        with judge.screened(self.root) as db, db:
            db.execute("UPDATE judgments SET judged_at=? WHERE feed='v2ex'", (day(2),))
            db.execute("UPDATE judgments SET judged_at=? WHERE feed='hn'", (day(1),))
        library = web.Library(self.root)
        yesterday = web._collection_day(day(1))
        board = web_overview.overview(library, self.root, yesterday)
        self.assertEqual(board["late"], 1)
        self.assertEqual(board["history"][-1]["raw"], 0)
        self.assertFalse(board["digest"])
        params = dict(tab="events", start=yesterday, end=yesterday, related="flat")
        self.assertEqual(library.feed(params)["matched"], 0)
        params["event_kind"] = "late"
        answer = library.feed(params)
        row, = answer["items"]
        self.assertEqual(row["id"], "event:i" + first)
        self.assertEqual(row["late_at"][:10], yesterday)
        self.assertEqual(row["collected_day"], web._collection_day(day(2)))
        self.assertEqual(library.feed(dict(params, source="v2ex"))["matched"], 0)
        self.assertEqual(library.feed(dict(params, q="读完"))["matched"], 1)
        self.assertEqual(library.feed(dict(params, start=web._collection_day(day(0)), end=""))["matched"], 0)
        self.assertEqual(library.feed(dict(params, end=web._collection_day(day(2)), start=""))["matched"], 0)
        self.assertEqual(library.feed(dict(tab="events", event_kind="late"))["matched"], 1)
        self.assertTrue(all("late_at" not in row for row in library.feed(dict(tab="events"))["items"]))

    def test_later_sources_can_be_found_on_each_of_their_collection_days(self):
        self.same = ["Model X"]
        self.add("hf-blog", "Model X 发布", role="一手")
        self.add("hn", "Model X 转述")
        mid = self.add("wechat/测试号", "Model X 中文报道")
        last = self.add("v2ex", "Model X 讨论")
        self.cli("events", "run", "--client", "codex")
        with database(self.root) as db, db:
            db.execute("UPDATE channel_runs SET observed=? WHERE id=1", (day(2),))
            for feed, stamp in (("wechat/测试号", day(1)), ("v2ex", day(0))):
                run = db.execute("INSERT INTO channel_runs(feed,observed,status,accepted,note,stopped_host) "
                                 "VALUES (?,?,'ok',1,'','')", (feed, stamp)).lastrowid
                db.execute("UPDATE channel_entries SET first_run=?,last_run=? WHERE feed=?", (run, run, feed))
        library = web.Library(self.root)
        yesterday = web._collection_day(day(1))
        params = dict(tab="events", start=yesterday, end=yesterday)
        self.assertEqual(library.feed(params)["matched"], 0)
        self.assertEqual(web_overview.overview(library, self.root, yesterday)["additions"], 1)
        self.assertEqual(web_overview.overview(library, self.root, web._collection_day(day(2)))["additions"], 0)
        params["event_kind"] = "updates"
        answer = library.feed(params)
        row, = answer["items"]
        self.assertEqual((row["count"], row["added_count"], row["added_seen"]), (4, 1, day(1)))
        self.assertEqual((answer["counts"]["@wechat"], answer["counts"].get("v2ex", 0)), (1, 0))
        self.assertEqual(answer["events"]["additions"], 1)
        self.assertEqual(library.feed(dict(params, source="hf-blog"))["matched"], 0)
        members = library.event(row["id"], params)["members"]
        self.assertEqual((members[0]["feed"], members[1]["id"]), ("hf-blog", mid))
        self.assertEqual([m["id"] for m in members if m.get("added")], [mid])
        self.assertNotIn("added", next(m for m in members if m["id"] == last))
        all_days = dict(tab="events", event_kind="updates")
        both, = library.feed(all_days)["items"]
        self.assertEqual((both["added_count"], both["added_seen"]), (2, day(0)))
        older, = library.feed(dict(all_days, source="@wechat"))["items"]
        self.assertEqual(older["added_seen"], day(1))
        self.assertEqual(library.feed(dict(all_days, end=web._collection_day(day(2))))["matched"], 0)
        ordinary, = library.feed({"tab": "events"})["items"]
        self.assertEqual(ordinary["seen"], day(2))
        self.assertNotIn("added_count", ordinary)

    def test_the_same_page_can_have_different_saved_text_without_changing_the_event(self):
        url = "https://example.org/release"
        hn = self.add("hn", "介绍", url=url)
        post = self.add("reddit/test", "转述", url=url)
        lib = web.Library(self.root)
        key = lib.entries[hn].detail["event"]["id"]
        before = lib.event(key)
        times = {hn: day(2), post: day(1)}
        for k, at in times.items():
            lib.entries[k].detail.update(body_at=at, body_source=url, body_kind="原文", body="正文 " + at)
        self.assertEqual(lib.item(hn)["other_reading"], dict(id=post, at=day(1)))
        after = lib.event(key)
        self.assertEqual({m["id"]: m.pop("copy_at") for m in after["members"]}, times)
        self.assertEqual(before, after)
        lib.entries[hn].detail["body"] = lib.entries[post].detail["body"]
        self.assertEqual(lib.event(key), before)

    def test_events_expose_linked_projects_without_equating_them_to_the_source(self):
        url = "https://github.com/Acme/Aide"
        link = dict(repo="acme/aide", kind="项目", url=url)
        main = self.add("hn", "开源项目 Aide", url=url, references=[link])
        post = self.add("v2ex", "迁移经验", references=[
            dict(link, url=url + "#readme"), link,
            dict(link, kind="issue", url=url + "/issues/1"),
            dict(link, url="https://example.net/Acme/Aide"),
            dict(link, repo="elsewhere/tool", url="https://github.com/another/tool")])
        mention = self.add("hf-blog", "编辑点评", what="文末提及 " + url)
        lib = web.Library(self.root)
        feed = lib.feed({"tab": "events", "q": url})
        parts = [lib.event(row["id"])["members"][0] for row in feed["items"]]
        self.assertEqual([row["id"] for row in parts], [main, post, mention])
        self.assertEqual(parts[1]["projects"], [dict(repo="acme/aide", url=url)])
        self.assertNotIn("projects", parts[0])
        self.assertNotIn("projects", parts[2])
        matches = [lib.event(row["id"], {"q": url})["members"][0]["link_match"] for row in feed["items"]]
        self.assertEqual(matches, [dict(kind="url", url=url), dict(kind="project", url=url), dict(kind="mention")])
        for row, part in zip(feed["items"], parts):
            self.assertEqual(lib.event(row["id"])["members"], [part])
        for tab in ("raw", "screened"):
            query = dict(tab=tab, q=url.lower() + "/", source="v2ex")
            self.assertEqual([r["id"] for r in lib.feed(query)["items"]], [post])
            self.assertEqual(lib.feed(dict(query, q=url + "/issues/1"))["matched"], 0)

    def test_project_search_handles_clone_and_expanded_http_links_without_moving_sources(self):
        page = "https://github.com/Team/Helper"
        old = "http://github.com/Team/Helper"
        main = self.add("hn", "Helper homepage", url=page)
        post = self.add("x/outside-list", "Team demo", handle="demo", links=[old])
        repo = dict(repo="team/helper", kind="项目", url=page)
        clone = dict(repo="team/helper.git", kind="项目", url=page + ".git")
        note = self.add("v2ex", "Trying Helper", references=[repo, clone])
        self.add("v2ex", "Another post", links=[old])
        lib = web.Library(self.root)
        for q in (page, old, page.upper() + ".git/", old + ".git"):
            with self.subTest(q=q):
                params = dict(tab="events", q=q)
                members = [lib.event(r["id"], params)["members"][0] for r in lib.feed(params)["items"]]
                self.assertEqual(members[0]["id"], main)
                self.assertEqual({m["id"] for m in members}, {main, post, note})
                for m in members[1:]:
                    self.assertEqual(m["projects"], [dict(repo="team/helper", url=page)])
                    self.assertEqual(m["link_match"], dict(kind="project", url=page))
        self.assertEqual(lib.entries[post].detail["fields"]["links"], [old])
        self.assertEqual(lib.feed(dict(tab="events", q=page + "/issues/2"))["matched"], 0)
        entry = lib.entries[note]
        entry.detail["fields"]["references"] = [clone, dict(repo, url=page + "#readme")]
        self.assertEqual(entry.projects(), [dict(repo="team/helper", url=page + "#readme")])

    def test_expanded_x_links_must_be_github_project_pages(self):
        links = ["http://github.com/" + path for path in (
            "apps/demo", "orgs/Team", "topics/ai", "settings/profile", "sponsors/Team",
            "Team/Helper/pull/1", "Team/Helper/blob/main/file", "Team/Helper/releases/tag/v1",
            "Team/..", "Team/.git", "Team/Other.git.git", "Team/Helper?next=option")]
        links.extend(["http://github.com@other.example/Team/Helper", "http://github.com.test/Team/Helper",
                      "http://github.com:8888/Team/Helper"])
        entry = web.Entry({"channel": "x"}, {"fields": {"links": links}}, [], "", "", "")
        self.assertEqual(entry.projects(), [])

    def test_project_text_alias_does_not_hide_a_literal_match_in_a_followup(self):
        self.same = ["评测", "Model X"]
        self.related = {"评测": "Model X"}
        older, page = "http://github.com/Team/Tool", "https://github.com/Team/Tool"
        post = self.add("hf-blog", "Acme 发布 Model X", what="项目：[介绍](" + older + ")")
        self.add("wechat/测试号", "Acme 的新模型 Model X")
        test = self.add("v2ex", "Model X 评测", what="给出 " + page + "。")
        self.add("hf-blog", "另一次评测")
        self.cli("events", "run", "--client", "claude")
        lib = web.Library(self.root)
        lib.feed({"q": "Model X"})
        lib.feed({"q": "https://example.org/story"})
        self.assertNotIn("_mentioned_projects", vars(lib))
        child, parent = lib.feed({"q": page, "tab": "events"})["items"]
        self.assertEqual(child["parent"], parent["id"])
        members = lib.event(parent["id"], {"q": page})["members"]
        mention, = [m for m in members if m.get("link_match")]
        self.assertEqual((mention["id"], mention["link_match"]), (post, dict(kind="mention")))
        self.assertNotIn("projects", mention)
        for tab in ("screened", "raw"):
            self.assertEqual([r["id"] for r in lib.feed(dict(q=page, tab=tab))["items"]], [test, post])
            scoped = dict(tab=tab, q=page.upper() + ".git/", source="hf-blog")
            self.assertEqual([r["id"] for r in lib.feed(scoped)["items"]], [post])
        self.assertEqual(lib.item(post, page)["project_mention"], older.lower())
        self.assertNotIn("project_mention", lib.item(post))
        self.assertNotIn("project_mention", lib.item(post, page + " 其他"))

    def test_only_complete_project_text_gets_a_search_alias(self):
        url = "http://github.com/team/helper"
        self.assertEqual(list(web._project_mentions("见 " + url + ".git.")), [("repo:team/helper", url + ".git")])
        for avoid in ("topics/ai", "team/helper/pull/1", "team/helper/issues", "team/other.git.git",
                      "team/helper/blob/main/file", "team/helper/releases/tag/v1", "team/helper?data=1"):
            self.assertFalse(list(web._project_mentions("http://github.com/" + avoid)))
        for other in ("not" + url, "https://example.org/?next=" + url, "https://github.com.evil/team/helper"):
            self.assertFalse(list(web._project_mentions(other)))

    def test_product_recheck_link_stays_with_its_launch_when_another_day_uses_the_same_page(self):
        base = "https://www.producthunt.com/products/"
        old, current = base + "maker", base + "tool"
        first = self.add("producthunt", "语音会议", ago=1, url=old, listed=day(1)[:10], listed_url=current)
        second = self.add("producthunt", "声音生成", url=current, listed=day(0)[:10])
        lib = web.Library(self.root)
        query = dict(tab="events", q=current)
        rows = lib.feed(query)["items"]
        parts = [lib.event(row["id"], query)["members"][0] for row in rows]
        found = {m["id"]: m for m in parts}
        self.assertEqual((found[first]["url"], found[first]["listed_url"]), (old, current))
        self.assertNotIn("listed_url", found[second])
        self.assertEqual([m["link_match"]["url"] for m in parts], [current, current])
        self.assertTrue(all("listed_url" not in row for row in rows))

    def test_link_matches_use_the_stored_post_and_exclude_quoted_posts_and_reply_parents(self):
        first = "https://x.com/source/status/"
        post = self.add("hn", "编程助手演示", url=first + "5")
        lib = web.Library(self.root)
        key = next(iter(lib.told))
        entry = lib.entries[post]
        entry.detail["post"] = dict(posts=[dict(url=first + "5"), dict(url=first + "6", quoted=[dict(url=first + "7")])],
                                    parent=dict(url=first + "4"))
        entry.detail["discussion"] = talk = "https://example.org/talk/10"

        def match(q):
            return lib.event(key, {"q": q})["members"][0].get("link_match")

        self.assertEqual(match("https://twitter.com/alias/status/6?s=1"), dict(kind="post", url=first + "6"))
        self.assertEqual(match(first + "5"), dict(kind="url", url=first + "5"))
        self.assertEqual(match(talk), dict(kind="discussion", url=talk))
        for q in (first + "4", first + "7", "https://example.org/status/6", first + "6 演示", "演示", ""):
            self.assertIsNone(match(q))

    def test_an_exact_link_in_a_related_event_precedes_mentions_in_the_main_event(self):
        self.same = ["评测", "Model X"]
        self.related = {"评测": "Model X"}
        url = "https://example.org/tests/22"
        self.add("hf-blog", "Acme 发布 Model X 上下文 100 万", role="一手", what="另见 " + url)
        self.add("wechat/测试号", "Acme 的新模型 Model X 来了，支持 100 万上下文")
        review = self.add("v2ex", "Model X 评测 实测 100 万上下文", url=url)
        self.add("hf-blog", "Model X 评测之二：100 万上下文够用吗")
        self.cli("events", "run", "--client", "claude")
        lib = web.Library(self.root)
        for tab in ("raw", "screened"):
            feed = lib.feed({"q": url, "tab": tab})
            self.assertEqual((feed["items"][0]["id"], feed["matched"], feed["events_count"]), (review, 2, 2))
        child, parent = lib.feed({"q": url, "tab": "events"})["items"]
        self.assertEqual(child["parent"], parent["id"])
        self.assertEqual(parent["shown"], 0)
        self.assertEqual(lib.feed({"q": "Model X", "tab": "events"})["matched"], 1)

    def test_event_search_can_match_words_in_different_sources_and_the_joint_title(self):
        self.same = ["Model X"]
        self.add("hf-blog", "Acme 发布 Model X，代号 Straße", role="一手")
        self.add("wechat/测试号", "Model X 上线 🚀，开放体验")
        self.cli("events", "run", "--client", "codex")
        lib = web.Library(self.root)
        query = "事件：MODEL　STRASSE\t开放体验  🚀"
        feed = lib.feed({"tab": "events", "q": query})
        self.assertEqual([item["count"] for item in feed["items"]], [2])
        self.assertEqual(lib.feed({"tab": "raw", "q": query})["matched"], 0)
        self.assertEqual(lib.feed({"tab": "events", "q": query + " 不存在"})["matched"], 0)

        key = feed["items"][0]["id"]

        def matches(text):
            row = lib.event(key, {"q": text})
            return [m.get("term_match") for m in row["members"]]

        self.assertEqual(matches(query), ["some", "some"])
        self.assertEqual(matches("STRASSE Straße"), ["all", None])
        self.assertEqual(matches("MODEL　开放体验"), [None, "all"])
        self.assertEqual(matches("事件： 开放体验"), [None, "some"])
        self.assertEqual(matches(query + " 不存在"), [None, None])
        self.assertEqual(matches("Model"), [None, None])
        self.assertEqual(matches(""), [None, None])
        self.assertEqual(lib.feed({"tab": "events", "q": query}), feed)

    def test_the_reader_lists_events_beside_the_items_and_links_each_item_to_its_event(self):
        self.same = ["评测", "Model X"]
        self.related = {"评测": "Model X"}
        first = self.add("hf-blog", "Acme 发布 Model X，上下文 100 万", role="一手")
        self.add("wechat/测试号", "Acme 的新模型 Model X 来了，支持 100 万上下文")
        review = self.add("v2ex", "Model X 评测：实测 100 万上下文")
        self.add("hf-blog", "Model X 评测之二：100 万上下文够用吗")
        lone = self.add("hn", "一个开源的终端文件管理器", points=120)
        library = web.Library(self.root)
        feed = library.feed({"tab": "events"})
        # Before any run every selected item is listed by itself, so none goes missing.
        self.assertEqual((feed["tab"], feed["matched"], feed["events"]["waiting"]), ("events", 5, 5))
        self.cli("events", "run", "--client", "claude")
        library = web.Library(self.root)
        feed = library.feed({"tab": "events"})
        self.assertEqual((feed["matched"], feed["events"]["waiting"], feed["events"]["several"], feed["events"]["items"]),
                         (2, 0, 2, 5))
        top = feed["items"][0]
        self.assertEqual((top["title"], top["count"], top["shown"], top["places"]), ("事件：Model X", 2, 1, ["Hugging Face", "公众号"]))
        self.assertEqual(library.feed({"tab": "raw"})["events_count"], 2)
        self.assertEqual(library.feed({"tab": "events", "related": "flat"})["matched"], 3)
        self.assertEqual([row["nested"] for row in library.feed({"tab": "events", "related": "flat"})["items"]],
                         [False, True, False])
        self.assertEqual(library.feed({"tab": "events", "q": "文件管理器"})["matched"], 1)
        self.assertEqual(library.feed({"tab": "events", "source": "v2ex"})["items"][0]["title"], "事件：评测")
        self.assertEqual(library.feed({"tab": "events", "source": "v2ex"})["counts"]["hf-blog"], 2)
        self.assertEqual(library.feed({"tab": "events", "start": "2000-01-01", "end": "2000-01-02"})["matched"], 0)
        detail = library.event(top["id"])
        self.assertEqual([m["id"] for m in detail["members"]][0], first)
        self.assertEqual((detail["members"][0]["adds"], detail["made"], detail["above"]),
                         ("补充 Acme 发布 Model X，上下文 100 万", "model", None))
        self.assertEqual([(near["title"], near["relation"]) for near in detail["near"]], [("事件：评测", "评测")])
        self.assertEqual(library.event(detail["near"][0]["id"])["above"]["id"], top["id"])
        self.assertIsNone(library.event("event:999"))
        # An item read on its own says which event it belongs to. One that stands alone says nothing.
        self.assertEqual(library.entries[first].detail["event"], dict(id=top["id"], title="事件：Model X", count=2,
                                                                      related=1, relation=""))
        self.assertEqual(library.entries[review].detail["event"]["relation"], "评测")
        self.assertNotIn("event", library.entries[lone].detail)
        # The other tabs still list every item by itself.
        self.assertEqual(library.feed({"tab": "screened"})["matched"], 5)
