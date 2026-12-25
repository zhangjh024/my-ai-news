"""Offline runs of the second pass: from selected items to events, their sources and the reader."""

from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
import fcntl
from io import StringIO
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from my_ai_news import brief_clients, event_merge, judge, news_text, web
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
        self.claude.assert_not_called()
        told = self.events()
        self.assertEqual(sorted(len(e["members"]) for e in told.values()), [1, 2])
        joined = next(e for e in told.values() if len(e["members"]) == 2)
        self.assertEqual((joined["source"], {m["basis"] for m in joined["members"]}), ("rule", {"hard"}))
        self.assertEqual(joined["members"][0]["channel"], "hf-blog")  # Its title and summary stand for the event.
        # One collected later with the same link joins at once, also without a reader.
        self.add("reddit/test", "Model X 来了", url=link)
        self.assertIn("按相同原文并入已有事件 1 条", self.cli("events", "run", "--offline"))
        self.assertEqual(max(len(e["members"]) for e in self.events().values()), 3)
        self.assertIn("--client", self.cli("events", "run", code=1))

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
