from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from my_ai_news.events import Evidence, group, from_archive
from my_ai_news.gather import Batch, Signal, _record, _SCHEMA
from my_ai_news.state import database, read_database
from test_state import SOURCE, feed, run

NOW = "2026-02-03T00:15:00+00:00"


def ref(feed, url, title="Article", uid=None, published=NOW, summary="", via="", **metrics):
    item = Signal(uid or url, title, url, published, summary, via, metrics)
    return Evidence(feed, feed, item, NOW, NOW)


class TestEventIdentity(TestCase):
    def test_same_article_keeps_titles_and_discussions_and_ignores_only_tracking(self):
        link = "https://example.org/ai/"
        first = ref("official/lab", link, "Original")
        second = ref("hn", link + "?utm_source=hn", "Reader", "15", via="https://news.ycombinator.com/item?id=15")
        third = ref("hn", link[:-1], "Discuss", "22", via="https://news.ycombinator.com/item?id=22")
        for rows in ([first, second, third], [second, third, first]):
            event, = group(rows)
            self.assertEqual(event.primary, first)
            self.assertEqual(event.title, "Original")
            self.assertEqual([r.item.title for r in event.sources], ["Original", "Reader", "Discuss"])
            self.assertEqual([r.item.via for r in event.sources[1:]], [second.item.via, third.item.via])
        values = ["#policy", "#report", "?model=x", "?model=y", ""]
        self.assertEqual(len(group([ref("hn", link + suffix) for suffix in values])), len(values))

    def test_shared_home_pages_and_identical_titles_are_not_proof(self):
        home = "https://example.org/"
        rows = [ref("hn", home, uid="1"), ref("hn", home, uid="2"),
                ref("wechat/A", home + "share?idx=1", uid="a:4:1"),
                ref("wechat/A", home + "share?idx=2", uid="a:4:2"),
                ref("terminal-bench", home, uid="model-A"), ref("terminal-bench", home, uid="model-B")]
        self.assertEqual(len(group(rows)), len(rows))

    def test_exact_repo_id_handles_renames_but_not_reused_names_or_distinct_events(self):
        root = "https://github.com/"
        old = ref("trending", root + "Org/Old", repo="Org/Old", repo_id=10)
        current = ref("github-search", root + "Org/New", repo="Org/New", repo_id=10)
        mention = ref("hn", root + "org/old/?tab=readme-ov-file")
        rows = [old, current, mention]
        event, = group(rows)
        self.assertEqual(len(event.sources), 3)
        other = ref("trending", root + "org/old", repo="org/old", repo_id=25)
        self.assertEqual(len(group([*rows, other])), 3)
        self.assertEqual(len(group(rows, [("ORG/old", 25)])), 2)
        for tail in ("/pull/7", "/issues/7", "/releases/tag/v1", "/blob/main/tool", "/issues"):
            self.assertEqual(len(group([*rows, ref("hn", old.item.url + tail)])), 2)

    def test_paper_number_not_repository_or_similar_title(self):
        rows = [ref("papers", "https://huggingface.co/papers/2601.12345", published="2026-01-02",
                    listed="2026-02-02", repo="lab/repo"),
                ref("hn", "https://arxiv.org/abs/2601.12345v2"), ref("hn", "https://arxiv.org/pdf/2601.12345.pdf"),
                ref("hn", "https://other.org/abs/2601.12345"), ref("hn", "https://github.com/lab/repo"),
                ref("hn", "https://arxiv.org/abs/2601.12346")]
        events = group(rows)
        self.assertEqual(len(events), 4)
        self.assertEqual(len(events[0].sources), 3)
        self.assertEqual(events[0].primary.day, "2026-02-02")
        self.assertEqual(events[0].primary.item.published, "2026-01-02")

    def test_quantized_groups_use_the_checked_parent_and_keep_originals(self):
        refs = [ref("models", "https://huggingface.co/" + slug, slug, slug, group=key) for slug, key in
                [("org/q", "lab/base"), ("lab/base", "lab/base"), ("org/adapter", "org/adapter")]]
        a, b = group(refs)
        self.assertEqual(a.title, "lab/base")
        self.assertEqual(len(a.sources), 2)
        self.assertEqual(b.title, "org/adapter")

    def test_old_archive_read_only_and_new_channels_do_not_import_retired_entries(self):
        tmp = Path(self.enterContext(TemporaryDirectory()))
        with database(tmp) as db:
            run(db, feed("model", "base"))
            db.execute("""INSERT INTO entries SELECT 'openai-api',key,link,fingerprint,item,first_seen,last_seen
                          FROM entries""")
            db.commit()
        with read_database(tmp) as db:
            self.assertEqual(len(from_archive(db, [SOURCE])), 2)
            self.assertFalse(db.execute("PRAGMA table_info(channel_entries)").fetchall())
        with database(tmp) as db:
            db.executescript(_SCHEMA)
            _record(db, "hn", NOW, Batch([Signal("1", "Release", "https://example.org/model/")]))
        path = tmp / "news.sqlite3"
        before = path.read_bytes()
        with read_database(tmp) as db:
            events = from_archive(db, [SOURCE])
            self.assertEqual(len(events), 2)
            self.assertEqual(sorted(len(e.sources) for e in events), [1, 2])
            self.assertEqual(db.execute("SELECT count(*) FROM entries").fetchone()[0], 4)
        self.assertEqual(before, path.read_bytes())
