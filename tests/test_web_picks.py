"""Exercise the digest separately from the permanent event grouping."""
from copy import deepcopy
from types import SimpleNamespace
from unittest import TestCase

from lxml import html

from my_ai_news import web_digest, web_overview


def example(*titles, size=12):
    rows, told, entries = [], {}, {}
    for n in range(size):
        key = f"event:{n}"
        title = titles[n] if n < len(titles) else f"独立进展 {n}"
        rows.append(dict(id=key, title=title, summary="", places=["新闻"], channel="news", weight=size - n,
                         pending=True, count=1, top=False, nested=False, root="", relation=""))
        card = SimpleNamespace(id=str(n), original=title, title=title, role="转述", channel="news",
                               origin="来源", url=f"https://example.org/news/{n}")
        told[key] = SimpleNamespace(story=SimpleNamespace(cards=[card]))
        entries[str(n)] = SimpleNamespace(info=dict(more=False))
    library = SimpleNamespace(_events=lambda params: {"rows": rows}, told=told, entries=entries, selected_at={}, reassigned=set())
    return library, rows


def pick(library):
    return web_overview._picks(library, "2026-12-26")["digest"]


class PickTests(TestCase):
    def test_followup_uses_own_score_and_never_rewrites_the_root(self):
        lib, rows = example("计划发布", "监管机构回应", "另一项进展", size=3)
        rows[0].update(weight=1, pending=False)
        rows[1].update(nested=True, relation="后续", pending=False, root="event:0", weight=5)
        rows[2].update(weight=6)
        self.assertEqual([r["id"] for r in pick(lib)], ["event:2", "event:0"])
        rows[1].update(count=2)
        saved = deepcopy(rows)
        self.assertEqual([r["id"] for r in pick(lib)], ["event:2", "event:1"])
        self.assertEqual(rows, saved)
        rows[1].update(count=1, top=True, weight=8)
        self.assertEqual(pick(lib)[0]["id"], "event:1")
        rows[1].update(relation="评论")
        self.assertEqual(pick(lib)[0]["id"], "event:2")

    def test_three_links_share_a_slot_but_have_separate_sources(self):
        lib, rows = example("North Mail 邮件迁移功能上线", "North Mail 迁移后可用空间调整",
                            "North Mail 邮件迁移完成情况公布")
        for i in (0, 2):
            lib.told[rows[i]["id"]].story.cards[0].original = "North Mail migration"
        rows[1]["summary"] = "新版本迁移后可用空间增加至 80 GB"
        rows[2]["summary"] = "迁移后可用空间为 80 GB"
        saved = deepcopy(rows)
        picks = pick(lib)
        self.assertEqual(rows, saved)
        self.assertEqual([r["id"] for r in picks], [rows[i]["id"] for i in [0, *range(3, 12)]])
        self.assertEqual([r["id"] for r in picks[0]["also"]], ["event:1", "event:2"])
        picks[0]["also"][0]["title"] = "<script>untrusted</script>"
        doc = html.fromstring(web_digest.render(lib, "2026-12-26", picks))
        self.assertFalse(doc.xpath("//script"))
        self.assertEqual(len(doc.xpath("//article")), 10)
        self.assertEqual(len(doc.xpath("//article[1]//footer//a")), 3)
        self.assertIn("<script>untrusted</script>", doc.text_content())

    def test_no_replacement_with_thin_or_same_subject_material(self):
        lib, rows = example("Blue Radio 广播协议更新", "Blue Radio 广播协议发布",
                            *[f"另一个选题 {i}" for i in range(8)], "Blue Radio 调整用量")
        for i in (0, 1):
            lib.told[rows[i]["id"]].story.cards[0].original = "Blue Radio protocol"
        lib.entries["11"].info["more"] = True
        self.assertEqual(pick(lib), rows[:10])
        rows[10]["title"] = "新消息"
        lib.entries["10"].info["more"] = True
        self.assertEqual(pick(lib), rows[:10])
        lib.entries["11"].info["more"] = False
        self.assertEqual(pick(lib)[-1]["id"], "event:11")

    def test_shared_vendor_boilerplate_and_year_do_not_link_independent_updates(self):
        lib, rows = example("发帖人称 River Studio 2026 年发布桌面版",
                            "发帖人称 River Studio 2026 年发布新模型",
                            "发帖人称 River Studio 2026 年更新定价")
        self.assertEqual(pick(lib), rows[:10])

    def test_a_number_requires_corresponding_detail_and_at_least_one_pending_report(self):
        lib, rows = example("东部港口仓库停运波及 42 家物流公司", "42 家物流公司受东部港口停运影响",
                            "西部机场有 42 个航班停运")
        rows[1]["pending"] = False
        self.assertEqual([x["id"] for x in pick(lib)[0]["also"]], ["event:1"])
        rows[0]["pending"] = False
        self.assertEqual(pick(lib), rows[:10])

    def test_linking_is_not_transitive_and_a_short_issue_stays_intact(self):
        lib, rows = example("East Hub 上线语音助手", "East Hub 上线语音助手，West Map 新增地图导航",
                            "West Map 新增地图导航")
        for i, original in enumerate(("East Hub assistant", "Assistant and navigation", "West Map navigation")):
            lib.told[rows[i]["id"]].story.cards[0].original = original
        picks = pick(lib)
        self.assertEqual([r["id"] for r in picks[0]["also"]], ["event:1"])
        self.assertEqual(picks[1]["id"], "event:2")
        del rows[10:]
        self.assertEqual(pick(lib), rows)


def development(lib, row, parent="event:prior", *, count=3, previous="2026-12-25"):
    row.update(relation="后续", pending=False, parent=parent, root=parent, count=count, collected_day="2026-12-26")
    original = lib.told[row["id"]].story.cards[0]
    cards = []
    for i in range(count):
        source = deepcopy(original)
        source.feed = f"news/site{i}"
        source.id = f"{original.id}-{i}"
        lib.entries[source.id] = SimpleNamespace(info=dict(more=False))
        cards.append(source)
    lib.told[row["id"]].story.cards = cards
    if parent not in lib.told:
        info = dict(id=parent, title="原始 <消息>", collected_day=previous, count=2)
        lib.told[parent] = SimpleNamespace(info=info, story=SimpleNamespace(cards=[original]))
    return cards


class DevelopmentTests(TestCase):
    def test_one_previous_story_can_move_up_without_losing_links_or_sources(self):
        for index in (3, 4, 5, 7, 11):
            lib, rows = example(size=12)
            development(lib, rows[index])
            rows[2 if index == 4 else 4]["top"] = True
            saved = deepcopy(rows)
            picks = pick(lib)
            self.assertEqual([row["id"] for row in picks[:3]], ["event:0", "event:1", f"event:{index}"])
            self.assertTrue(picks[3]["top"])
            self.assertEqual(len({row["id"] for row in picks}), 10)
            self.assertEqual(picks[2]["earlier"], dict(id="event:prior", title="原始 <消息>", collected_day="2026-12-25"))
            self.assertEqual(rows, saved)
        development(lib, rows[6], "event:another")
        self.assertEqual(pick(lib)[2]["id"], "event:6")
        self.assertNotIn("event:11", [row["id"] for row in pick(lib)])
        development(lib, rows[1], "event:third")
        self.assertEqual([p["id"] for p in pick(lib)], [r["id"] for r in rows[:10]])

    def test_independent_sources_and_a_covered_earlier_parent_are_required(self):
        lib, rows = example()
        cards = development(lib, rows[6])
        def stable():
            self.assertEqual(pick(lib)[2]["id"], "event:2")
        lib.entries[cards[-1].id].info["more"] = True
        stable()
        lib.entries[cards[-1].id].info["more"] = False
        cards[-1].feed = cards[0].feed
        stable()
        cards[-1].feed = "news/site2"
        cards[-1].channel = "hn"
        stable()
        cards[-1].channel = "news"
        for field, change in (("relation", "评测"), ("pending", True), ("parent", "event:gone")):
            old = rows[6][field]
            rows[6][field] = change
            stable()
            self.assertNotIn("earlier", pick(lib)[6])
            rows[6][field] = old
        parent = lib.told["event:prior"].info
        parent["count"] = 1
        stable()
        parent.update(count=2, collected_day="2026-12-26")
        stable()
        self.assertNotIn("earlier", pick(lib)[6])
        parent["collected_day"] = "2026-12-25"
        rows[0]["root"] = "event:prior"
        stable()

    def test_related_developments_keep_their_own_summary_and_link(self):
        lib, rows = example("公告调整收费", "监管局公开调查进度")
        development(lib, rows[0])
        development(lib, rows[1])
        rows[1]["summary"] = "<script>不是主报道的摘要</script>"
        saved = deepcopy(rows)
        picks = pick(lib)
        self.assertEqual([p["id"] for p in picks], [r["id"] for r in rows[:11] if r is not rows[1]])
        self.assertEqual(picks[0]["also"], [dict(id="event:1", title=rows[1]["title"], related=True,
                                                  summary=rows[1]["summary"])])
        self.assertEqual(picks[0]["summary"], "")
        self.assertEqual(rows, saved)
        doc = html.fromstring(web_digest.render(lib, "2026-12-26", picks))
        self.assertFalse(doc.xpath("//script"))
        self.assertIn("相关进展", doc.text_content())
        self.assertIn("前情 2026-12-25", doc.text_content())
        self.assertIn("<消息>", doc.text_content())
        self.assertIn(rows[1]["summary"], doc.text_content())
        self.assertTrue(doc.xpath("//article[1]//a[@href='https://example.org/news/1']"))
        rows[1]["relation"] = "评测"
        self.assertNotIn("also", pick(lib)[0])
        rows[1].update(parent="event:other", relation="后续")
        self.assertNotIn("also", pick(lib)[0])
        rows[1].update(parent="event:prior")
        for i in (10, 11):
            lib.entries[str(i)].info["more"] = True
        self.assertNotIn("also", pick(lib)[0])

    def test_recent_does_not_date_a_revised_story_from_the_old_news_judgment(self):
        from datetime import datetime, timedelta
        lib, rows = example(size=1)
        earlier, later = development(lib, rows[0], count=2)
        some_day = datetime.fromisoformat("2026-12-26T03:00:00+00:00")
        lib.selected_at = {earlier.id: some_day - timedelta(days=1), later.id: some_day}
        lib.reassigned = {earlier.id}
        latest, = web_overview._picks(lib, "2026-12-26")["recent"]
        self.assertEqual(latest["selected_at"], some_day.isoformat())

    def test_shared_slot_allows_a_different_subject_without_suppressing_the_related_tool(self):
        lib, rows = example()
        development(lib, rows[0])
        development(lib, rows[1])
        rows[5].update(relation="衍生", root="event:prior", parent="event:prior", channel="github", pending=False)
        rows[6].update(top=True)
        result = web_overview._picks(lib, "2026-12-26")
        self.assertEqual([row["id"] for row in result["digest"][4:6]], ["event:6", "event:5"])
        self.assertEqual(result["tools"][0]["id"], "event:5")
        lib.entries["6"].info["more"] = True
        self.assertEqual(pick(lib)[4]["id"], "event:5")
        lib.entries["6"].info["more"] = False
        rows[5]["top"] = True
        self.assertEqual(pick(lib)[4]["id"], "event:5")
