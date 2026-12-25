from contextlib import redirect_stdout, redirect_stderr
from datetime import date, datetime, timedelta, timezone
from email.message import Message
import gzip
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlsplit

from my_ai_news import reddit, redlisten
from my_ai_news.__main__ import main
from my_ai_news.http import CollectionError
from my_ai_news.shortlist import select
from my_ai_news.state import read_database

DAY = date(2026, 3, 9)
START = int(datetime(2026, 3, 9, tzinfo=timezone.utc).timestamp())
NAME = "LocalLLaMA"


def row(n, **kw):
    data = dict(id=f"a{n:x}", title=f"New AI model {n}", created_utc=START + n * 60, score=80,
                num_comments=5, url=f"https://www.reddit.com/r/{NAME}/comments/a{n:x}/new_model/",
                subreddit=NAME)
    data.update(kw)
    return data


def reply(*rows):
    return json.dumps(dict(data=list(rows))).encode()


def weekly(*rows, after=None, status=200, **headers):
    response = MagicMock(status=status, headers=Message())
    for key, value in headers.items():
        response.headers[key.replace("_", "-")] = str(value)
    data = dict(children=[dict(kind="t3", data=r) for r in rows], after=after)
    response.read.return_value = gzip.compress(json.dumps(dict(kind="Listing", data=data)).encode())
    return response


def client(*replies):
    fake = MagicMock()
    fake.get.side_effect = list(replies)
    return fake


class ArchiveTests(TestCase):
    def test_one_day_one_subreddit_and_only_outside_links_count_as_originals(self):
        fake = client(reply(row(1), row(2, url="https://github.com/Org/Tool?utm_source=reddit"),
                            row(3, url="https://i.redd.it/picture.png"), row(4, url="javascript:alert(1)")))
        a, b, c, d = reddit.posts(fake, NAME, DAY)
        query = parse_qs(urlsplit(fake.get.call_args.args[0]).query)
        self.assertTrue(fake.get.call_args.args[0].startswith(reddit.API + "?"))
        self.assertEqual((query["subreddit"], query["after"], query["before"], query["sort"]),
                         ([NAME], [str(START)], [str(START + 86400)], ["asc"]))
        self.assertNotIn("author", query["fields"][0])
        self.assertIn("selftext", query["fields"][0])
        self.assertEqual(a.thread, f"https://www.reddit.com/r/{NAME}/comments/a1/")
        self.assertEqual((a.link, c.link, d.link), ("", "", ""))
        self.assertEqual(b.link, "https://github.com/Org/Tool?utm_source=reddit")
        self.assertEqual(a.created, datetime(2026, 3, 9, 0, 1, tzinfo=timezone.utc))

    def test_the_author_text_is_kept_readable_and_a_post_without_words_says_what_it_shows(self):
        page = f"https://www.reddit.com/r/{NAME}/comments/a1/x/"
        for text, url, wanted in (
                ("It&amp;s\\_fast &gt; *old*\n\n&#x200B;\n\n\\`run\\`", page, "It&s_fast > *old*\n\n\n\n`run`"),
                ('![img](abc "caption")\n\nSee https://preview.redd.it/a.png?width=9&amp;s=1 and <https://i.redd.it/b.png>',
                 page, "[图片]\n\nSee [图片] and [图片]"),
                ("Demo:\nhttps://reddit.com/link/a1/video/xyz/player", page, "Demo:\n[视频]"),
                ("Notes on it", "https://github.com/Org/Tool", "Notes on it"),
                ("", "https://i.redd.it/a.png", "[图片]"), ("", "https://www.reddit.com/gallery/a1", "[图片]"),
                ("", "https://v.redd.it/abc", "[视频]"), (None, "https://github.com/Org/Tool", ""), ("", page, ""),
                ("[removed]", "https://i.redd.it/a.png", ""), ("[deleted]", page, "")):
            with self.subTest(text=text, url=url):
                post, = reddit.posts(client(reply(row(1, selftext=text, url=url))), NAME, DAY)
                self.assertEqual(post.text, wanted)
        with self.assertRaises(CollectionError):
            reddit.posts(client(reply(row(1, selftext=["x"]))), NAME, DAY)

    def test_full_pages_continue_from_the_last_second_without_repeats(self):
        first = [row(n) for n in range(100)]
        fake = client(reply(*first), reply(first[-1], row(100), row(101, created_utc=START + 86400)))
        found = reddit.posts(fake, NAME, DAY)
        self.assertEqual(len(found), 101)
        again = parse_qs(urlsplit(fake.get.call_args.args[0]).query)
        self.assertEqual(again["after"], [str(START + 99 * 60 - 1)])

    def test_reject_wrong_board_wrong_day_bad_numbers_disorder_and_endless_pages(self):
        full = [row(n) for n in range(100)]
        for bad in ([reply(row(1, subreddit="Other"))], [reply(row(1, created_utc=START - 1))],
                    [reply(row(1, created_utc=START + 86401))], [reply(row(1, score=True))],
                    [reply(row(1, score="80"))], [reply(row(1, num_comments=-1))],
                    [reply(row(1, id="../a"))], [reply(row(1, title=None))], [reply(row(2), row(1))],
                    [b"{}"], [b"[]"], [json.dumps(dict(data={})).encode()], [b"<html>"],
                    [reply(*full), reply(*full)], [reply(*full, row(200))]):
            with self.subTest(raw=bad[0][:50]), self.assertRaises(CollectionError):
                reddit.posts(client(*bad), NAME, DAY)
        steady = [reply(*[row(page * 100 + n) for n in range(100)]) for page in range(12)]
        with self.assertRaises(CollectionError):
            reddit.posts(client(*steady), NAME, DAY)

    def test_a_timed_out_query_waits_and_is_asked_once_more_only(self):
        slow = CollectionError("HTTP 422")
        with patch("my_ai_news.reddit.time.sleep") as wait:
            self.assertEqual(len(reddit.posts(client(slow, reply(row(1))), NAME, DAY)), 1)
            wait.assert_called_once_with(10)
            twice = client(slow, slow, reply(row(1)))
            with self.assertRaisesRegex(CollectionError, "查询超时"):
                reddit.posts(twice, NAME, DAY)
            self.assertEqual(twice.get.call_count, 2)
            other = client(CollectionError("HTTP 404"), reply(row(1)))
            with self.assertRaisesRegex(CollectionError, "HTTP 404"):
                reddit.posts(other, NAME, DAY)
            self.assertEqual((other.get.call_count, wait.call_count), (1, 2))

    def test_names_come_from_the_list_or_are_checked_before_use(self):
        table = ("| Reddit | https://www.reddit.com/ | 浏览器 | 全站 |\n"
                 "| r/LocalLLaMA | https://www.reddit.com/r/LocalLLaMA/ | Arctic Shift | |\n"
                 "| r/mcp | https://www.reddit.com/r/mcp | Arctic Shift | |\n"
                 "| 重复 | https://www.reddit.com/r/localllama/ | Arctic Shift | |\n")
        with patch("my_ai_news.reddit.LIST") as listed:
            listed.read_text.return_value = table
            self.assertEqual(reddit.subreddits(), ["LocalLLaMA", "mcp"])
            self.assertEqual(reddit.subreddits(["localllama", "OpenAI", "openai"]), ["LocalLLaMA", "OpenAI"])
            for bad in ("r/OpenAI", "a", "../x", "Open AI", "x" * 22, ""):
                with self.subTest(name=bad), self.assertRaises(CollectionError):
                    reddit.subreddits([bad])
            listed.read_text.return_value = "| Reddit | https://www.reddit.com/ | 浏览器 | 全站 |\n"
            self.assertEqual(reddit.subreddits(), [])


class GatherTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.listed = self.enterContext(patch("my_ai_news.reddit.LIST"))
        self.listed.read_text.return_value = "| Reddit | https://www.reddit.com/ | 浏览器 | 全站 |\n"
        self.enterContext(patch("my_ai_news.catalog.load", return_value=[]))
        self.client = self.enterContext(patch("my_ai_news.http.Client"))
        self.conn = self.enterContext(patch.object(redlisten, "HTTPSConnection"))
        self.sleep = self.enterContext(patch.object(redlisten.time, "sleep"))
        self.enterContext(patch.object(redlisten, "KEY_FILE", self.root / "test.key"))

    def call(self, *args):
        out, err = StringIO(), StringIO()
        with patch("sys.argv", ["news", "gather", "--data-dir", str(self.root), *args]), \
                redirect_stdout(out), redirect_stderr(err):
            return main(), out.getvalue(), err.getvalue()

    def redlisten(self, *answers):
        redlisten.KEY_FILE.write_text("rl_live_" + "test" * 7, encoding="ascii")
        redlisten.KEY_FILE.chmod(0o600)
        self.conn.return_value.getresponse.side_effect = answers
        self.listed.read_text.return_value = f"| r/{NAME} | https://www.reddit.com/r/{NAME}/ | Redlisten | |\n"

    def test_weekly_short_pages_are_checked_beyond_the_cutoff_and_rereads_refresh_posts(self):
        now = datetime.now(timezone.utc).timestamp() - 600

        def post(n, score, **kw):
            return row(n, score=score, created_utc=now - n, **kw)

        self.redlisten(
            weekly(post(1, 51, id="t3_a1", title="A &amp; B", selftext="Full text", author="not-kept",
                        url_overridden_by_dest="https://example.org/original"),
                   post(2, 47), post(3, 49), post(4, 48), post(5, 50), after="t3_a5"),
            weekly(post(5, 50), post(6, 52), post(7, 4), after="t3_a7"),
            weekly(post(8, 25), post(9, 12), after="t3_a9", X_Quota_Limit=1000, X_Quota_Used=70,
                   X_Items_Limit=50000, X_Items_Used=3201),
            weekly(post(1, 60, selftext="Full"), post(3, 50), post(10, 400, selftext="[deleted]"),
                   row(11, score=81, created_utc=now - 7 * 86400)))
        code, out, err = self.call("--channel", "reddit")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("本入口首次入库 3", out)
        self.assertIn("本轮请求 3 次，返回 10 条，本月预计还可用 929 次、46797 条", out)
        self.assertEqual(self.sleep.call_count, 2)
        self.assertTrue(all(c.args[0] == redlisten.HOST for c in self.conn.call_args_list))
        calls = self.conn.return_value.request.call_args_list
        self.assertEqual(calls[0].args, ("GET", f"/r/{NAME}/top.json?limit=50&t=week"))
        self.assertTrue(calls[1].args[1].endswith("&after=t3_a5"))
        self.assertTrue(calls[2].args[1].endswith("&after=t3_a7"))
        self.assertTrue(calls[0].kwargs["headers"]["Authorization"].startswith("Bearer rl_live_"))
        with read_database(self.root) as db:
            first = json.loads(db.execute("SELECT item FROM channel_entries WHERE uid='a1'").fetchone()[0])
            self.assertEqual(first["title"], "A & B")
            self.assertNotIn("not-kept", str(first))
        self.assertIn("本入口首次入库 1", self.call("--channel", "reddit")[1])
        self.client.return_value.get.assert_not_called()
        with read_database(self.root) as db:
            self.assertEqual([r[0] for r in db.execute("SELECT query_day FROM channel_runs")], ["", ""])
            self.assertEqual(db.execute("SELECT count(*) FROM channel_gaps").fetchone()[0], 0)
            entries = {r[0]: json.loads(r[1]) for r in db.execute("SELECT uid,item FROM channel_entries")}
            self.assertEqual(set(entries), {"a1", "a3", "a5", "a6"})
            self.assertEqual(entries["a1"]["url"], "https://example.org/original")
            self.assertEqual(entries["a1"]["metrics"]["points"], 60)
            self.assertEqual(db.execute("SELECT body FROM channel_bodies").fetchone()[0], "Full text")
            self.assertFalse(any("not-kept" in s or "rl_live_" in s for s in db.iterdump()))

    def test_weekly_reading_extends_the_same_archive_entry_without_covering_another_date(self):
        yesterday = datetime.now(timezone.utc).date() - timedelta(days=1)
        stamp = int(datetime(yesterday.year, yesterday.month, yesterday.day, 12, tzinfo=timezone.utc).timestamp())
        self.client.return_value.get.return_value = reply(row(1, created_utc=stamp, selftext="The full original"))
        self.redlisten(weekly(row(1, created_utc=float(stamp), score=112, url="https://i.redd.it/a.png")))
        self.assertEqual(self.call("--channel", "reddit", "--reddit-date", str(yesterday))[0], 0)
        self.assertIn("本入口首次入库 0", self.call("--channel", "reddit")[1])
        with read_database(self.root) as db:
            self.assertEqual([r[0] for r in db.execute("SELECT query_day FROM channel_runs ORDER BY id")],
                             [str(yesterday), ""])
            item, = list(db.execute("SELECT item,body FROM channel_entries JOIN channel_bodies USING(feed,uid)"))
            self.assertEqual((json.loads(item["item"])["metrics"]["points"], item["body"]), (112, "The full original"))

    def test_no_key_or_skipped_host_never_falls_back_to_another_service(self):
        args = ("--channel", "reddit", "--subreddit", NAME)
        self.assertIn("redlisten.key", self.call(*args)[2])
        self.redlisten()
        redlisten.KEY_FILE.chmod(0o644)
        self.assertIn("600", self.call(*args)[2])
        self.assertIn("按指定跳过", self.call(*args, "--skip-host", redlisten.HOST)[2])
        self.conn.assert_not_called()
        self.client.return_value.get.assert_not_called()

    def test_restriction_stops_all_boards_without_echoing_keys_or_following_redirects(self):
        for status in (302, 401, 403, 429, 503):
            with self.subTest(status=status):
                self.conn.reset_mock()
                response = weekly(status=status, Location="https://other.invalid/")
                response.read.return_value = b"private server response"
                self.redlisten(response)
                code, out, err = self.call("--channel", "reddit", "--subreddit", NAME, "--subreddit", "OpenAI")
                self.assertEqual((code, self.conn.call_count), (1, 1))
                self.assertNotIn("private", out + err)
                self.assertNotIn("rl_live_", out + err)
                with read_database(self.root) as db:
                    last = list(db.execute("SELECT status,stopped_host FROM channel_runs ORDER BY id DESC LIMIT 2"))
                    self.assertEqual([tuple(r) for r in last], [("error", "" if status == 503 else redlisten.HOST)] * 2)

    def test_stale_partial_malformed_and_stuck_lists_are_not_coverage(self):
        recent = row(1, created_utc=datetime.now(timezone.utc).timestamp() - 3600)
        for answers in ((weekly(),), (weekly(recent, X_Data_Partial=1),), (weekly(recent, X_Data_Stale=1),),
                        (weekly(dict(recent, subreddit="Other")),), (weekly(recent, after="https://other.example"),),
                        (weekly(recent, after="t3_a1"), weekly(recent, after="t3_a2")),
                        (weekly(recent, after="t3_a1"), weekly(dict(recent, id="a2"), after="t3_a1"))):
            with self.subTest(pages=len(answers)):
                self.redlisten(*answers)
                self.assertEqual(self.call("--channel", "reddit")[0], 1)
        with read_database(self.root) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM channel_entries").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM channel_runs WHERE status='ok'").fetchone()[0], 0)

    def test_quota_ends_before_the_next_page_and_no_credentials_in_transport_errors(self):
        recent = row(1, created_utc=datetime.now(timezone.utc).timestamp() - 3600)
        for limit in (dict(X_Quota_Limit=1000, X_Quota_Used=999), dict(X_Items_Limit=50000, X_Items_Used=49955)):
            self.redlisten(weekly(recent, after="t3_a1", **limit))
            self.assertIn("免费额度不足", self.call("--channel", "reddit")[2])
        self.redlisten(weekly(recent, X_Items_Limit=50000, X_Items_Used=49999))
        self.assertIn("免费额度不足", self.call("--channel", "reddit")[2])
        self.redlisten(weekly(status=429, Retry_After="604800"))
        self.assertIn("最早重试", self.call("--channel", "reddit")[2])
        self.redlisten(OSError("private header"))
        code, out, err = self.call("--channel", "reddit")
        self.assertEqual(code, 1)
        self.assertNotIn("private", out + err)

    def test_bad_requests_stop_before_network_or_writing(self):
        today = datetime.now(timezone.utc).date()
        for args in (("--channel", "reddit"), ("--channel", "hn", "--subreddit", NAME),
                     ("--channel", "reddit", "--subreddit", "r/x"),
                     ("--channel", "hn", "--reddit-date", str(DAY)),
                     ("--channel", "hn", "--reddit-source", "redlisten"),
                     ("--channel", "reddit", "--reddit-source", "redlisten", "--reddit-back", "4"),
                     ("--channel", "reddit", "--reddit-source", "redlisten", "--reddit-date", str(DAY)),
                     ("--channel", "reddit", "--subreddit", NAME, "--reddit-date", str(today))):
            with self.subTest(args=args):
                self.assertEqual(self.call(*args)[0], 1)
        self.client.assert_not_called()
        self.assertEqual(list(self.root.iterdir()), [])

    def test_keep_hot_posts_with_their_text_refresh_scores_and_never_store_authors(self):
        tool = row(2, url="https://github.com/Org/Tool", title="Show: an open source AI agent")
        quiet = row(3, score=49)
        plain = row(4, title="Weekend thread")
        self.client.return_value.get.side_effect = [
            reply(row(1, author="profile-name", selftext="What I tried"), tool, dict(quiet, selftext="Too quiet"), plain),
            reply(row(1, score=300, selftext="What I tried"), tool, dict(quiet, score=51), plain)]
        args = ("--channel", "reddit", "--subreddit", NAME, "--reddit-date", str(DAY))
        code, out, _ = self.call(*args)
        self.assertEqual(code, 0)
        self.assertIn(f"reddit/{NAME} 保留 3，本入口首次入库 3", out)
        self.assertIn("当天 4 帖", out)
        self.assertIn("保存 1 帖的主帖正文", out)
        self.assertIn("本入口首次入库 1", self.call(*args)[1])
        self.assertTrue(all(c.args[0].startswith(reddit.API) for c in self.client.return_value.get.call_args_list))
        with read_database(self.root) as db:
            rows = [r[0] for r in db.execute("SELECT item FROM channel_entries ORDER BY uid")]
            self.assertFalse(any("profile-" in r or "What I tried" in r for r in rows))
            self.assertEqual([tuple(r) for r in db.execute("SELECT uid,body,run FROM channel_bodies")],
                             [("a1", "What I tried", 1)])
            first, second = json.loads(rows[0]), json.loads(rows[1])
            self.assertEqual(first["metrics"], dict(points=300, comments=5, subreddit=NAME))
            self.assertEqual(first["url"], first["via"])
            self.assertEqual((second["url"], second["via"]),
                             ("https://github.com/Org/Tool", f"https://www.reddit.com/r/{NAME}/comments/a2/"))
            self.assertEqual([r[0] for r in db.execute("SELECT DISTINCT query_day FROM channel_runs")], [str(DAY)])
            result = select(db, [], DAY, level="all", channels=["reddit"])
        levels = {i["title"]: i for i in result["items"]}
        self.assertEqual(levels["Weekend thread"]["level"], "review")
        self.assertEqual(levels[tool["title"]]["level"], "keep")
        self.assertEqual(levels[tool["title"]]["date_basis"], "发帖")
        self.assertEqual(levels[tool["title"]]["sources"][0]["label"], f"Reddit · r/{NAME}")

    def test_archive_looks_back_three_finished_days_and_an_empty_day_is_a_gap(self):
        today = datetime.now(timezone.utc).date()
        stamp = lambda back: int(datetime(today.year, today.month, today.day, tzinfo=timezone.utc).timestamp()) - back * 86400
        self.listed.read_text.return_value = f"| r/{NAME} | https://www.reddit.com/r/{NAME}/ | Arctic Shift | |\n"
        self.client.return_value.get.side_effect = [
            reply(row(1, created_utc=stamp(1))), reply(), reply(row(3, created_utc=stamp(3)))]
        code, out, err = self.call("--channel", "reddit", "--reddit-source", "arctic-shift")
        self.assertEqual(code, 1)
        self.assertEqual(out.count("保留 1"), 2)
        self.assertIn("没有读到帖子", err)
        starts = [int(parse_qs(urlsplit(c.args[0]).query)["after"][0]) for c in self.client.return_value.get.call_args_list]
        self.assertEqual(starts, [stamp(1), stamp(2), stamp(3)])

    def test_default_gather_skips_reddit_until_the_list_names_a_subreddit(self):
        with patch("my_ai_news.gather.collect_feed", return_value=True) as collect, \
                patch("my_ai_news.wechat.default_subscriptions", return_value={}):
            code, out, _ = self.call()
        self.assertEqual(code, 0)
        self.assertIn("reddit 社区清单里还没有 subreddit，本次跳过", out)
        self.assertFalse(any(c.args[1].startswith("reddit/") for c in collect.call_args_list))

    def test_a_failing_archive_is_asked_once_and_the_missed_days_come_later(self):
        today = datetime.now(timezone.utc).date()

        def answer(url, **_):
            query = parse_qs(urlsplit(url).query)
            return reply(row(1, subreddit=query["subreddit"][0], created_utc=int(query["after"][0]) + 60))

        get = self.client.return_value.get
        get.side_effect = answer
        old = ("--channel", "reddit", "--subreddit", NAME, "--reddit-date", str(today - timedelta(days=6)))
        self.assertEqual(self.call(*old)[0], 0)
        get.reset_mock()
        get.side_effect = CollectionError("HTTP 500")
        archive = ("--channel", "reddit", "--reddit-source", "arctic-shift", "--subreddit", NAME)
        code, _, err = self.call(*archive, "--subreddit", "OpenAI")
        self.assertEqual((code, get.call_count), (1, 1))
        self.assertIn("剩下 7 次读取这次不再请求", err)
        get.reset_mock()
        get.side_effect = answer
        self.assertEqual(self.call(*archive)[0], 0)
        with read_database(self.root) as db:
            read = {r[0] for r in db.execute("SELECT query_day FROM channel_runs WHERE status='ok'")}
        self.assertEqual(read, {str(today - timedelta(days=n)) for n in (1, 2, 3, 4, 5, 6)})
