"""Candidates of a Grok search are read again before they enter the library."""

from contextlib import redirect_stderr, redirect_stdout
from datetime import timedelta
import fcntl
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fake_x import ago, HANDLE, person, post, Service, thread
from my_ai_news import gather, x_accounts, x_found, x_timeline
from my_ai_news.__main__ import main
from my_ai_news.http import CollectionError, Restricted
from my_ai_news.shortlist import select
from my_ai_news.state import read_database
from my_ai_news.web import Library

ANA, BOB = person("ana_dev", "501"), person("bob", "502")
DOWN = CollectionError("HTTP 500")


class FoundTest(TestCase):
    def setUp(self):
        self.data = Path(self.enterContext(TemporaryDirectory()))
        self.service = Service()
        self.enterContext(patch("my_ai_news.http.Client", return_value=self.service))

    def offer(self, *rows, answers=()):
        """Make a post readable, together with its thread and the answers below it."""
        self.service.thread(rows[0]["id"], list(rows))
        self.service.answers[f"conversation/{rows[0]['id']}?ranking_mode=recency"] = dict(
            code=200, status=rows[0], replies=list(answers))
        return dict(author="@" + rows[0]["author"]["screen_name"], links=[], ranks=dict(bot=2, build=1),
                    url=f"https://x.com/{rows[0]['author']['screen_name']}/status/{rows[0]['id']}",
                    title="标题", what="做了什么。", why="为什么值得看。", text="Grok's own copy", full=True)

    def save(self, *events):
        out = StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            return x_found.save(self.data, "job-1", list(events)), out.getvalue()

    def entries(self):
        with read_database(self.data) as db:
            return {(feed, uid): json.loads(item) for feed, uid, item in db.execute(
                "SELECT feed,uid,item FROM channel_entries")}

    def body(self, uid):
        with read_database(self.data) as db:
            return db.execute("SELECT body FROM channel_bodies WHERE uid=?", (uid,)).fetchone()[0]

    def together(self):
        """The posts of every entry."""
        found = {}
        with read_database(self.data) as db:
            for uid, number in db.execute("SELECT uid,post_id FROM x_parts WHERE role='post' ORDER BY post_id"):
                found.setdefault(uid, []).append(number)
        return found

    def gather(self, *rows, hours=48):
        old = post(ago(days=9), "Old")
        self.service.timeline([old, *rows], [old])
        with patch("sys.argv", ["news", "gather", "--channel", "x", "--x-handle", HANDLE, "--data-dir", str(self.data),
                                "--x-hours", str(hours)]), redirect_stdout(StringIO()):
            self.assertEqual(main(), 0)

    def test_keeps_the_post_itself_with_both_branches_and_not_groks_copy(self):
        repo = "https://github.com/Ana/Tool"
        first = post(ago(hours=9), "I built a tool", author=ANA)
        second = post(ago(hours=8), "Code: " + repo, author=ANA, answers=first, links=[repo])
        other = post(ago(hours=7), "Nice", author=BOB, answers=first)
        thanks = post(ago(hours=6), "@bob thanks", author=ANA, answers=other)
        branch = post(ago(hours=5), "Also on the web", author=ANA, answers=first)
        event = self.offer(first, second, answers=[thanks, other, branch])
        event["links"] = [repo + "/", "https://acme.example/elsewhere", "https://x.com/bob"]
        done, text = self.save(event)
        self.assertTrue(done, text)
        (key, item), = self.entries().items()
        self.assertEqual(key, (x_timeline.OUTSIDE, first["id"]))
        self.assertEqual(self.body(first["id"]), f"I built a tool\n\nCode: {repo}\n\nAlso on the web")
        metrics = item["metrics"]
        self.assertEqual((metrics["handle"], metrics["kind"], metrics["posts"], metrics["entry"]),
                         ("ana_dev", "thread", 3, "fxtwitter"))
        self.assertEqual(metrics["grok"], dict(title="标题", what="做了什么。", why="为什么值得看。", job="job-1",
                                               ranks=dict(bot=2, build=1), unseen_links=["https://acme.example/elsewhere"]))
        entry, = Library(self.data).entries.values()
        self.assertEqual((entry.info["origin"], entry.info["post"]), ("@ana_dev", "线程 · 3 帖"))
        self.assertEqual(entry.path, [x_timeline.OUTSIDE, "@x"])

    def test_listed_author_joins_the_accounts_own_entry(self):
        mine = post(ago(hours=9), "Our news")
        old = post(ago(days=9), "Old")
        self.service.timeline([old, mine], [old])
        with patch("sys.argv", ["news", "gather", "--channel", "x", "--x-handle", HANDLE, "--data-dir", str(self.data)]), \
                redirect_stdout(StringIO()):
            self.assertEqual(main(), 0)
        event = self.offer(mine | dict(likes=900))
        _, text = self.save(event)
        self.assertIn("新入库 0 条，其中名单外 0 条，已在库里 1 条", text)
        (key, item), = self.entries().items()
        self.assertEqual((key, item["metrics"]["likes"]), (("x/openai", mine["id"]), 900))
        with patch("sys.argv", ["news", "gather", "--channel", "x", "--x-handle", HANDLE, "--data-dir", str(self.data)]), \
                redirect_stdout(StringIO()):
            self.assertEqual(main(), 0)
        self.assertEqual(self.entries()[key]["metrics"]["grok"]["job"], "job-1")
        # Saving a find must not look like a reading of the account.
        self.assertIn("读 2 页", Library(self.data).feed({"source": "x/openai"})["collection"]["text"])

    def test_waits_until_the_accounts_have_been_read(self):
        row = post(ago(hours=9), "News", author=ANA)
        event = self.offer(row)
        with (self.data / ".x.lock").open("a") as other:
            fcntl.flock(other, fcntl.LOCK_EX)
            with patch.object(x_timeline.time, "sleep", side_effect=lambda _: fcntl.flock(other, fcntl.LOCK_UN)) as waited:
                done, text = self.save(event)
        self.assertTrue(done)
        waited.assert_called_once()
        self.assertEqual(text.count("等它结束再存"), 1)
        self.assertEqual(len(self.entries()), 1)
        with (self.data / ".x.lock").open("a") as other, self.assertRaisesRegex(OSError, "已有 X 采集"):
            fcntl.flock(other, fcntl.LOCK_EX)
            x_timeline.collect(self.data, [])

    def test_wrong_author_and_missing_post_are_refused(self):
        event = self.offer(post(ago(hours=9), "Real", author=ANA))
        stolen = event | dict(author="@bob", url=event["url"].replace("ana_dev", "bob"))
        gone = event | dict(url=event["url"][:-3] + "999")
        done, text = self.save(stolen, gone)
        self.assertTrue(done)
        self.assertIn("拒收 2 条，没读到 0 条", text)
        self.assertIn("实际作者是 @ana_dev", text)
        self.assertIn("没有这条帖子", text)
        self.assertFalse((self.data / "news.sqlite3").exists())

    def test_answer_about_another_post_is_not_taken_for_the_candidate(self):
        asked, other = (post(ago(hours=n), "News", author=ANA) for n in (5, 4))
        event = self.offer(asked)
        self.service.thread(asked["id"], [other])
        done, text = self.save(event)
        self.assertFalse(done)
        self.assertIn("返回的不是这条帖子", text)
        self.assertFalse((self.data / "news.sqlite3").exists())

    def test_unread_candidates_are_reported_and_added_by_a_second_try(self):
        rows = [post(ago(hours=n), f"Post {n}", author=ANA) for n in range(1, 7)]
        events = [self.offer(row) for row in rows]
        for row in rows[1:]:
            self.service.answers["thread/" + row["id"]] = DOWN
        done, text = self.save(*events)
        self.assertFalse(done)
        self.assertIn("存了 1 条。新入库 1 条，其中名单外 1 条，已在库里 0 条。拒收 0 条，没读到 5 条", text)
        self.assertEqual(text.count("没有请求，FxTwitter 连续读不到"), 2)
        for row in rows:
            self.offer(row)
        done, text = self.save(*events)
        self.assertTrue(done)
        self.assertIn("新入库 5 条，其中名单外 5 条，已在库里 1 条", text)
        self.service.answers["thread/" + rows[0]["id"]] = Restricted("HTTP 429 访问受限，已停止")
        asked = len(self.service.asked)
        self.assertFalse(self.save(*events)[0])
        self.assertEqual(len(self.service.asked), asked + 1)

    def test_two_candidates_of_one_thread_and_a_reply_make_two_entries(self):
        rows = thread(ago(hours=9), "One", "Two")
        rows = [row | dict(author=ANA, replying_to=row["replying_to"] and dict(row["replying_to"], screen_name="ana_dev"))
                for row in rows]
        first, second = self.offer(*rows), self.offer(*reversed(rows))
        asked = post(ago(hours=8), "How?", author=BOB)
        answer = post(ago(hours=7), "@bob like this", author=ANA, answers=asked)
        third = self.offer(answer)
        self.service.status(asked)
        _, text = self.save(first, second, third)
        self.assertIn("候选 3 条，存了 2 条，另有 1 条和它们是同一个线程", text)
        entries = self.entries()
        self.assertEqual({k[1]: v["metrics"]["kind"] for k, v in entries.items()}, {rows[0]["id"]: "thread", answer["id"]: "reply"})
        posts = {e.detail["url"]: e.detail["post"] for e in Library(self.data).entries.values()}
        self.assertEqual(posts[f"https://x.com/ana_dev/status/{answer['id']}"]["parent"]["text"], "How?")

    def test_thread_cut_short_is_asked_for_from_where_it_breaks(self):
        rows = thread(ago(hours=9), "One", "Two", "Three")
        stone = dict(type="tombstone", id=rows[0]["id"])
        event = self.offer(rows[2])
        self.service.thread(rows[2]["id"], [stone, *rows[1:]])
        # Nothing is stored while the beginning can still turn up.
        self.service.answers["thread/" + rows[0]["id"]] = DOWN
        done, text = self.save(event)
        self.assertFalse(done)
        self.assertIn("线程前面的帖子没读到", text)
        self.assertFalse((self.data / "news.sqlite3").exists())
        self.service.thread(rows[0]["id"], rows)
        self.assertTrue(self.save(event)[0])
        self.assertEqual(self.together(), {rows[0]["id"]: [r["id"] for r in rows]})
        self.assertNotIn("problem", self.entries()["x/openai", rows[0]["id"]]["metrics"])

    def test_thread_whose_beginning_is_gone_is_kept_and_marked(self):
        rows = thread(ago(hours=9), "One", "Two", "Three")
        event = self.offer(rows[2])
        self.service.thread(rows[2]["id"], rows[1:])
        for _ in range(2):
            self.assertTrue(self.save(event)[0])
            (key, item), = self.entries().items()
            self.assertEqual((key[1], item["metrics"]["kind"], item["metrics"]["problem"]),
                             (rows[1]["id"], "thread", "前面的帖子读不到"))

    def test_both_branches_are_kept_when_only_the_candidates_show_them(self):
        first = post(ago(hours=9), "Tool", author=ANA)
        one, two = (post(ago(hours=n), text, author=ANA, answers=first) for n, text in ((8, "Left"), (7, "Right")))
        events = [self.offer(one), self.offer(two)]
        for row in (one, two):
            self.service.thread(row["id"], [first, row])
            self.service.answers[f"conversation/{row['id']}?ranking_mode=recency"] = DOWN
        done, text = self.save(*events)
        self.assertFalse(done)
        self.assertEqual(text.count("没查全"), 2)
        self.assertIn("候选 2 条，存了 1 条，另有 1 条和它们是同一个线程", text)
        self.assertEqual(self.body(first["id"]), "Tool\n\nLeft\n\nRight")

    def test_thread_kept_as_two_entries_grows_in_the_right_one(self):
        first = post(ago(days=5), "Day one")
        second = post(ago(days=3), "Day three", answers=first)
        third = post(ago(days=1), "Day five", answers=second)
        self.gather(first, second, third, hours=144)
        self.assertEqual(self.together(), {first["id"]: [first["id"], second["id"]], third["id"]: [third["id"]]})
        more = post(ago(hours=5), "Hours later", answers=third)
        event = self.offer(more)
        self.service.thread(more["id"], [first, second, third, more])
        self.assertIn("已在库里 1 条", self.save(event)[1])
        self.assertEqual(self.together(), {first["id"]: [first["id"], second["id"]], third["id"]: [third["id"], more["id"]]})
        entries = self.entries()
        self.assertIn("grok", entries["x/openai", third["id"]]["metrics"])
        self.assertNotIn("grok", entries["x/openai", first["id"]]["metrics"])
        self.assertEqual(entries["x/openai", third["id"]]["metrics"]["kind"], "thread")

    def test_report_counts_what_was_stored(self):
        row = post(ago(hours=9), "Codex 2 is out with subagents. Release notes: https://acme.example/a", author=ANA)
        with patch.object(x_found, "batch", side_effect=CollectionError("no")), redirect_stderr(StringIO()):
            done, text = self.save(self.offer(row))
        self.assertFalse(done)
        self.assertIn("候选 1 条，存了 0 条。新入库 0 条", text)
        self.assertIn("读到了，没能入库", text)
        self.assertEqual(self.entries(), {})
        done, text = self.save(self.offer(row))
        self.assertTrue(done, text)
        self.assertEqual(set(self.entries()), {(x_timeline.OUTSIDE, row["id"])})

    def test_refusal_while_completing_an_article_stores_the_other_authors(self):
        article = post(ago(hours=5), "x", author=ANA, article=dict(title="Notes", preview_text="Opening"))
        other = post(ago(hours=4), "News", author=BOB)
        events = [self.offer(article), self.offer(other)]
        self.service.answers["status/" + article["id"]] = Restricted("HTTP 429 访问受限，已停止")
        done, text = self.save(*events)
        self.assertFalse(done)
        self.assertEqual(text.count("没读到 @ana_dev"), 1)
        self.assertEqual({uid for _, uid in self.entries()}, {other["id"]})

    def test_saving_does_not_hide_a_gap_of_the_grok_fallback(self):
        row = post(ago(hours=5), "News")
        day = ago(hours=5).date()
        with x_timeline.database(self.data) as db, redirect_stderr(StringIO()):
            gather.prepare(db)
            gather.collect_feed(db, "x/openai", lambda: (_ for _ in ()).throw(CollectionError("X 返回缺少账号")), day=day)
        self.assertTrue(self.save(self.offer(row))[0])
        with read_database(self.data) as db:
            gaps = select(db, [], ago().date(), channels=["x"], level="all")["gaps"]
        self.assertEqual([(g["feed"], g["day"], g["status"]) for g in gaps], [("x/openai", day.isoformat(), "error")])

    def test_account_added_to_the_list_takes_over_what_was_found(self):
        row = post(ago(hours=9), "I built a tool", author=ANA)
        self.save(self.offer(row))
        with x_timeline.database(self.data) as db, db:
            db.execute("UPDATE channel_runs SET observed=?", (ago(days=3).isoformat(),))
        first_seen = [e.info["seen"] for e in Library(self.data).entries.values()]
        ana = x_accounts.Account("ana_dev", "Ana", "三级：媒体和个人", "", "501")
        old = post(ago(days=9), "Old", author=ANA)
        self.service.timeline([old, row], [old], uid="501")
        with patch.object(x_accounts, "listed", return_value={"ana_dev": ana}), redirect_stdout(StringIO()):
            self.assertTrue(x_timeline.collect(self.data, [ana]))
        (key, item), = self.entries().items()
        self.assertEqual((key, item["metrics"]["grok"]["job"]), (("x/ana_dev", row["id"]), "job-1"))
        self.assertEqual([e.info["seen"] for e in Library(self.data).entries.values()], first_seen)
        self.assertEqual(self.body(row["id"]), "I built a tool")

    def test_account_that_takes_over_a_find_never_ends_up_with_less(self):
        opening = post(ago(hours=9), "x", author=ANA, article=dict(title="Notes", preview_text="Opening"))
        whole = opening | dict(article=dict(title="Notes", content=dict(blocks=[
            dict(type="unstyled", text="All of it", entityRanges=[])], entityMap=[])))
        branch = post(ago(hours=8), "One more thing", author=ANA, answers=opening)
        self.save(self.offer(whole, branch))
        ana = x_accounts.Account("ana_dev", "Ana", "三级：媒体和个人", "", "501")
        old = post(ago(days=9), "Old", author=ANA)
        self.service.timeline([old, opening], [old], uid="501")
        with patch.object(x_accounts, "listed", return_value={"ana_dev": ana}), redirect_stdout(StringIO()):
            self.assertTrue(x_timeline.collect(self.data, [ana]))
        (key, item), = self.entries().items()
        self.assertEqual((key, item["metrics"]["posts"]), (("x/ana_dev", opening["id"]), 2))
        self.assertEqual(self.body(opening["id"]), "x\n\n【文章】Notes\n\nAll of it\n\nOne more thing")
        self.assertNotIn("problem", item["metrics"])

    def test_find_whose_first_post_is_deleted_still_moves_to_the_account(self):
        rows = [row | dict(author=ANA) for row in thread(ago(hours=9), "One", "Two", "Three")]
        for row in rows[1:]:
            row["replying_to"] |= dict(screen_name="ana_dev")
        self.save(self.offer(rows[0], *rows[1:]))
        ana = x_accounts.Account("ana_dev", "Ana", "三级：媒体和个人", "", "501")
        old = post(ago(days=9), "Old", author=ANA)
        self.service.answers.clear()
        self.service.timeline([old, *rows[1:]], [old], uid="501")
        with patch.object(x_accounts, "listed", return_value={"ana_dev": ana}), redirect_stdout(StringIO()) as out:
            self.assertTrue(x_timeline.collect(self.data, [ana]))
        self.assertIn("以前搜到的 1 条帖子", out.getvalue())
        self.assertEqual([key for key in self.entries()], [("x/ana_dev", rows[0]["id"])])
        self.assertEqual(self.body(rows[0]["id"]), "One\n\nTwo\n\nThree")

    def test_find_by_an_account_that_left_the_list_stays_with_its_posts(self):
        row, new = (post(ago(hours=n), text, author=ANA) for n, text in ((9, "Tool"), (5, "Update")))
        old = post(ago(days=9), "Old", author=ANA)
        self.service.timeline([old, row], [old], uid="501")
        ana = x_accounts.Account("ana_dev", "Ana", "三级：媒体和个人", "", "501")
        with patch.object(x_accounts, "listed", return_value={"ana_dev": ana}), redirect_stdout(StringIO()):
            self.assertTrue(x_timeline.collect(self.data, [ana]))
        self.assertTrue(self.save(self.offer(row), self.offer(new))[0])
        self.assertEqual({feed for feed, _ in self.entries()}, {"x/ana_dev"})
        self.assertEqual(len(self.entries()), 2)

    def test_unread_article_is_reported_and_completed_by_a_second_try(self):
        opening = post(ago(hours=5), "x", author=ANA, article=dict(title="Notes", preview_text="Opening"))
        event = self.offer(opening)
        self.service.answers["status/" + opening["id"]] = DOWN
        done, text = self.save(event)
        self.assertFalse(done)
        self.assertIn("没查全 @ana_dev 已存，有文章全文或被回复的帖子没读到", text)
        self.service.status(opening | dict(article=dict(title="Notes", content=dict(blocks=[
            dict(type="unstyled", text="All of it", entityRanges=[])], entityMap=[]))))
        self.assertTrue(self.save(event)[0])
        self.assertEqual(self.body(opening["id"]), "x\n\n【文章】Notes\n\nAll of it")

    def test_find_without_its_beginning_is_explained_by_it_later(self):
        rows = [row | dict(author=ANA) for row in thread(ago(hours=9), "One", "Two", "Three")]
        for row in rows[1:]:
            row["replying_to"] |= dict(screen_name="ana_dev")
        event = self.offer(rows[2])
        self.service.thread(rows[2]["id"], rows[1:])
        self.save(event)
        self.assertEqual(self.together(), {rows[1]["id"]: [rows[1]["id"], rows[2]["id"]]})
        ana = x_accounts.Account("ana_dev", "Ana", "三级：媒体和个人", "", "501")
        old = post(ago(days=9), "Old", author=ANA)
        self.service.timeline([old, *rows], [old], uid="501")
        with patch.object(x_accounts, "listed", return_value={"ana_dev": ana}), redirect_stdout(StringIO()):
            self.assertTrue(x_timeline.collect(self.data, [ana]))
        self.assertEqual(self.together(), {rows[0]["id"]: [rows[0]["id"]], rows[1]["id"]: [rows[1]["id"], rows[2]["id"]]})
        entry = self.entries()["x/ana_dev", rows[1]["id"]]
        self.assertEqual(entry["metrics"]["grok"]["job"], "job-1")
        self.assertNotIn("problem", entry["metrics"])
