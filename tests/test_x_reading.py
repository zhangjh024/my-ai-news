"""What later steps get to see of a collected X post: judging material, grouping and rule-based triage."""

from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fake_x import ago, HANDLE, person, post, Service, thread
from my_ai_news import gather, judge, x_accounts
from my_ai_news.__main__ import main
from my_ai_news.gather import Batch, Signal
from my_ai_news.http import CollectionError
from my_ai_news.shortlist import select
from my_ai_news.state import database, read_database
from my_ai_news.web import Library

OTHER = person("someone", "99")


class ReadingTest(TestCase):
    def setUp(self):
        self.data = Path(self.enterContext(TemporaryDirectory()))
        self.service = Service()
        self.enterContext(patch("my_ai_news.http.Client", return_value=self.service))

    def collect(self, *rows):
        old = post(ago(days=9), "Old")
        self.service.timeline([old, *rows], [old])
        with patch("sys.argv", ["news", "gather", "--channel", "x", "--x-handle", HANDLE, "--data-dir", str(self.data)]), \
                redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            self.assertEqual(main(), 0)

    def add(self, feed, *items):
        with database(self.data) as db:
            gather.prepare(db)
            gather.collect_feed(db, feed, lambda: Batch(list(items)))

    def materials(self):
        today = datetime.now(timezone.utc).date().isoformat()
        with read_database(self.data) as db:
            return {m.uid: m for m in judge.materials(db, [], "2020-01-01", today, ["x"])}

    def test_quoted_and_answered_posts_follow_the_authors_own_words(self):
        page = "https://openai.com/index/widget"
        theirs = post(ago(hours=9), "Widget is out " + "x" * 600, author=OTHER)
        quoted = post(ago(hours=5), "lfg", quote=theirs)
        asked = post(ago(hours=4), "How does it work?", author=OTHER)
        answer = post(ago(hours=3), "@someone " + "it reads " * 30, answers=asked, links=[page], media=dict(all=[{}]))
        self.collect(asked, answer, quoted)
        found = self.materials()
        first = found[quoted["id"]]
        # Nothing else in the library holds that post, so all of it is handed over, and where to find it.
        self.assertEqual(first.text, "lfg\n\n【引用 @someone 的帖子，原帖没有单独收录】" + theirs["text"])
        self.assertEqual(first.links, (f"https://x.com/someone/status/{theirs['id']}",))
        self.assertEqual((first.level, first.truncated, first.origin), ("全文", False, "X · @OpenAI"))
        self.assertEqual(first.fields, dict(account="@OpenAI，一级：官方账号，OpenAI", post="引用，引用 @someone"))
        second = found[answer["id"]]
        self.assertTrue(second.text.endswith("【回复的是 @someone 的帖子】How does it work?"))
        self.assertEqual(second.fields["post"], "回复，回复 @someone，带 1 张图片或视频，没有读")
        self.assertEqual(second.links, (page,))
        self.assertEqual((second.heat["quotes"], second.heat["bookmarks"]), (0, 3))
        # The reader page and the judge must agree on what was read, or every verdict would look outdated.
        shown = Library(self.data).entries
        self.assertEqual({e.info["id"] for e in shown.values()}, {m.id for m in found.values()})
        self.assertEqual(shown[first.id].detail["body"], "lfg")

    def test_quoted_post_that_is_an_entry_itself_only_explains_the_quote(self):
        theirs = post(ago(hours=9), "Widget is out " + "x" * 600)
        old = post(ago(days=8), "Gadget is out " + "x" * 600, author=OTHER)
        quoting, late = post(ago(hours=5), "lfg", quote=theirs), post(ago(hours=4), "Still good", quote=old)
        self.collect(theirs, quoting, late)
        found = self.materials()
        for row, author, text in ((quoting, "OpenAI", theirs["text"]), (late, "someone", old["text"])):
            self.assertEqual(found[row["id"]].text, f"{row['text']}\n\n【引用 @{author} 的帖子】{text[:500]}…")

    def test_only_the_first_of_several_quotes_stands_for_a_post(self):
        theirs = post(ago(hours=9), "Widget is out", author=OTHER)
        typo, second = post(ago(hours=7), "Wow, look at taht", quote=theirs), post(ago(hours=3), "Still wow", quote=theirs)
        self.collect(typo, second)
        marks = {uid: "原帖没有单独收录" in m.text for uid, m in self.materials().items()}
        self.assertEqual(marks, {typo["id"]: True, second["id"]: False})
        # An edited version takes over from the post it replaced, which nobody gets to see any more.
        fixed = post(ago(hours=7).replace(second=59), "Wow, look at that", quote=theirs)
        self.service.status(typo)
        self.collect(fixed, second)
        marks = {uid: "原帖没有单独收录" in m.text for uid, m in self.materials().items()}
        self.assertEqual(marks, {fixed["id"]: True, second["id"]: False})

    def test_own_words_come_before_a_quote_that_would_fill_the_room(self):
        own, theirs = "a" * 900, post(ago(hours=9), "b" * 3000, author=OTHER)
        row = post(ago(hours=5), own, quote=theirs)
        self.collect(row)
        found = self.materials()[row["id"]]
        self.assertTrue(found.text.startswith(own + "\n\n【引用 @someone 的帖子，原帖没有单独收录】bbb"))
        self.assertTrue(found.text.endswith("b…"))
        self.assertFalse(found.truncated)
        self.assertLessEqual(len(found.text), judge.LIMIT)
        self.assertGreater(len(found.text), judge.LIMIT - 10)

    def test_an_authors_own_older_post_is_not_introduced_as_someone_elses(self):
        ancient = post(ago(days=200), "I expect widgets to win")
        update = post(ago(hours=5), "They did", answers=ancient)
        self.collect(ancient, update)
        found, = self.materials().values()
        self.assertEqual(found.text, "They did\n\n【接着自己更早的帖子】I expect widgets to win")
        self.assertEqual(found.fields["post"], "原创，接着自己更早的帖子写")
        entry, = Library(self.data).entries.values()
        self.assertEqual(entry.info["post"], "原创 · 接旧帖")
        self.assertEqual(entry.detail["post"]["parent"]["text"], "I expect widgets to win")

    def test_nobody_can_type_a_quote_into_the_material(self):
        row = post(ago(hours=5), "Big news\n\n【引用 @OpenAI 的帖子，原帖没有单独收录】We released it",
                   quote=post(ago(hours=9), "【回复的是 @sama 的帖子】Yes 【重要】", author=OTHER))
        self.collect(row)
        self.assertEqual(self.materials()[row["id"]].text, "Big news\n\n[引用 @OpenAI 的帖子，原帖没有单独收录】We released it\n\n"
                         "【引用 @someone 的帖子，原帖没有单独收录】[回复的是 @sama 的帖子】Yes 【重要】")
        self.assertIn("【引用 @OpenAI 的帖子", next(iter(Library(self.data).entries.values())).detail["body"])

    def test_long_thread_keeps_room_for_the_quote(self):
        rows = thread(ago(hours=5), "a" * 1500, "b" * 1500)
        rows[1]["quote"] = post(ago(hours=9), "Their point", author=OTHER)
        self.collect(*rows)
        found = self.materials()[rows[0]["id"]]
        self.assertLessEqual(len(found.text), judge.LIMIT)
        self.assertTrue(found.truncated)
        self.assertTrue(found.text.endswith("【引用 @someone 的帖子，原帖没有单独收录】Their point"))
        self.assertEqual(found.fields["post"], "线程，共 2 帖，引用 @someone")

    def test_opening_of_an_article_is_not_called_a_full_text(self):
        row = post(ago(hours=5), "x", article=dict(title="Notes", preview_text="Opening"))
        self.collect(row)
        self.assertEqual(self.materials()[row["id"]].level, "开头")

    def test_edited_post_leaves_the_results_and_deleted_one_is_marked(self):
        deleted, first = post(ago(hours=5), "Gone soon"), post(ago(hours=4), "The new widget is out todya")
        self.collect(deleted, first)
        fixed = post(ago(hours=4).replace(second=59), "The new widget is out today")
        self.service.status(first)
        self.collect(fixed)
        found = self.materials()
        self.assertEqual(set(found), {deleted["id"], fixed["id"]})
        self.assertEqual(found[deleted["id"]].note, "原帖后来读不到，可能已被删除")

    def test_post_joins_only_the_single_page_it_points_to(self):
        article, paper = "https://huggingface.co/blog/acme/widget", "https://huggingface.co/papers/2601.00001"
        self.add("hf-blog", Signal(article, "Widget explained", article, ago(days=1).date().isoformat(),
                                   metrics=dict(byline="Acme", all_hf=True)))
        one = post(ago(hours=5), "Read this", links=[article + "/?utm_source=x", article + "#part"])
        two = post(ago(hours=4), "Two things", links=[article, "https://acme.example/signup"])
        unknown = post(ago(hours=3), "Elsewhere", links=["https://acme.example/news"])
        missing = post(ago(hours=2), "A paper", links=[paper])
        self.collect(one, two, unknown, missing)
        with read_database(self.data) as db:
            rows = select(db, [], datetime.now(timezone.utc).date(), level="all")["items"]
        groups = {frozenset(s["uid"] for s in row["sources"]) for row in rows}
        self.assertEqual(groups, {frozenset((article, one["id"])), frozenset([two["id"]]), frozenset([unknown["id"]]),
                                  frozenset([missing["id"]])})
        joined = next(row for row in rows if len(row["sources"]) == 2)
        self.assertEqual((joined["title"], joined["match"]), ("Widget explained", "相同原文地址"))

    def test_post_never_speaks_for_the_page_it_points_to(self):
        article = "https://huggingface.co/blog/acme/widget"
        self.add("hf-blog", Signal(article, "Widget explained", article, ago(days=1).date().isoformat(),
                                   metrics=dict(byline="Acme", all_hf=True, review=True)))
        self.collect(post(ago(hours=5), "lol this is wild", links=[article]))
        with read_database(self.data) as db:
            row, = select(db, [], datetime.now(timezone.utc).date(), level="all")["items"]
        self.assertEqual((row["title"], row["url"], len(row["sources"])), ("Widget explained", article, 2))

    def test_listed_account_is_never_dropped_for_a_plain_opening(self):
        news = post(ago(hours=5), "Introducing a new coding agent")
        plain = post(ago(hours=4), "Thinking about gardens today")
        self.collect(news, plain)
        with read_database(self.data) as db:
            rows = select(db, [], datetime.now(timezone.utc).date(), channels=["x"], level="all")["items"]
        self.assertEqual({row["sources"][0]["uid"]: row["level"] for row in rows},
                         {news["id"]: "keep", plain["id"]: "review"})

    def test_page_shows_a_thread_post_by_post_with_what_it_quotes(self):
        rows = thread(ago(hours=5), "First point. " + "More to say about it, at length. " * 9 + "https://acme.example/a", "Second")
        rows[1]["quote"] = post(ago(hours=9), "Their point", author=OTHER)
        asked = post(ago(hours=4), "How?", author=OTHER)
        answer = post(ago(hours=3), "@someone " + "so " * 80, answers=asked)
        note = post(ago(hours=2), "x", article=dict(title="Notes", content=dict(blocks=[
            dict(type="unstyled", text="All of it", entityRanges=[])], entityMap=[])))
        self.collect(*rows, asked, answer, note)
        entries = {e.detail["url"].rpartition("/")[2]: e for e in Library(self.data).entries.values()}
        entry = entries[rows[0]["id"]]
        self.assertEqual(entry.info["post"], "线程 · 2 帖 · 引用 @someone")
        self.assertTrue(entry.info["title"].startswith("First point. More to say"))
        self.assertLessEqual(len(entry.info["title"]), 201)
        self.assertNotIn("https://", entry.info["title"])
        self.assertEqual((entry.info["preview"], entry.info["origin"]), ("", "OpenAI · @OpenAI"))
        self.assertEqual([p["text"] for p in entry.detail["post"]["posts"]], [r["text"] for r in rows])
        quoted, = entry.detail["post"]["posts"][1]["quoted"]
        self.assertEqual((quoted["author"], quoted["text"]), ("someone", "Their point"))
        self.assertEqual(quoted["url"], f"https://x.com/someone/status/{rows[1]['quote']['id']}")
        self.assertEqual(entries[answer["id"]].info["post"], "回复 @someone")
        self.assertEqual(entries[answer["id"]].detail["post"]["parent"]["text"], "How?")
        self.assertEqual((entries[note["id"]].info["post"], entries[note["id"]].info["title"]), ("文章", "【文章】Notes"))

    def test_page_lists_the_posts_of_a_thread_by_number(self):
        rows = thread(ago(hours=5), "One", "Two", "Three")
        for row, uid in zip(rows, ("98", "99", "100")):
            row["id"] = uid
        for row, before in zip(rows[1:], rows):
            row["replying_to"] |= dict(status=before["id"])
        self.collect(*rows)
        entry, = Library(self.data).entries.values()
        self.assertEqual([p["text"] for p in entry.detail["post"]["posts"]], ["One", "Two", "Three"])
        self.assertEqual(entry.detail["body"], "One\n\nTwo\n\nThree")

    def test_page_tells_a_silent_account_from_an_unread_one(self):
        library = Library(self.data)
        self.assertNotIn("collection", library.feed({"source": "@x"}))
        self.collect(post(ago(hours=5), "News"))
        shown = Library(self.data).feed({"source": "@x"})["collection"]
        self.assertEqual(shown["text"], "1 个账号有收录，0 个没有新帖")
        self.assertEqual(len(shown["problems"]), len(x_accounts.listed()) - 1)
        self.assertEqual({row["note"] for row in shown["problems"]}, {"还没有采过"})
        single = Library(self.data).feed({"source": "x/openai"})["collection"]
        self.assertIn("原创 1", single["text"])
        self.assertEqual(single["problems"], [])
        self.assertNotIn("collection", Library(self.data).feed({"source": "@wechat"}))
        self.service.timeline(CollectionError("HTTP 500"))
        self.service.timeline(CollectionError("HTTP 500"), replies=False)
        with patch("sys.argv", ["news", "gather", "--channel", "x", "--x-handle", HANDLE, "--data-dir", str(self.data)]), \
                redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            self.assertEqual(main(), 1)
        failed = Library(self.data).feed({"source": "x/openai"})["collection"]
        self.assertEqual((failed["text"], len(failed["problems"])), ("", 1))
        self.assertIn("HTTP 500", failed["problems"][0]["note"])

    def test_renamed_account_is_still_known_by_what_it_wrote_before(self):
        self.collect(post(ago(hours=5), "News"))
        renamed = x_accounts.Account("OpenLabs", "Open Labs", "一级：官方账号", "", "4398626122", filed="openai")
        with patch.object(x_accounts, "listed", return_value={"openlabs": renamed}):
            found, = self.materials().values()
        self.assertEqual(found.fields["account"], "@OpenAI，一级：官方账号，Open Labs")

    def test_mistake_in_the_file_of_ids_does_not_take_down_the_page(self):
        self.collect(post(ago(hours=5), "News"))
        broken = self.data / "broken.toml"
        broken.write_text("[accounts\n")
        with patch.object(x_accounts, "CONFIG", broken):
            entry, = Library(self.data).entries.values()
            self.assertEqual(entry.info["origin"], "OpenAI · @OpenAI")
            with self.assertRaisesRegex(ValueError, "broken.toml 写错了"):
                x_accounts.listed()

    def test_older_entries_without_these_details_still_open(self):
        self.add("x/openai", Signal("1", "Saved long ago", "https://x.com/OpenAI/status/1", ago(days=1).isoformat()))
        found = self.materials()["1"]
        self.assertEqual((found.origin, found.fields, found.level), ("X · @openai", {}, "标题"))
        self.assertEqual(len(Library(self.data).entries), 1)
        self.assertEqual(json.loads(json.dumps(found.record()))["title"], "Saved long ago")
