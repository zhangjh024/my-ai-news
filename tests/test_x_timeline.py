from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
import fcntl
from io import StringIO
import json
from pathlib import Path
import random
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fake_x import ago, HANDLE, person, post, Service, thread
from my_ai_news import gather, state, x_accounts, x_found, x_posts, x_timeline
from my_ai_news.__main__ import main
from my_ai_news.http import CollectionError, NotFound, Restricted
from my_ai_news.state import read_database

SAM = person("sama", "1605")
OTHER = person("someone", "99")
OLD = dict(days=9)
DOWN = CollectionError("HTTP 500")


class TimelineTest(TestCase):
    def setUp(self):
        self.data = Path(self.enterContext(TemporaryDirectory()))
        self.service = Service()
        self.enterContext(patch("my_ai_news.http.Client", return_value=self.service))
        self.sleep = self.enterContext(patch.object(x_timeline.time, "sleep"))

    def gather(self, *args, handles=(HANDLE,)):
        out, err = StringIO(), StringIO()
        named = [part for h in handles for part in ("--x-handle", h)]
        with patch("sys.argv", ["news", "gather", "--channel", "x", "--data-dir", str(self.data), *named,
                                *map(str, args)]), redirect_stdout(out), redirect_stderr(err):
            code = main()
        return code, out.getvalue(), err.getvalue()

    def rows(self, sql, *args):
        with read_database(self.data) as db:
            return [tuple(r) for r in db.execute(sql, args)]

    def entries(self):
        return {uid: json.loads(item) for uid, item in self.rows("SELECT uid,item FROM channel_entries")}

    def body(self, uid):
        return self.rows("SELECT body FROM channel_bodies WHERE uid=?", uid)[0][0]

    def runs(self):
        return self.rows("SELECT feed,status,accepted,note FROM channel_runs ORDER BY id")

    def old(self):
        return post(ago(**OLD), "Old news")

    def mark(self):
        """Up to when the account counts as read without a hole."""
        return datetime.fromisoformat(self.rows("SELECT through FROM x_read WHERE feed='x/openai'")[0][0])

    def last_read(self, at):
        with x_timeline.database(self.data) as db:
            gather.prepare(db)
            db.executescript(x_timeline.SCHEMA)
            with db:
                db.execute("INSERT OR REPLACE INTO x_read VALUES ('x/openai', ?)", (at.isoformat(),))

    def together(self):
        """The posts of every entry."""
        found = {}
        for uid, number in self.rows("SELECT uid,post_id FROM x_parts WHERE role='post' ORDER BY post_id"):
            found.setdefault(uid, []).append(number)
        return found

    def test_keeps_own_posts_and_only_counts_the_rest(self):
        repo = "https://github.com/Acme/Widget"
        plain = post(ago(hours=9), f"New widget\n\n{repo}", links=[repo], likes=7)
        quoted = post(ago(hours=8), "Look", quote=post(ago(hours=20), "Their news", author=OTHER))
        asked = post(ago(hours=7), "How?", author=OTHER)
        long = post(ago(hours=6), "@someone " + "because " * 30, answers=asked)
        liked = post(ago(hours=5), "@someone yes", answers=asked, likes=1000)
        short = post(ago(hours=4), "@someone thanks", answers=asked)
        repost = post(ago(hours=3), "Theirs", author=OTHER, reposted_by=dict(id="4398626122"))
        self.service.timeline([self.old(), short, asked, liked, long, repost, quoted, plain], [self.old()])
        code, out, err = self.gather()
        self.assertEqual((code, err), (0, ""))
        self.assertIn("原创 1、引用 1、回复 2，没收普通回复 1 条、转发约 1 条", out)
        entries = self.entries()
        self.assertEqual(set(entries), {r["id"] for r in (plain, quoted, long, liked)})
        item = entries[plain["id"]]
        self.assertEqual((item["title"], item["url"]), ("New widget", f"https://x.com/OpenAI/status/{plain['id']}"))
        self.assertEqual({k: item["metrics"][k] for k in ("kind", "entry", "likes", "views", "links", "posts")}, dict(
            kind="original", entry="fxtwitter", likes=7, views=90, links=[repo], posts=1))
        self.assertEqual(item["metrics"]["references"], [dict(repo="acme/widget", kind="项目", url=repo)])
        self.assertNotIn("review", item["metrics"])
        self.assertEqual(self.body(plain["id"]), f"New widget\n\n{repo}")
        self.assertEqual(entries[quoted["id"]]["metrics"]["quoted_author"], "someone")
        self.assertEqual(entries[long["id"]]["metrics"]["reply_to"], "someone")
        context = self.rows("SELECT uid,role,beside,author,text FROM x_parts WHERE role!='post' ORDER BY role,uid")
        self.assertEqual(context, [(long["id"], "parent", long["id"], "someone", "How?"),
                                   (liked["id"], "parent", liked["id"], "someone", "How?"),
                                   (quoted["id"], "quoted", quoted["id"], "someone", "Their news")])
        self.assertEqual(self.service.count("thread") + self.service.count("status"), 0)
        self.assertEqual(len(list((self.data / "raw" / "x").glob("*/*/*.gz"))), 2)

    def test_a_reply_can_point_to_an_unlisted_continuation_but_is_not_part_of_it(self):
        first = post(ago(hours=3), "The announcement")
        more = post(ago(hours=2), "The code", answers=first, links=["https://github.com/team/source"])
        hint = post(ago(hours=1), "A comment", answers=more, author=OTHER)
        another = post(ago(minutes=20), "Another comment", answers=more, author=SAM)
        self.service.timeline([first, hint, another], [self.old()])
        self.service.status(more)
        for _ in range(2):
            self.assertEqual(self.gather()[0], 0)
            self.assertEqual(self.together(), {first["id"]: [first["id"], more["id"]]})
            metrics = self.entries()[first["id"]]["metrics"]
            self.assertEqual((metrics["kind"], metrics["posts"]), ("thread", 2))
            self.assertEqual(metrics["references"][0]["repo"], "team/source")
            self.assertNotIn("comment", self.body(first["id"]))
        self.assertEqual(self.service.count("status"), 1)

    def test_lookups_from_comments_are_bounded_and_check_identity_and_parent(self):
        first = post(ago(hours=4), "First")
        later = [post(ago(minutes=n), "Extra", answers=first) for n in (20, 170, 180)]
        hints = [post(ago(minutes=1), "Comment", answers=p, author=OTHER) for p in later]
        self.service.timeline([first, *hints], [self.old()])
        self.service.status(later[0])
        self.service.status(later[1] | dict(author=person(HANDLE, "77")))
        self.service.status(later[2] | dict(replying_to=None))
        self.assertEqual(self.gather()[0], 0)
        self.assertEqual(self.together(), {first["id"]: [first["id"]]})
        self.assertEqual([s for s in self.service.asked if s.startswith("status/")],
                         ["status/" + p["id"] for p in reversed(later[1:])])

    def test_a_hint_cannot_change_an_older_entry_but_a_listed_post_still_can(self):
        first = post(ago(hours=3), "First")
        later = post(ago(hours=2), "Late addition", answers=first)
        hint = post(ago(hours=1), "Comment", answers=later, author=OTHER)
        self.service.timeline([first], [self.old()])
        self.assertEqual(self.gather()[0], 0)
        self.service.timeline([first, hint], [self.old()])
        self.service.status(later)
        self.assertEqual(self.gather()[0], 0)
        self.assertEqual(self.together(), {first["id"]: [first["id"]]})
        self.assertEqual(self.service.count("status"), 0)
        self.service.timeline([first, later, hint], [self.old()])
        self.assertEqual(self.gather()[0], 0)
        self.assertEqual(self.together(), {first["id"]: [first["id"], later["id"]]})

    def test_a_failed_hint_does_not_trigger_another_timeline_read(self):
        first = post(ago(hours=3), "First")
        missing = post(ago(hours=2), "Missing", answers=first)
        hint = post(ago(hours=1), "Comment", answers=missing, author=OTHER)
        self.service.timeline([first, hint], [self.old()])
        self.service.answers["status/" + missing["id"]] = DOWN
        code, out, _ = self.gather()
        self.assertEqual(code, 0)
        self.assertIn("续帖线索暂时没能核实", out)
        self.assertEqual(self.together(), {first["id"]: [first["id"]]})
        self.assertEqual(self.service.count("status"), 1)

    def test_unverified_thread_hint_cannot_discard_the_post_or_keep_asking_after_refusal(self):
        first = post(ago(hours=3), "Visible")
        missing = post(ago(hours=2), "Unknown", answers=first)
        hint = post(ago(hours=1), "Comment", answers=missing, author=OTHER)
        self.service.timeline([first, hint], [self.old()])
        self.service.answers["status/" + missing["id"]] = Restricted("HTTP 429", host="api.fxtwitter.com")
        code, out, _ = self.gather(handles=[HANDLE, "sama"])
        self.assertEqual(code, 1)
        self.assertNotIn("再试一次", out)
        self.assertEqual(self.together(), {first["id"]: [first["id"]]})
        self.assertEqual(self.rows("SELECT status,stopped_host FROM channel_runs WHERE feed='x/openai'"),
                         [("partial", "api.fxtwitter.com")])
        self.assertEqual(self.service.asked[-1], "status/" + missing["id"])

    def test_missing_middle_of_a_thread_is_asked_for_even_when_the_first_answer_is_cut_short(self):
        rows = thread(ago(hours=5), "One", "Two", "Three", "Four", "Five")
        self.service.timeline([self.old(), rows[0], rows[3], rows[4]], [self.old()])
        self.service.thread(rows[4]["id"], [dict(type="tombstone", id=rows[2]["id"]), *rows[3:]])
        self.service.thread(rows[2]["id"], rows)
        self.assertEqual(self.gather()[0], 0)
        entry, = self.entries().values()
        self.assertEqual((entry["uid"], entry["metrics"]["kind"], entry["metrics"]["posts"]), (rows[0]["id"], "thread", 5))
        self.assertEqual(self.body(rows[0]["id"]), "One\n\nTwo\n\nThree\n\nFour\n\nFive")
        self.assertEqual([p for p in self.service.asked if p.startswith("thread")],
                         ["thread/" + rows[4]["id"], "thread/" + rows[2]["id"]])
        self.assertIn("补回线程续帖 2 条", self.runs()[0][3])

    def test_thread_without_its_first_post_is_kept_and_marked(self):
        rows = thread(ago(hours=5), "One", "Two", "Three")
        self.service.timeline([self.old(), rows[1], rows[2]], [self.old()])
        self.service.thread(rows[2]["id"], rows[1:])
        for _ in range(2):
            self.assertEqual(self.gather()[0], 0)
            entry, = self.entries().values()
            self.assertEqual((entry["uid"], entry["metrics"]["kind"]), (rows[1]["id"], "thread"))
            self.assertEqual((entry["metrics"]["problem"], entry["metrics"]["review"]), ("前面的帖子读不到", True))

    def test_going_on_long_after_an_old_post_is_an_entry_of_its_own(self):
        ancient = post(ago(days=200), "I expect widgets to win", answers=post(ago(days=201), "Long before"))
        update = post(ago(hours=5), "They did", answers=ancient)
        more = post(ago(hours=4), "And here is why", answers=update)
        self.service.timeline([self.old(), ancient, update, more], [self.old()])
        self.assertEqual(self.gather()[0], 0)
        self.assertEqual(self.service.count("thread"), 0)  # What came before the old post no longer matters.
        (uid, entry), = self.entries().items()
        self.assertEqual((uid, entry["metrics"]["kind"], entry["metrics"]["posts"]), (update["id"], "thread", 2))
        self.assertEqual(entry["published"][:10], ago(hours=5).date().isoformat())
        self.assertEqual(entry["metrics"]["continues"], f"https://x.com/OpenAI/status/{ancient['id']}")
        self.assertEqual(self.body(uid), "They did\n\nAnd here is why")
        self.assertEqual(self.rows("SELECT role,text FROM x_parts WHERE role!='post'"), [("parent", "I expect widgets to win")])
        # The same goes for an entry that is already in the library.
        with x_timeline.database(self.data) as db, db:
            db.execute("UPDATE channel_entries SET item=json_set(item,'$.published',?)", (ago(days=4).isoformat(),))
        late = post(ago(hours=1), "One more thing", answers=more)
        self.service.timeline([self.old(), ancient, update, more, late], [self.old()])
        self.service.status(update)
        self.assertEqual(self.gather()[0], 0)
        self.assertEqual(self.entries()[late["id"]]["metrics"]["kind"], "original")
        self.assertEqual(self.body(uid), "They did\n\nAnd here is why")

    def test_long_thread_gives_the_same_entries_at_once_and_bit_by_bit(self):
        first = post(ago(days=6), "Monday")
        second = post(ago(days=4), "Wednesday", answers=first)
        third = post(ago(days=2), "Friday", answers=second)
        for steps in ([[first, second, third]], [[first], [first, second], [first, second, third]]):
            with self.subTest(steps=len(steps)), TemporaryDirectory() as folder:
                self.data = Path(folder)
                for rows in steps:
                    self.service.timeline([self.old(), *rows], [self.old()])
                    self.service.status(second)
                    self.assertEqual(self.gather("--x-hours", 24 * 7)[0], 0)
                self.assertEqual(self.together(), {first["id"]: [first["id"], second["id"]], third["id"]: [third["id"]]})
                self.assertNotIn("problem", self.entries()[third["id"]]["metrics"])

    def test_middle_of_a_long_thread_is_kept_even_when_only_its_end_is_listed(self):
        first = post(ago(hours=76), "Day one")
        middle = post(ago(hours=6), "Weights are out", answers=first)
        third = post(ago(hours=3), "Benchmarks", answers=middle)
        last = post(ago(hours=2), "Thanks all", answers=third)
        rows = [first, middle, third, last]
        wanted = {first["id"]: [first["id"], middle["id"]], third["id"]: [third["id"], last["id"]]}
        for name in ("at once", "first part known", "end known from a search"):
            with self.subTest(name), TemporaryDirectory() as folder:
                self.data = Path(folder)
                self.service.answers.clear()
                self.service.thread(last["id"], rows)
                self.service.status(middle)
                self.service.answers[f"conversation/{last['id']}?ranking_mode=recency"] = dict(code=200, replies=[])
                if name == "first part known":
                    self.service.timeline([self.old(), first], [self.old()])
                    self.assertEqual(self.gather("--x-hours", 96)[0], 0)
                if name == "end known from a search":
                    with redirect_stdout(StringIO()):
                        self.assertTrue(x_found.save(self.data, "job", [dict(
                            url=f"https://x.com/OpenAI/status/{last['id']}", author="@OpenAI", links=[], ranks={},
                            title="", what="", why="")]))
                    self.assertEqual(set(self.together()), {third["id"]})
                self.service.timeline([self.old(), first, third, last], [self.old()])
                self.assertEqual(self.gather()[0], 0)
                self.assertEqual(self.together(), wanted)

    def test_random_histories_lose_nothing_and_store_nothing_twice(self):
        """Threads, branches, finds before and after the account is listed, failures, and one healthy run at the end."""
        ana = person("ana_dev", "501")
        listed = {"ana_dev": x_accounts.Account("ana_dev", "Ana", "三级：媒体和个人", "", "501")}
        for seed in range(40):
            rng = random.Random(seed)
            rows = []
            for days in sorted((rng.uniform(0.2, 10) for _ in range(rng.randint(3, 9))), reverse=True):
                above = rng.choice(rows) if rows and rng.random() < 0.75 else None
                if above and rng.random() < 0.15:
                    above = post(ago(days=days + 0.01), "?", author=OTHER, answers=above)
                    rows.append(above)
                rows.append(post(ago(days=days), "long " * 50, author=ana, answers=above))
            own = [row for row in rows if row["author"] is ana]
            ends = [*sorted(rng.sample(range(len(rows)), min(3, len(rows)))), len(rows) - 1]
            joins = rng.randint(0, 2)
            with self.subTest(seed=seed), TemporaryDirectory() as folder, TemporaryDirectory() as other:
                for step, end in enumerate(ends):
                    last = step == len(ends) - 1
                    self.serve(rows[:end + 1], ana, rng, 0 if last else 0.15)
                    now = listed if step >= joins or last else {}
                    picked = [row for row in rows[:end + 1] if row["author"] is ana and rng.random() < 0.3]
                    with patch.object(x_accounts, "listed", return_value=now), patch.object(
                            x_found, "listed", return_value=now), redirect_stdout(StringIO()), redirect_stderr(StringIO()):
                        if picked and not last:
                            x_found.save(Path(folder), f"job-{step}", [dict(
                                url=f"https://x.com/ana_dev/status/{row['id']}", author="@ana_dev", links=[], ranks={},
                                title="", what="", why="") for row in picked])
                        if now:
                            done = x_timeline.collect(Path(folder), list(now.values()), hours=24 * 14)
                with redirect_stdout(StringIO()):
                    x_timeline.collect(Path(other), list(listed.values()), hours=24 * 14)
                self.assertTrue(done)
                self.data = Path(folder)
                stored = self.rows("SELECT feed,uid,post_id FROM x_parts WHERE role='post' ORDER BY post_id")
                self.assertEqual([number for *_, number in stored], [row["id"] for row in own])
                self.assertEqual({feed for feed, *_ in stored}, {"x/ana_dev"})
                bit_by_bit, self.data = self.together(), Path(other)
                self.assertEqual(bit_by_bit, self.together())

    def serve(self, rows, author, rng, failing):
        """Answer like the real service: a timeline shows the first and the last two posts of each conversation."""
        self.service.answers.clear()
        by = {row["id"]: row for row in rows}
        below = {}
        for row in rows:
            if row["replying_to"]:
                below.setdefault(row["replying_to"]["status"], []).append(row)

        def chain(row):
            found = [row]
            while (above := found[0]["replying_to"]) and above["status"] in by:
                found.insert(0, by[above["status"]])
            return found

        talks = []
        for row in reversed(rows):
            found, last = chain(row), row
            while after := [r for r in below.get(last["id"], ()) if r["author"] is row["author"]]:
                last = after[0]
                found.append(last)
            self.service.thread(row["id"], found)
            self.service.status(row)
            self.service.answers[f"conversation/{row['id']}?ranking_mode=recency"] = dict(
                code=200, replies=below.get(row["id"], []))
            for path in ("thread/{}", "status/{}", "conversation/{}?ranking_mode=recency"):
                if rng.random() < failing:
                    self.service.answers[path.format(row["id"])] = DOWN
            if row["author"] is author and not any(r["author"] is author for r in below.get(row["id"], ())):
                talk = chain(row)
                talks.append(talk if len(talk) < 4 else [talk[0], *talk[-2:]])
        pages = [sum(talks[n:n + 2], []) for n in range(0, len(talks), 2)] or [[]]
        for replies in (True, False):
            self.service.timeline(*pages, [], uid="501", replies=replies)

    def test_unreadable_thread_is_reported_and_tried_again_next_time(self):
        paused = ago(days=5)
        self.last_read(paused)
        rows = thread(ago(days=4), "One", "Two", "Three", "Four")
        self.service.timeline([self.old(), rows[0], rows[2], rows[3]], [self.old()])
        for row in rows[1:]:
            self.service.answers["thread/" + row["id"]] = DOWN
        code, out, err = self.gather()
        self.assertEqual(code, 1)
        self.assertIn("2 条续帖没找到首帖", err)
        self.assertIn("1 个不完整", out)
        self.assertEqual([r[1] for r in self.runs()], ["partial", "partial"])
        self.assertEqual(self.body(rows[0]["id"]), "One")
        # The hole is four days back. Only a complete reading may move the mark over it.
        self.assertEqual(self.mark(), paused)
        self.service.thread(rows[3]["id"], rows)
        self.assertEqual(self.gather()[0], 0)
        self.assertEqual(self.body(rows[0]["id"]), "One\n\nTwo\n\nThree\n\nFour")
        self.assertGreater(self.mark(), ago(hours=1))

    def test_later_run_refreshes_counts_adds_posts_and_keeps_the_first_text(self):
        rows = thread(ago(hours=5), "Hello @before", "Two")
        self.service.timeline([self.old(), *rows], [self.old()])
        self.assertEqual(self.gather()[0], 0)
        # The mentioned account was renamed, the post gained likes, and its author went on writing.
        rows[0] |= dict(text="Hello @after", likes=50)
        more = post(ago(hours=1), "Three", answers=rows[1])
        self.service.timeline([self.old(), rows[0], more], [self.old()])
        code, out, _ = self.gather()
        self.assertEqual(code, 0)
        self.assertIn("首次入库 0", out)
        self.assertEqual(self.service.count("thread"), 0)  # "Two" was not listed, but it is in the library.
        self.assertEqual(self.body(rows[0]["id"]), "Hello @before\n\nTwo\n\nThree")
        entry, = self.entries().values()
        self.assertEqual((entry["metrics"]["likes"], entry["metrics"]["posts"]), (50, 3))

    def test_known_middle_posts_are_not_asked_for_again(self):
        rows = thread(ago(hours=5), "One", "Two", "Three", "Four")
        for row in rows[:3]:
            row["media"] = dict(all=[{}])
        self.service.timeline([self.old(), rows[0], *rows[2:]], [self.old()])
        self.service.thread(rows[3]["id"], rows)
        for _ in range(2):
            self.assertEqual(self.gather()[0], 0)
        self.assertEqual(self.service.count("thread"), 1)
        self.assertEqual(self.body(rows[0]["id"]), "One\n\nTwo\n\nThree\n\nFour")
        # Even with only its last post in sight, a thread was listed. Nothing was left out.
        self.service.timeline([self.old(), rows[3]], [self.old()])
        self.assertEqual(self.gather()[0], 0)
        self.assertEqual(self.service.count("status"), 0)
        self.assertEqual(self.entries()[rows[0]["id"]]["metrics"]["media"], 3)

    def test_own_repost_does_not_hide_what_a_post_goes_on_from(self):
        ancient = post(ago(days=90), "Long ago")
        asked = post(ago(hours=8), "How?", author=OTHER)
        update = post(ago(hours=6), "Still true", answers=ancient)
        answer = post(ago(hours=5), "Here is " + "how " * 60, answers=asked)
        short = post(ago(hours=4), "Thanks", answers=asked)
        reposts = [row | dict(replying_to=None, reposted_by=dict(id="4398626122")) for row in (update, answer, short)]
        for row in (update, answer, short, ancient, asked):
            self.service.status(row)
        # Listed only as reposts, then in full, then as reposts again.
        for rows in (reposts, [ancient, update, asked, answer, short], reposts):
            self.service.timeline([self.old(), *rows], [self.old()])
            self.assertEqual(self.gather()[0], 0)
            entries = self.entries()
            self.assertEqual(set(entries), {update["id"], answer["id"]})
            self.assertEqual(entries[update["id"]]["metrics"]["continues"], f"https://x.com/OpenAI/status/{ancient['id']}")
            metrics = entries[answer["id"]]["metrics"]
            self.assertEqual((metrics["kind"], metrics["reply_to"]), ("reply", "someone"))
        # Lost once in a real library. The older post itself is still stored, which is enough to tell.
        with x_timeline.database(self.data) as db, db:
            db.execute("UPDATE channel_entries SET item=json_remove(item,'$.metrics.continues') WHERE uid=?", (update["id"],))
        self.assertEqual(self.gather()[0], 0)
        self.assertEqual(self.entries()[update["id"]]["metrics"]["continues"], f"https://x.com/OpenAI/status/{ancient['id']}")

    def test_article_is_completed_from_the_post_itself(self):
        row = post(ago(hours=5), "https://x.com/i/article/1", article=dict(title="Notes", preview_text="Opening"))
        whole = row | dict(article=dict(title="Notes", content=dict(blocks=[
            dict(type="unstyled", text="All of it", entityRanges=[])], entityMap=[])))
        self.last_read(ago(days=5))
        self.service.timeline([self.old(), row], [self.old()])
        self.service.answers["status/" + row["id"]] = DOWN
        code, _, err = self.gather()
        self.assertEqual(code, 1)
        self.assertIn("1 条帖子没能单独读到", err)
        entry, = self.entries().values()
        self.assertEqual((entry["title"], entry["metrics"]["problem"]), ("【文章】Notes", "文章没取到全文"))
        self.assertEqual(self.body(row["id"]), "【文章】Notes\n\nOpening")
        self.assertLess(self.mark(), ago(days=4))  # So the next reading still covers it, however late it comes.
        self.service.asked.clear()
        self.service.status(whole)
        for _ in range(2):
            self.assertEqual(self.gather()[0], 0)
        self.assertEqual(self.body(row["id"]), "【文章】Notes\n\nAll of it")
        self.assertNotIn("problem", self.entries()[row["id"]]["metrics"])
        self.assertEqual(self.service.count("status"), 1)

    def test_article_that_is_gone_does_not_hold_up_the_account(self):
        row = post(ago(hours=5), "x", article=dict(title="Notes", preview_text="Opening"))
        self.service.timeline([self.old(), row], [self.old()])
        self.assertEqual(self.gather()[0], 0)
        self.assertEqual(self.entries()[row["id"]]["metrics"]["problem"], "文章没取到全文")
        self.assertGreater(self.mark(), ago(hours=1))

    def test_answer_listed_without_the_post_it_answers_is_checked(self):
        asked = post(ago(hours=6), "How?", author=OTHER)
        row = post(ago(hours=5), "@someone sure", answers=asked)
        self.service.answers["status/" + row["id"]] = DOWN
        self.service.timeline([self.old(), row | dict(replying_to=None)], [self.old()])
        self.assertEqual((self.gather()[0], self.entries()), (1, {}))
        self.service.status(row)
        self.assertEqual(self.gather()[0], 0)
        self.assertEqual(self.entries(), {})
        self.assertIn("没收普通回复 1 条", self.runs()[-1][3])

    def test_answer_to_a_deleted_or_edited_post_joins_what_is_left_of_it(self):
        first = post(ago(hours=5), "We ship the new widget todya")
        self.service.timeline([self.old(), first], [self.old()])
        self.assertEqual(self.gather()[0], 0)
        more = post(ago(hours=3), "Get it here", answers=first)
        news = post(ago(hours=2), "Something else")
        fixed = post(ago(hours=5) + timedelta(minutes=3), "We ship the new widget today")
        for rows in ([more, news], [fixed, more, news]):
            self.service.timeline([self.old(), *rows], [self.old()])
            code, _, err = self.gather()
            self.assertEqual((code, err), (0, ""))
            self.assertEqual(self.body(first["id"]), "We ship the new widget todya\n\nGet it here")
            entry = self.entries()[first["id"]]
            self.assertEqual((entry["metrics"]["kind"], entry["metrics"]["posts"]), ("thread", 2))
            self.assertNotIn("replaced_by", entry["metrics"])
            self.assertIn(news["id"], self.entries())

    def test_mark_and_new_posts_of_one_entry_are_stored_together(self):
        first = post(ago(hours=5), "One")
        self.service.timeline([self.old(), first], [self.old()])
        self.assertEqual(self.gather()[0], 0)
        # The timeline lists only the end of what followed. That it belongs here shows up after the check for losses.
        rows = [first, *thread(ago(hours=3), "Two", "Three", "Four", answers=first)]
        self.service.timeline([self.old(), rows[-1]], [self.old()])
        self.service.thread(rows[-1]["id"], rows[1:])
        code, _, err = self.gather()
        self.assertEqual((code, err), (0, ""))
        entry, = self.entries().values()
        self.assertEqual(self.body(first["id"]), "One\n\nTwo\n\nThree\n\nFour")
        self.assertTrue(entry["metrics"]["gone"])
        self.assertEqual((entry["metrics"]["kind"], entry["metrics"]["posts"]), ("thread", 4))

    def test_similar_or_wordless_posts_are_not_taken_for_an_edit(self):
        same = "New in the arena: Model Alpha by Acme. Vote for it now."
        for before, after, minutes in ((same, "Our office moved to a new town this week.", 5),
                                       (same, same, 90),
                                       ("", "", 5),
                                       (same + " 3.5", same + " 3.6", 5),
                                       (same, "New in the arena: Model Omega by Beta Labs. Vote for it now.", 5)):
            with self.subTest(before=before, after=after, minutes=minutes), TemporaryDirectory() as folder:
                self.data = Path(folder)
                known = post(ago(hours=9), before)
                self.service.timeline([self.old(), known], [self.old()])
                self.assertEqual(self.gather()[0], 0)
                later = post(ago(hours=9) + timedelta(minutes=minutes), after)
                self.service.status(known)
                self.service.timeline([self.old(), later], [self.old()])
                self.assertIn("时间线没列出 1 条已收过的帖子", self.gather()[1])
                self.assertNotIn("replaced_by", self.entries()[known["id"]]["metrics"])

    def test_two_posts_that_were_listed_together_are_not_versions_of_each_other(self):
        rows = [post(ago(hours=5) + timedelta(minutes=n), "Good morning from the lab " + "!" * n) for n in (0, 1)]
        self.service.timeline([self.old(), *rows], [self.old()])
        self.assertEqual(self.gather()[0], 0)
        self.service.status(rows[0])
        self.service.timeline([self.old(), rows[1]], [self.old()])
        self.assertEqual(self.gather()[0], 0)
        self.assertNotIn("replaced_by", self.entries()[rows[0]["id"]]["metrics"])

    def test_deleted_and_edited_posts_are_marked_not_erased(self):
        deleted, first = post(ago(hours=5), "Gone soon"), post(ago(hours=4), "We ship the new widget todya")
        self.service.timeline([self.old(), deleted, first], [self.old()])
        self.assertEqual(self.gather()[0], 0)
        fixed = post(ago(hours=4) + timedelta(minutes=3), "We ship the new widget today")
        self.service.status(first)
        self.service.timeline([self.old(), fixed], [self.old()])
        code, out, _ = self.gather()
        self.assertEqual(code, 0)
        self.assertIn("1 条读不到了（多半已删）、1 条被编辑后的新帖替换", out)
        entries = self.entries()
        self.assertTrue(entries[deleted["id"]]["metrics"]["gone"])
        self.assertEqual(entries[first["id"]]["metrics"]["replaced_by"], fixed["id"])
        self.assertEqual(self.body(deleted["id"]), "Gone soon")
        asked = self.service.count("status")
        self.assertEqual(self.gather()[0], 0)
        self.assertEqual(self.service.count("status"), asked)

    def test_known_post_left_out_by_the_timeline_is_a_warning(self):
        row = post(ago(hours=5), "Still there")
        self.service.timeline([self.old(), row], [self.old()])
        self.assertEqual(self.gather()[0], 0)
        self.service.status(row | dict(likes=80))
        self.service.timeline([self.old()], [self.old()])
        _, out, _ = self.gather()
        self.assertIn("时间线没列出 1 条已收过的帖子", out)
        self.assertEqual(self.entries()[row["id"]]["metrics"]["likes"], 80)

    def test_old_posts_that_say_nothing_about_the_page_do_not_end_the_reading(self):
        new, earlier, old = post(ago(hours=1), "New"), post(ago(hours=30), "Earlier"), self.old()
        head = post(ago(days=6), "Started last week")
        more = post(ago(hours=20), "And now", answers=head)
        reposts = [post(ago(hours=n), "Theirs", author=OTHER, reposted_by=dict(id="4398626122")) for n in (3, 4)]
        again = old | dict(reposted_by=dict(id="4398626122"))
        asked = post(ago(hours=21), "How?", author=OTHER, answers=head)
        answer = post(ago(hours=20), "@someone sure", answers=asked)
        pinned = thread(ago(days=20), "Pinned", "and", "more")
        for name, pages in dict(
                pinned=([old, *reposts], [new, earlier]),
                pinned_thread=([pinned[0], pinned[2], *reposts], [new, earlier]),
                empty=([old, new, *reposts], [], [earlier, *reposts]),
                repeated=([old, new, reposts[0], head, asked, answer], [head, *reposts], [earlier, *reposts]),
                only_old_and_recent=([old, head, asked, answer], [new, earlier]),
                continued_overleaf=([old, reposts[0], head, asked], [head, asked, answer, more, new, earlier]),
                own_repost=([reposts[0], again, reposts[1]], [new, earlier])).items():
            with self.subTest(name), TemporaryDirectory() as folder:
                self.data = Path(folder)
                self.service.timeline(*pages, [self.old()])
                self.service.thread(pinned[2]["id"], pinned)
                self.assertEqual(self.gather()[0], 0)
                wanted = {row["id"] for page in pages for row in page if row in (new, earlier, more)}
                self.assertEqual(set(self.entries()), wanted)
                self.assertEqual(self.service.count("profile"), len(pages) + 1)
                self.service.asked.clear()

    def test_pages_without_own_posts_end_in_a_warning(self):
        pages = [[post(ago(hours=n + k / 9), "Theirs", author=OTHER, reposted_by=dict(id="4398626122"))
                  for k in range(3)] for n in range(8)]
        for replies in (True, False):
            self.service.timeline(*pages, [self.old()], replies=replies)
        code, _, err = self.gather()
        self.assertEqual(code, 1)
        self.assertIn("连续 6 页没有本人帖", err)

    def test_plain_timeline_steps_in_and_says_what_it_may_miss(self):
        paused = ago(days=5)
        self.last_read(paused)
        row, answer = post(ago(hours=1), "New"), post(ago(days=4), "@sama " + "so " * 90, answers=post(ago(days=4), "?", author=SAM))
        self.service.status(post(ago(days=4), "?", author=SAM) | dict(id=answer["replying_to"]["status"]))
        self.service.timeline(DOWN)
        self.service.timeline([self.old(), row], [self.old()], replies=False)
        code, _, err = self.gather()
        self.assertEqual(code, 1)
        self.assertIn("回读到", err)
        self.assertNotIn("没能回读到", err)
        self.assertIn("可能漏掉长回复", err)
        self.assertEqual((set(self.entries()), self.mark()), ({row["id"]}, paused))
        self.service.timeline([self.old(), row, answer], [self.old()])
        self.assertEqual(self.gather()[0], 0)
        self.assertEqual(set(self.entries()), {row["id"], answer["id"]})

    def test_failure_is_never_recorded_as_no_new_posts(self):
        self.service.timeline(DOWN)
        self.service.timeline(DOWN, replies=False)
        code, out, err = self.gather()
        self.assertEqual(code, 1)
        self.assertIn("再试一次没读全的 1 个账号", out)
        self.assertIn("0 个没有新帖，0 个不完整，1 个失败", out)
        self.assertIn("两种时间线都没读到", err)
        self.assertEqual([r[1] for r in self.runs()], ["error", "error"])
        # Coverage counts from this first try on, however long the next one takes to come.
        self.assertLess(abs(self.mark() - ago(hours=48)), timedelta(minutes=1))
        self.service.timeline([self.old()], [self.old()])
        code, out, _ = self.gather()
        self.assertEqual(code, 0)
        self.assertIn("没有新帖，最近一条本人帖在", out)
        self.assertIn("1 个没有新帖，0 个不完整，0 个失败", out)

    def test_stalled_cursor_keeps_what_was_read_and_says_so(self):
        row = post(ago(hours=1), "New")
        for replies in (True, False):
            self.service.timeline([self.old(), row], [], [], [], replies=replies, end=False)
        code, _, err = self.gather()
        self.assertEqual(code, 1)
        self.assertIn("没能回读到", err)
        self.assertIn("连续 3 页没有新内容", err)
        self.assertEqual(set(self.entries()), {row["id"]})
        self.assertLess(self.mark(), ago(hours=47))

    def test_timeline_that_goes_no_further_back_does_not_hold_up_the_account_for_good(self):
        paused = ago(days=10)
        pinned, beyond, *rows = [post(ago(days=days), f"Day {days}") for days in (40, 9.5, 0.2, 3, 8, 9)]
        self.service.timeline([pinned, beyond], [pinned])
        self.assertEqual(self.gather("--x-hours", 240)[0], 0)
        self.last_read(paused)
        for replies in (True, False):
            self.service.timeline([pinned, *rows[:2]], rows[2:], [], [], [], replies=replies, end=False)
        code, out, err = self.gather()
        self.assertEqual(code, 0)
        self.assertIn("没有读全", err)  # The first try. Only a second one that ends in the same place settles it.
        self.assertIn(f"回读到 {ago(days=9):%m-%d}", out)
        self.assertIn(f"翻到这里（连续 3 页没有新内容），{paused:%m-%d} 到 {ago(days=9):%m-%d} 的空档补不了", out)
        self.assertNotIn("最多补", out)
        self.assertEqual([r[1] for r in self.runs()], ["ok", "partial", "ok"])
        self.assertEqual(set(self.entries()), {row["id"] for row in (beyond, *rows)})
        self.assertEqual(self.service.count("status"), 0)  # What lies further back is not missing from the timeline.
        self.assertGreater(self.mark(), ago(hours=1))
        # A page that fails may well work next time. Give up on it only when it is out of reach anyway.
        for days, status in ((10, "partial"), (20, "ok")):
            self.last_read(ago(days=days))
            self.service.timeline([pinned, *rows[:2]], rows[2:], DOWN)
            self.service.timeline(DOWN, replies=False)
            self.gather()
            self.assertEqual(self.runs()[-1][1], status)

    def test_account_with_a_short_history_is_read_in_full(self):
        new, first = post(ago(hours=5), "New"), post(ago(days=30), "First ever")
        for replies in (True, False):
            self.service.timeline([self.old(), new, first], [], [], [], replies=replies, end=False)
        code, out, _ = self.gather()
        self.assertEqual(code, 0)
        self.assertNotIn("补不了", out)
        self.assertEqual(set(self.entries()), {new["id"]})

    def test_a_pause_is_filled_and_a_short_look_does_not_hide_it(self):
        self.service.timeline([self.old()], [self.old()])
        self.assertEqual(self.gather()[0], 0)
        self.last_read(ago(days=5))
        missed = post(ago(days=4), "While away")
        self.service.timeline([self.old(), missed], [self.old()])
        self.assertEqual(self.gather("--x-hours", 6)[0], 0)
        self.assertEqual(self.entries(), {})
        self.assertEqual(self.gather()[0], 0)
        self.assertEqual(set(self.entries()), {missed["id"]})
        self.assertGreater(self.mark(), ago(hours=1))
        self.last_read(ago(days=60))
        beyond = post(ago(days=20), "Out of reach")
        self.service.timeline([self.old(), missed, beyond], [post(ago(days=30), "Older still")])
        code, out, _ = self.gather()
        self.assertEqual(code, 0)
        self.assertIn(f"{ago(days=60):%Y-%m-%d} 到 {ago(days=14):%Y-%m-%d} 的空档补不了（最多补 14 天）", out)
        self.assertGreater(self.mark(), ago(hours=1))

    def test_post_that_only_quotes_is_titled_as_a_quote(self):
        theirs = post(ago(hours=9), "Widget is out", author=OTHER)
        address = f"https://x.com/someone/status/{theirs['id']}"
        self.service.timeline([self.old(), post(ago(hours=5), address, quote=theirs, links=[address])], [self.old()])
        self.assertEqual(self.gather()[0], 0)
        entry, = self.entries().values()
        self.assertEqual((entry["title"], entry["metrics"]["links"]), ("引用：Widget is out", []))

    def test_rests_once_then_stops_asking_a_service_that_is_down(self):
        names = list(x_accounts.listed().values())[:8]
        for account in names:
            for replies in (True, False):
                self.service.timeline(DOWN, uid=account.id, replies=replies)
        code, out, err = self.gather(handles=[a.handle for a in names])
        self.assertEqual(code, 1)
        self.sleep.assert_called_once_with(x_timeline.REST)
        self.assertEqual(len(self.service.asked), 12)
        self.assertEqual(err.count("本轮没有请求"), 2)
        self.assertIn("8 个失败", out)

    def test_accounts_that_fail_now_and_then_do_not_stop_the_round(self):
        names = list(x_accounts.listed().values())[:5]
        for n, account in enumerate(names):
            for replies in (True, False):
                rows = [post(ago(**OLD), "x", author=person(account.handle, account.id))]
                self.service.timeline(rows if n == 2 else DOWN, uid=account.id, replies=replies)
        _, out, err = self.gather(handles=[a.handle for a in names])
        self.assertIn("4 个失败", out)
        self.assertNotIn("本轮没有请求", err)  # Two in a row, one that works, and two more are not four in a row.

    def test_waits_for_another_task_that_holds_the_library(self):
        self.service.timeline([self.old(), post(ago(hours=5), "News")], [self.old()])
        with (self.data / ".lock").open("a") as other:
            fcntl.flock(other, fcntl.LOCK_EX)

            def finish(seconds):
                self.assertEqual(seconds, 0.5)
                fcntl.flock(other, fcntl.LOCK_UN)

            with patch.object(state.time, "sleep", side_effect=finish) as waited:
                with x_timeline.database(self.data, wait=5) as db:
                    self.assertTrue(db)
                waited.assert_called_once()
                fcntl.flock(other, fcntl.LOCK_EX)
                with self.assertRaisesRegex(OSError, "已有任务"), x_timeline.database(self.data):
                    pass
                waited.assert_called_once()

    def test_refused_access_stops_at_once_and_keeps_earlier_accounts(self):
        first, second, third = list(x_accounts.listed().values())[:3]
        self.service.timeline([self.old() | dict(author=person(first.handle, first.id)),
                               post(ago(hours=1), "New", author=person(first.handle, first.id))],
                              [post(ago(**OLD), "x", author=person(first.handle, first.id))], uid=first.id)
        self.service.timeline(Restricted("HTTP 429 访问受限，已停止"), uid=second.id)
        code, out, _ = self.gather(handles=[a.handle for a in (first, second, third)])
        self.assertEqual(code, 1)
        self.assertEqual([r[1] for r in self.runs()], ["ok", "error", "error"])
        self.assertNotIn("再试一次", out)
        self.assertFalse(any(third.id in path for path in self.service.asked))

    def test_account_without_a_number_or_with_a_new_name_is_pointed_out(self):
        with patch.object(x_accounts, "CONFIG", self.data / "none.toml"):
            self.assertIn("x-accounts --fill", self.gather()[2])
        self.assertEqual(self.service.asked, [])
        self.service.timeline([post(ago(**OLD), "x", author=person("OpenAINews")),
                               post(ago(hours=1), "New", author=person("OpenAINews"))],
                              [post(ago(**OLD), "y", author=person("OpenAINews"))])
        self.assertIn("现在叫 @OpenAINews", self.gather()[1])

    def test_renamed_account_keeps_its_posts_and_its_mark(self):
        row = post(ago(hours=5), "Tool")
        self.service.timeline([self.old(), row], [self.old()])
        self.assertEqual(self.gather()[0], 0)
        self.last_read(ago(days=5))
        missed = post(ago(days=4), "While away", author=person("OpenLabs"))
        renamed = x_accounts.Account("OpenLabs", id="4398626122", filed="openai")
        self.service.timeline([self.old(), row | dict(author=person("OpenLabs")), missed], [self.old()])
        with patch.object(x_accounts, "listed", return_value={"openlabs": renamed}):
            self.assertEqual(self.gather(handles=["OpenLabs"])[0], 0)
        self.assertEqual(self.rows("SELECT feed,uid FROM channel_entries ORDER BY uid"),
                         [("x/openai", missed["id"]), ("x/openai", row["id"])])
        self.assertEqual(self.entries()[missed["id"]]["metrics"]["handle"], "OpenLabs")

    def test_post_by_another_account_under_an_old_name_does_not_start_the_thread(self):
        asked = post(ago(hours=6), "Join us", author=person(HANDLE, "77"))
        row = post(ago(hours=5), "@OpenAI " + "no " * 90, answers=asked)
        self.service.timeline([self.old(), asked, row], [self.old()])
        self.assertEqual(self.gather()[0], 0)
        self.assertEqual(self.together(), {row["id"]: [row["id"]]})

    def test_post_that_mentions_release_notes_is_kept_and_short_links_are_pointed_out(self):
        row = post(ago(hours=5), "Codex 2 is out with subagents. Release notes: https://t.co/abc")
        self.service.timeline([self.old(), row], [self.old()])
        self.assertEqual(self.gather()[0], 0)
        self.assertEqual(self.entries()[row["id"]]["metrics"]["problem"], "1 条短链没展开")

    def test_thread_takes_in_what_the_grok_fallback_stored_as_a_post_of_its_own(self):
        rows = thread(ago(hours=5), "One", "Two")
        with x_timeline.database(self.data) as db, redirect_stdout(StringIO()):
            gather.prepare(db)
            gather.collect_feed(db, "x/openai", lambda: gather.Batch([gather.Signal(
                row["id"], row["text"], f"https://x.com/OpenAI/status/{row['id']}", ago(hours=5).isoformat(),
                metrics=dict(handle=HANDLE, kind="original", entry="grok", review=True)) for row in rows],
                bodies={row["id"]: "Grok's copy" for row in rows}))
        self.service.timeline([self.old(), *rows], [self.old()])
        self.assertEqual(self.gather()[0], 0)
        self.assertEqual(set(self.entries()), {rows[0]["id"]})
        self.assertEqual(self.rows("SELECT uid,body FROM channel_bodies"), [(rows[0]["id"], "One\n\nTwo")])

    def test_grok_fallback_keeps_the_verbatim_text_and_does_not_miss_answers(self):
        at = ago(days=1).replace(hour=3)
        self.enterContext(patch.object(x_timeline, "HOURS", 72))
        rows = thread(at, "One\n\nmore", "Two")
        answer = post(at + timedelta(hours=1), "@sama " + "so " * 90, answers=post(at, "?", author=SAM))
        ancient = post(ago(days=99), "Long ago")
        update = post(at + timedelta(hours=2), "Still true", answers=ancient)
        self.service.timeline([self.old(), ancient, *rows, answer, update], [self.old()])
        self.assertEqual(self.gather()[0], 0)
        job = self.data / "job"
        task = x_posts.create(job, [HANDLE], at.date())
        reply = dict(url=f"https://x.com/OpenAI/status/{rows[0]['id']}", published=f"{at:%Y-%m-%dT%H:%M:%SZ}",
                     kind="thread", text="One more [Thread continuation] Two", full=True, likes=70, replies=None, reposts=4)
        (job / "reply.json").write_text(json.dumps(dict(request=task.request, accounts=[
            dict(handle=HANDLE, status="ok", posts=[reply])])))
        with patch("sys.argv", ["news", "gather", "--channel", "x", "--x-task", str(job), "--data-dir", str(self.data)]):
            out, err = StringIO(), StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                self.assertEqual((main(), err.getvalue()), (0, ""))
        metrics = self.entries()[rows[0]["id"]]["metrics"]
        self.assertEqual((metrics["likes"], metrics["reposts"], metrics["replies"], metrics["entry"]), (70, 4, 2, "fxtwitter"))
        self.assertEqual(self.body(rows[0]["id"]), "One\n\nmore\n\nTwo")
        self.assertIn(answer["id"], self.entries())
        # Asked for one post, a search can answer with the second half of a thread that is already here.
        part = reply | dict(url=f"https://x.com/OpenAI/status/{rows[1]['id']}", text="Two", kind="original",
                            published=f"{at + timedelta(seconds=1):%Y-%m-%dT%H:%M:%SZ}")
        (job / "reply.json").write_text(json.dumps(dict(request=task.request, accounts=[
            dict(handle=HANDLE, status="ok", posts=[reply, part])])))
        with patch("sys.argv", ["news", "gather", "--channel", "x", "--x-task", str(job), "--data-dir", str(self.data)]), \
                redirect_stdout(StringIO()):
            self.assertEqual(main(), 0)
        self.assertEqual(set(self.entries()), {rows[0]["id"], answer["id"], update["id"]})
