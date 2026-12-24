from contextlib import redirect_stdout, redirect_stderr
from datetime import date, datetime, timedelta, timezone
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlsplit

from my_ai_news import reddit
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

    def call(self, *args):
        out, err = StringIO(), StringIO()
        with patch("sys.argv", ["news", "gather", "--data-dir", str(self.root), *args]), \
                redirect_stdout(out), redirect_stderr(err):
            return main(), out.getvalue(), err.getvalue()

    def test_bad_requests_stop_before_network_or_writing(self):
        today = datetime.now(timezone.utc).date()
        for args in (("--channel", "reddit"), ("--channel", "hn", "--subreddit", NAME),
                     ("--channel", "reddit", "--subreddit", "r/x"),
                     ("--channel", "hn", "--reddit-date", str(DAY)),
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

    def test_default_looks_back_three_finished_days_and_an_empty_day_is_a_gap(self):
        today = datetime.now(timezone.utc).date()
        stamp = lambda back: int(datetime(today.year, today.month, today.day, tzinfo=timezone.utc).timestamp()) - back * 86400
        self.listed.read_text.return_value = f"| r/{NAME} | https://www.reddit.com/r/{NAME}/ | Arctic Shift | |\n"
        self.client.return_value.get.side_effect = [
            reply(row(1, created_utc=stamp(1))), reply(), reply(row(3, created_utc=stamp(3)))]
        code, out, err = self.call("--channel", "reddit")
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
        code, _, err = self.call("--channel", "reddit", "--subreddit", NAME, "--subreddit", "OpenAI")
        self.assertEqual((code, get.call_count), (1, 1))
        self.assertIn("剩下 7 次读取这次不再请求", err)
        get.reset_mock()
        get.side_effect = answer
        self.assertEqual(self.call("--channel", "reddit", "--subreddit", NAME)[0], 0)
        with read_database(self.root) as db:
            read = {r[0] for r in db.execute("SELECT query_day FROM channel_runs WHERE status='ok'")}
        self.assertEqual(read, {str(today - timedelta(days=n)) for n in (1, 2, 3, 4, 5, 6)})
