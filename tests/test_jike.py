from contextlib import redirect_stdout, redirect_stderr
from datetime import date
from html import escape
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from my_ai_news.__main__ import main
from my_ai_news.http import CollectionError
from my_ai_news.jike import listing
from my_ai_news.shortlist import select
from my_ai_news.state import read_database

ID = "a" * 24
NAME = "AI探索站"
URL = "https://m.okjike.com/topics/" + ID
TOPIC = dict(id=ID, type="TOPIC", content=NAME, isValid=True)


def post(n, **kw):
    row = dict(id=f"{n:024x}", topic=TOPIC, type="ORIGINAL_POST", content="AI 研究员的讨论",
               user=dict(name="profile-name"), subtitle="profile-bio", status="NORMAL",
               createdAt="2026-03-09T03:00:00+08:00", urlsInText=[], likeCount=4, commentCount=2)
    row.update(kw)
    return row


def page(*posts):
    data = dict(page="/topics/[id]", query=dict(id=ID), props=dict(pageProps=dict(topic=TOPIC, posts=posts)))
    cards = []
    for row in posts:
        content = row["content"]
        for u in row["urlsInText"]:
            content = content.replace(u["originalUrl"], u["title"])
        cards.append(f"""<li><div class="jsx text">{escape(content)}</div>
           <span class="like-count">{row["likeCount"]}</span>
           <span class="comment-count">{row["commentCount"]}</span></li>""")
    return (f'<h1>{NAME}</h1><ul>{"".join(cards)}</ul>'
            f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script>').encode()


class JikeTests(TestCase):
    def test_check_each_card_ignore_profile_and_media_preserve_times_not_order(self):
        link = dict(originalUrl="https://example.org/post", title="example.org")
        raw = page(post(1, content="AI " + link["originalUrl"], urlsInText=[link]),
                   post(2, video={"uri": "do-not-open"}), post(3, content="X" * 200,
                                                            createdAt="2026-03-09T00:01:00Z"),
                   post(4, audio={"uri": "do-not-open"}), post(5, content=""),
                   post(6, linkInfo=dict(title="Release Notes", linkUrl="https://example.org/entry")))
        posts, total = listing(raw, NAME, URL)
        self.assertEqual((len(posts), total), (2, 6))
        self.assertEqual(posts[0].excerpt, "AI example.org")
        self.assertEqual(posts[0].published, "2026-03-08T19:00:00+00:00")
        self.assertEqual(posts[1].excerpt, "X" * 100 + "…")

    def test_no_mixed_topics_hidden_rows_duplicates_or_silent_partial_parse(self):
        one = page(post(1))
        for bad in (page(), page(post(1), post(1)), page(post(1, status="HIDDEN")),
                    page(post(1, topic=dict(TOPIC, id="b" * 24))), page(post(1, isSuppressed=True)),
                    page(post(1, createdAt="2026-03-08")), page(post(1, likeCount=True)),
                    one.replace(b">4<", b">6<"), one.replace(b"AI ", b"XX ", 1),
                    one.replace(b"<li>", b"<div>"), one.replace(b"<h1>", b"<h1>X"),
                    page(post(1, id="../post"))):
            with self.subTest(raw=bad[:60]), self.assertRaises(CollectionError):
                listing(bad, NAME, URL)

    def test_gather_from_list_only_and_keep_first_seen_when_counters_change(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        links = "| " + NAME + " | " + URL + " | 官网 |"
        options = ["news", "gather", "--data-dir", str(root), "--channel", "jike"]
        news = post(2, content="新的 AI 工具开源")
        with patch("my_ai_news.jike.LIST") as catalog, patch("my_ai_news.http.Client") as client, \
                redirect_stderr(StringIO()), redirect_stdout(StringIO()):
            catalog.read_text.return_value = links
            with patch("sys.argv", [*options, "--circle", "wrong"]):
                self.assertEqual(main(), 1)
            with patch("sys.argv", ["news", "gather", "--channel", "hn", "--circle", NAME]):
                self.assertEqual(main(), 1)
            client.assert_not_called()
            client.return_value.get.side_effect = [page(post(1), news), page(news, post(1, likeCount=8))]
            with patch("sys.argv", options):
                self.assertEqual(main(), 0)
                self.assertEqual(main(), 0)
            self.assertEqual([c.args for c in client.return_value.get.call_args_list], [(URL,), (URL,)])
        with read_database(root) as db:
            rows = db.execute("SELECT first_run,last_run,item FROM channel_entries").fetchall()
            self.assertEqual([(r[0], r[1]) for r in rows], [(1, 2), (1, 2)])
            self.assertFalse(any("profile-" in r[2] for r in rows))
            result = select(db, [], date(2026, 3, 9), level="all", channels=["jike"])
            a, b = result["items"]
            self.assertEqual((a["level"], b["level"]), ("keep", "review"))
            self.assertEqual(a["date_basis"], "发帖")
            self.assertTrue(a["url"].endswith("/originalPosts/" + news["id"]))
            self.assertEqual(b["sources"][0]["metrics"]["likes"], 8)
