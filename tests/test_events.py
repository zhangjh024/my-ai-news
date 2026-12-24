from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from my_ai_news.events import Evidence, combine_releases, group, from_archive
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

    def test_launches_listed_under_one_product_page_stay_apart(self):
        page = "https://www.producthunt.com/products/google"
        rows = [ref("producthunt", page, "Gemini Live 1", "2026-12-17/google", listed="2026-12-17"),
                ref("producthunt", page, "Gemini Helium", "2026-12-21/google", listed="2026-12-21"),
                ref("hn", page, "Google on Product Hunt", "9")]
        self.assertEqual(len(group(rows)), 3)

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

    def test_skills_need_visible_repository_full_name_and_same_day_unambiguous_id(self):
        def repo(stamp, rid=1):
            return ref("trending", "https://github.com/Owner/Tools", repo="Owner/Tools",
                       observed=stamp, repo_id=rid)

        def skill(origin, name="build"):
            return ref("skills", f"https://www.skills.sh/{origin}/{name}", title=name, origin=origin)

        items = [skill("owner/tools"), skill("owner/tools", "test"),
                 skill("team/tools"), skill("tools.dev")]
        groups = group([*items, repo(NOW)])
        self.assertEqual(len(groups), 3)
        self.assertEqual(groups[0].primary.feed, "trending")
        self.assertEqual([i.item.title for i in groups[0].sources[1:]], ["build", "test"])
        self.assertEqual(len(group([*items, repo("2026-02-02T23:59:59Z")])), 5)
        self.assertEqual(len(group([*items, repo(NOW, None)])), 5)
        self.assertEqual(len(group([*items, repo(NOW)], [("owner/tools", 2)])), 5)

    def test_quantized_groups_use_the_checked_parent_and_keep_originals(self):
        refs = [ref("models", "https://huggingface.co/" + slug, slug, slug, group=key) for slug, key in
                [("org/q", "lab/base"), ("lab/base", "lab/base"), ("org/adapter", "org/adapter")]]
        a, b = group(refs)
        self.assertEqual(a.title, "lab/base")
        self.assertEqual(len(a.sources), 2)
        self.assertEqual(b.title, "org/adapter")

    def test_refreshing_either_board_retains_only_witnessed_skill_matches(self):
        def skill(uid):
            return Signal(uid, uid, "https://www.skills.sh/lab/app/" + uid, metrics=dict(origin="lab/app"))

        def repo(stamp, rid=30):
            return Signal(str(rid), "Lab/App", "https://github.com/Lab/App",
                          metrics=dict(observed=stamp, repo="Lab/App", repo_id=rid))

        later = "2026-02-04T01:00:00Z"
        for first in ("trending", "skills"):
            root = Path(self.enterContext(TemporaryDirectory()))
            with self.subTest(first=first), database(root) as db:
                db.executescript(_SCHEMA)
                _record(db, "trending", NOW, Batch([repo(NOW)]))
                _record(db, "skills", NOW, Batch([skill("build")]))
                self.assertEqual(len(from_archive(db, [])), 1)
                if first == "skills":
                    _record(db, first, later, Batch([skill("build"), skill("new")]))
                else:
                    _record(db, first, later, Batch([repo(later)]))
                events = from_archive(db, [])
                self.assertEqual(len(events), 2 if first == "skills" else 1)
                project, = [e for e in events if e.key == ("repo-id", "30")]
                _, linked = project.sources
                self.assertEqual(linked.item.uid, "build")
                self.assertEqual(linked.item.metrics["same_day_rank"], dict(day=NOW[:10], repo_id=30))
                _record(db, "trending", later, Batch([repo(later, 91)]))
                self.assertTrue(all(len(e.sources) == 1 for e in from_archive(db, [])))

    def test_no_overlap_inferred_from_days_between_skill_observations(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        with database(root) as db:
            db.executescript(_SCHEMA)
            skill = Signal("s", "Skill", "https://www.skills.sh/lab/app/s", metrics=dict(origin="lab/app"))
            repo = Signal("1", "lab/app", "https://github.com/lab/app",
                          metrics=dict(repo_id=1, repo="lab/app", observed=NOW))
            _record(db, "skills", "2026-02-02T10:00:00Z", Batch([skill]))
            _record(db, "github-search", NOW, Batch([repo]))
            _record(db, "skills", "2026-02-04T10:00:00Z", Batch([skill]))
            self.assertEqual(len(from_archive(db, [])), 2)
            self.assertEqual(db.execute("SELECT count(*) FROM skill_matches").fetchone()[0], 0)

    def test_community_project_needs_one_direct_link_matching_announcement_and_same_day_check(self):
        from dataclasses import replace

        url = "https://github.com/Lab/Agent-UI"
        link = dict(kind="项目", url=url, repo="lab/agent-ui")
        home = ref("github/lab/agent-ui", url, title="Lab/Agent-UI", repo="Lab/Agent-UI",
                   repo_id=27, observed=NOW, homepage=True, summary="AI agent tool")

        def post(title="做了个小工具 Agent UI", links=None, **metrics):
            return ref("v2ex", "https://www.v2ex.com/t/7", title, references=links or [link], **metrics)

        event, = group([post(), home])
        self.assertEqual(event.primary, home)
        self.assertEqual(event.key, ("repo-id", "27"))
        self.assertEqual(event.sources[1].item.url, "https://www.v2ex.com/t/7")
        for other in (post("Agent UI 开源了吗？"), post("Agent UI 新版发布后实测"), post("开源 Agent UIx"),
                      post("开源 Another Tool"), post("给开源 Agent UI 提价格建议"), post(node="promotions"),
                      post(links=[dict(link, kind="issue")]), post(links=[link, link]),
                      post(links=[dict(link, url=url + "/pull/7")]), post(published="2026-02-02")):
            self.assertEqual(len(group([home, other])), 2, other)
        self.assertEqual(len(group([post(), home], [("Lab/Agent-UI", 55)])), 2)
        for state in (dict(homepage=False), dict(review=True)):
            metrics = {**home.item.metrics, **state}
            changed = replace(home, item=replace(home.item, metrics=metrics))
            self.assertEqual(len(group([post(), changed])), 2)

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


class TestReleaseMatching(TestCase):
    def releases(self, *items):
        return combine_releases(group(items))

    def test_release_and_discussion_choose_original_and_preserve_secondary_headlines(self):
        lead = "We're introducing Lab-3.1 Nova, a new model for extended tasks."
        source = ref("official/openai-news", "https://lab.org/new", "Introducing Lab‑3.1 Nova",
                     published="2026-02-01T18:00:00Z", summary=lead)
        forum = ref("official/openai-community", "https://community.lab.org/post",
                    "Introducing Lab-3.1 Nova with new capabilities", published="2026-02-01",
                    summary=lead + " More detail.")
        mention = ref("hn", source.item.url + "/", "Lab 3", via="https://news.ycombinator.com/item?id=8")
        story = ref("wechat/Tech", "https://example.org/news", "重磅！Lab-3.1 Nova震撼发布！其他消息",
                    published="2026-02-02T07:30:00+08:00")
        for rows in ((forum, mention, story, source), (source, story, mention, forum)):
            event, = self.releases(*rows)
            self.assertEqual(event.key, ("release", "lab-3.1 nova", "launch", "2026-02-01"))
            self.assertEqual(event.primary, source)
            self.assertEqual(len(event.sources), 4)
            self.assertIn(story, event.sources)
            self.assertEqual(story.item.published, "2026-02-02T07:30:00+08:00")

    def test_same_day_and_version_not_enough_to_merge_different_events(self):
        source = ref("official/lab", "https://lab.org/new", "Introducing Lab-3.1 Nova")
        for title in ("Lab-3.1 Nova 系统卡", "Lab-3.1 Nova 实测", "Lab-3.1 Nova价格发布",
                      "Lab-3.1 Nova 预览版发布", "Lab-3.1 Nova开源", "Lab-3.1 Nova API发布",
                      "Lab-3.1 Nova Mini发布", "Lab-3.2 Nova发布", "Lab-3.1 Nova 即将发布",
                      "Lab-3.1 Nova发布会", "Lab-3.1 Nova发布？", "Lab-3.1 Nova System Card",
                      "Introducing Lab-3.1 Nova with pricing changes"):
            with self.subTest(title=title):
                other = ref("wechat/news", "https://example.org/other", title)
                self.assertEqual(len(self.releases(source, other)), 2)
        for day in ("2026-02", "", "2026-02-04"):
            other = ref("wechat/news", "https://example.org/other", "Lab-3.1 Nova发布", published=day)
            self.assertEqual(len(self.releases(source, other)), 2)

    def test_media_requires_attribution_product_full_instant_and_release_action(self):
        from dataclasses import replace

        source = ref("official/lab", "https://example.org/post", "Introducing Lab‑3.1 Nova",
                     publisher="Lab", published="2026-02-03T00:15:00Z")
        article = ref("news/site", "https://example.org/story",
                      "Lab says Lab-3.1 Nova now natively understands sound and video",
                      published="2026-02-02T19:15:00-05:00", kind="post")
        launch, = self.releases(source, article)
        self.assertEqual(launch.key, ("release", "lab-3.1 nova", "launch", "2026-02-03"))
        self.assertEqual(launch.sources, [source, article])
        for updates in (dict(published="2026-02-03T00:15:01Z"), dict(published="2026-02-03"),
                        dict(published="2026-02-03T00:15:00"), dict(metrics=dict(kind="quickPost")),
                        dict(title="Rival launches Lab-3.1 Nova"), dict(title="Lab launches Lab-3.1 Nova Mini"),
                        dict(title="Lab launches Lab-3.1 Nova with new pricing"),
                        dict(title="Lab announces Lab-3.1 Nova with preview access"),
                        dict(title="Lab says Lab-3.1 Nova now costs less"), dict(title="Lab-3.1 Nova review")):
            with self.subTest(updates=updates):
                other = replace(article, item=replace(article.item, **updates))
                self.assertEqual(len(self.releases(source, other)), 2)
        duplicate = replace(source, item=replace(source.item, url="https://example.org/second"))
        self.assertEqual(len(self.releases(source, duplicate, article)), 3)
        later = replace(duplicate, item=replace(duplicate.item, published="2026-02-03T12:00:00Z"))
        self.assertEqual(len(self.releases(source, later, article)), 3)
        second = replace(article, item=replace(article.item, url="https://example.org/another"))
        self.assertEqual(len(self.releases(source, article, second)), 3)

    def test_preserve_different_phases_and_keep_other_products_in_original_titles(self):
        rows = [ref("wechat/A", "https://example.org/a", "Lab4-Max 预览版首发上线"),
                ref("wechat/B", "https://example.org/b", "Lab4-Max 预览版上线，Tool 1.0 Preview 发布"),
                ref("wechat/A", "https://example.org/c", "Lab4-Max 正式上线"),
                ref("wechat/B", "https://example.org/d", "Lab4-Max首发上线"),
                ref("wechat/C", "https://example.org/e", "Tool 1.0 Preview 发布")]
        groups = self.releases(*rows)
        self.assertEqual(sorted(len(e.sources) for e in groups), [1, 2, 2])
        self.assertEqual({e.key[2] for e in groups if e.key[0] == "release"}, {"preview", "launch"})
        self.assertTrue(any(rows[1] in e.sources for e in groups))

    def test_two_accounts_same_beijing_day_and_never_two_from_one_account(self):
        a = ref("wechat/A", "https://example.org/1", "VideoLab全新发布", published="2026-02-02T01:00:00+08:00")
        b = ref("wechat/B", "https://example.org/2", "发布视频模型 VideoLab", published="2026-02-02T17:00:00+08:00")
        event, = self.releases(a, b)
        self.assertEqual(event.key[-1], "2026-02-02")
        c = ref("wechat/A", "https://example.org/3", "VideoLab全新发布", published=a.item.published)
        self.assertEqual(len(self.releases(a, b, c)), 3)
        d = ref("wechat/C", "https://example.org/4", "VideoLab全新发布", published="2026-02-01T22:00:00+08:00")
        self.assertEqual(len(self.releases(a, d)), 2)

    def test_release_heuristics_cannot_replace_redirect_checks_or_shared_official_intro(self):
        headline = "Introducing Model 4"
        for first, second in (("google-innovation", "deepmind-news"), ("openai-news", "openai-community")):
            a = ref("official/" + first, "https://example.org/1", headline)
            b = ref("official/" + second, "https://example.org/2", headline)
            c = ref("wechat/News", "https://example.org/3", "Model 4 发布")
            self.assertEqual(len(self.releases(a, b, c)), 3)
