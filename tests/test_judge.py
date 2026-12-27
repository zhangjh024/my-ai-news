from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from my_ai_news import judge, news_text
from my_ai_news.__main__ import main
from my_ai_news.events import Evidence
from my_ai_news.gather import _SCHEMA, Signal
from my_ai_news.http import CollectionError
from my_ai_news.state import database, read_database

NOW = datetime(2026, 3, 9, 8, 0, tzinfo=timezone.utc)
SEEN = "2026-03-09T07:00:00+00:00"
POST = "https://acme.example/blog/model-x"
BODY = "Acme 今天发布 Model X，上下文 100 万。\n详情见 https://acme.example/docs/model-x 。"


def entry(uid, title, url=POST, published="2026-03-08T10:00:00+00:00", summary="", via="", **metrics):
    return dict(uid=uid, title=title, url=url, published=published, summary=summary, via=via, metrics=metrics)


ROWS = [
    ("hn", entry("1", "Acme releases Model X", via="https://news.ycombinator.com/item?id=1", points=120, comments=30)),
    ("hn", entry("2", "Why my sourdough failed", url="https://bread.example/fail", points=900, comments=5)),
    ("wechat/测试号", entry("w1", "Acme 发布 Model X", url="https://mp.weixin.qq.com/s?mid=1", summary="上下文 100 万",
                         name="测试号")),
    ("v2ex", entry("3", "自建中转站限时优惠", url="https://www.v2ex.com/t/3", node="promotions", comments=0)),
    ("v2ex", entry("4", "Acme 招聘算法工程师", url="https://www.v2ex.com/t/4", node="jobs", comments=0)),
    ("github-search", entry("id:5", "bot/farmed", url="https://github.com/bot/farmed", published="",
                            summary="script", observed=SEEN, repo="bot/farmed", repo_id=5, stars=110, rank=9,
                            batch=dict(size=7, stars=[108, 112], forks=[0, 1]))),
    ("github-search", entry("id:6", "acme/agent-kit", url="https://github.com/acme/agent-kit", published="",
                            summary="A toolkit for building coding agents", observed=SEEN, repo="acme/agent-kit",
                            repo_id=6, stars=900, rank=2)),
    ("skills", entry("acme/skills/review", "review", url="https://www.skills.sh/acme/skills/review", published="",
                     rank=1, origin="acme/skills", installs=10)),
]


def result(ident, label="V", **changes):
    row = dict(id=ident, label=label, role="一手" if label in ("V", "L") else "", subjects=[],
               what="发生了一件事" if label in ("V", "L") else "", facts=[], points_to=[], need_more=label == "?",
               reason="测试理由")
    row.update(changes)
    return row


class JudgeTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.doc = self.root / "processing.md"
        self.doc.write_text("# 标准\n\n> 标准版本：1\n", encoding="utf-8")
        self.enterContext(patch.object(judge, "DOC", self.doc))
        with database(self.root) as db:
            db.executescript(_SCHEMA)
            with db:
                db.execute("INSERT INTO channel_runs (feed, observed, status, accepted, note, stopped_host) "
                           "VALUES ('all', ?, 'ok', 0, '', '')", (SEEN,))
                db.executemany("INSERT INTO channel_entries VALUES (?, ?, ?, 1, 1)",
                               ((feed, item["uid"], json.dumps(item, ensure_ascii=False)) for feed, item in ROWS))
                db.execute("INSERT INTO channel_bodies VALUES ('wechat/测试号', 'w1', ?, 1)", (BODY,))

    def export(self, name="out.jsonl", **options):
        # WeChat has its own command and is only exported when named, as a person would to correct one.
        options.setdefault("channels", ["hn", "wechat", "v2ex", "github", "news"])
        out = self.root / name
        with read_database(self.root) as raw, judge.screened(self.root) as sdb:
            text = judge.export(raw, sdb, [], out, now=NOW, **options)
        lines = out.read_text(encoding="utf-8").splitlines() if out.exists() else []
        rows = [json.loads(line) for line in lines]
        return text, (rows[0] if rows else None), {r["title"]: r for r in rows[1:]}

    def answer(self, head, rows, name="in.jsonl", **header):
        first = dict(type="judgments", export=head["export"], judge="测试读者", source="model",
                     judged_at="2026-03-09T07:59:00+00:00", standard=head["standard"])
        first.update(header)
        path = self.root / name
        path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in (first, *rows)), encoding="utf-8")
        with judge.screened(self.root) as sdb:
            return judge.import_file(sdb, path, now=NOW)

    def stored(self, where="1"):
        with judge.screened(self.root) as sdb:
            return [dict(r) for r in sdb.execute(f"SELECT * FROM judgments WHERE {where} ORDER BY id")]

    def judge_all(self):
        text, head, items = self.export()
        labels = {"Acme releases Model X": "V", "Why my sourdough failed": "O", "Acme 发布 Model X": "V",
                  "acme/agent-kit": "V"}
        report, refused = self.answer(head, [result(items[t]["id"], label) for t, label in labels.items()])
        self.assertFalse(refused, report)
        return head, items

    def test_export_hands_over_what_each_channel_has_and_leaves_boards_out(self):
        text, head, items = self.export()
        self.assertEqual((head["type"], head["export"], head["standard"], head["items"]), ("export", 1, "1", 4))
        self.assertEqual(set(items), {"Acme releases Model X", "Why my sourdough failed", "Acme 发布 Model X",
                                      "acme/agent-kit"})
        post, article, repo = items["Acme releases Model X"], items["Acme 发布 Model X"], items["acme/agent-kit"]
        self.assertEqual((post["level"], post["material"], post["discussion"], post["heat"]),
                         ("标题", "", "https://news.ycombinator.com/item?id=1", {"points": 120, "comments": 30}))
        self.assertEqual((article["level"], article["material"], article["links"]),
                         ("全文", BODY, ["https://acme.example/docs/model-x"]))
        self.assertEqual((repo["level"], repo["material"], repo["date_basis"]),
                         ("导语", "A toolkit for building coding agents", "观察"))
        self.assertNotIn("id:6", json.dumps(items))  # Only the short code is handed out.
        self.assertIn("已有判断 0 条，规则预筛 3 条，待判断 4 条，本次导出 4 条", text)

    def test_scoped_reviews_read_only_the_requested_feeds_in_the_original_order(self):
        with database(self.root) as db, db:
            copy = dict(ROWS[5][1], uid="id:7", metrics=dict(ROWS[5][1]["metrics"], repo_id=7))
            db.execute("INSERT INTO channel_entries VALUES ('trending','id:7',?,1,1)", (json.dumps(copy),))
            db.execute("INSERT INTO channel_entries VALUES ('forum/test','bad','not JSON',1,1)")
        with read_database(self.root) as raw:
            scope = (raw, [], "2026-03-03", "2026-03-09")
            repos = list(judge.materials(*scope, {"github"}))
            self.assertEqual([(m.feed, m.uid) for m in repos],
                             [("github-search", "id:5"), ("github-search", "id:6"), ("trending", "id:7")])
            self.assertEqual([m.uid for m in judge.materials(*scope, {"wechat"})], ["w1"])
            self.assertEqual(list(judge.materials(*scope, {"not-collected"})), [])
            self.assertEqual([m.uid for m in judge.materials(*scope, skip={"github", "wechat", "v2ex", "forum"})],
                             ["1", "2"])

    def test_obvious_promotions_and_farmed_repositories_are_recorded_without_a_reader(self):
        self.export()
        rules = {r["title"]: r for r in self.stored("source='rule'")}
        self.assertEqual({t: (r["label"], r["need_more"]) for t, r in rules.items()},
                         {"自建中转站限时优惠": ("M", 0), "Acme 招聘算法工程师": ("E", 0), "bot/farmed": ("?", 0)})
        self.assertIn("同批 7 个", rules["bot/farmed"]["reason"])
        with read_database(self.root) as raw, judge.screened(self.root, create=False) as db:
            self.assertIn("规则标记疑似刷量 1 条", judge.status(raw, db, [], now=NOW, channels=["github"]))
            self.assertNotIn("规则标记疑似刷量", judge.status(raw, db, [], now=NOW, channels=["hn"]))
        self.assertIn("中转站", rules["自建中转站限时优惠"]["reason"])

    def test_long_bodies_are_cut_except_wechat_and_a_small_batch_is_a_stable_sample(self):
        with database(self.root) as db, db:
            db.execute("UPDATE channel_bodies SET body=?", ("字" * 5000,))
            db.executescript(news_text.SCHEMA)
            db.execute("INSERT INTO news_articles(key,site,url,first_seen,read_at,via,level,title,body) "
                       "VALUES('a','bbc',?,?,?,'feed','全文','长报道',?)", (POST, SEEN, SEEN, "报" * 5000))
        _, _, items = self.export(per_channel=1)
        self.assertEqual(sorted(i["channel"] for i in items.values()), ["github", "hn", "news", "wechat"])
        cut = items["长报道"]
        self.assertEqual((len(cut["material"]), cut["truncated"]), (judge.LIMIT, True))
        # A WeChat article is read whole, so its digest covers every character.
        article = items["Acme 发布 Model X"]
        self.assertEqual((article["material"], article["level"]), ("字" * 5000, "全文"))
        self.assertNotIn("truncated", article)
        _, _, again = self.export("second.jsonl", per_channel=1)
        self.assertEqual(set(again), set(items))

    def test_wechat_is_left_to_its_own_command_unless_named(self):
        with read_database(self.root) as raw, judge.screened(self.root) as sdb:
            text = judge.export(raw, sdb, [], self.root / "all.jsonl", now=NOW)
        rows = [json.loads(line) for line in (self.root / "all.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertNotIn("wechat", {r.get("channel") for r in rows})
        self.assertIn("待判断 3 条，本次导出 3 条", text)
        self.assertIn("公众号不在这里导出，请用 ./news wechat-review", text)
        _, _, items = self.export("named.jsonl", channels=["wechat"])
        self.assertEqual(list(items), ["Acme 发布 Model X"])
        # The digest follows the whole article, including text far past the excerpt other channels get.
        with database(self.root) as db, db:
            db.execute("UPDATE channel_bodies SET body=?", ("字" * 5000 + "甲",))
        with read_database(self.root) as raw:
            first, = judge.materials(raw, [], "2026-03-03", "2026-03-09", ["wechat"])
        with database(self.root) as db, db:
            db.execute("UPDATE channel_bodies SET body=?", ("字" * 5000 + "乙",))
        with read_database(self.root) as raw:
            second, = judge.materials(raw, [], "2026-03-03", "2026-03-09", ["wechat"])
            self.assertEqual(list(judge.materials(raw, [], "2026-03-03", "2026-03-09", skip=["wechat", "hn"],
                                                  also=[first.id]))[0].channel, "v2ex")
            late, = judge.materials(raw, [], "2026-03-09", "2026-03-09", ["wechat"], also=[first.id])
        self.assertNotEqual(first.digest, second.digest)
        self.assertEqual((second.text[-1], second.truncated, late.id), ("乙", False, first.id))

    def test_skipped_items_are_kept_and_nothing_is_judged_twice(self):
        self.judge_all()
        skipped, = self.stored("label='O'")
        self.assertEqual((skipped["title"], skipped["reason"], skipped["judge"], skipped["standard"]),
                         ("Why my sourdough failed", "测试理由", "测试读者", "1"))
        text, head, _ = self.export("second.jsonl")
        self.assertIsNone(head)
        self.assertIn("已有判断 7 条，规则预筛 0 条，待判断 0 条", text)
        self.assertFalse((self.root / "second.jsonl").exists())
        with read_database(self.root) as raw, judge.screened(self.root) as sdb:
            table = judge.status(raw, sdb, [], now=NOW)
            listed = judge.show(raw, sdb, [], now=NOW, labels=["O"])
        self.assertIn("hn | 2 | 2 | 0 | 0 | 1 | 0 | 0 | 0 | 0 | 1 | 0 | 0", table)
        self.assertIn("合计 | 7 | 7 | 0 | 0 |", table)
        self.assertIn("[O] Why my sourdough failed", listed)
        self.assertIn("理由：测试理由（测试读者）", listed)

    def test_changed_material_is_read_again_and_the_old_judgment_stays(self):
        self.judge_all()
        with database(self.root) as db, db:
            db.execute("UPDATE channel_bodies SET body=?", (BODY + "\n更正：上下文是 200 万。",))
        with read_database(self.root) as raw, judge.screened(self.root) as sdb:
            self.assertIn("wechat | 1 | 0 | 1 | 0 |", judge.status(raw, sdb, [], now=NOW))
        _, head, items = self.export("second.jsonl")
        self.assertEqual(list(items), ["Acme 发布 Model X"])
        self.answer(head, [result(items["Acme 发布 Model X"]["id"], "L")], "second-in.jsonl")
        rows = self.stored("feed='wechat/测试号'")
        self.assertEqual([r["label"] for r in rows], ["V", "L"])
        self.assertNotEqual(rows[0]["material"], rows[1]["material"])
        with read_database(self.root) as raw, judge.screened(self.root) as sdb:
            self.assertIn("[L] Acme 发布 Model X", judge.show(raw, sdb, [], now=NOW, channels=["wechat"]))

    def test_points_and_comments_do_not_make_a_post_new(self):
        self.judge_all()
        with database(self.root) as db, db:
            hot = entry("1", "Acme releases Model X", via="https://news.ycombinator.com/item?id=1", points=999,
                        comments=400)
            db.execute("UPDATE channel_entries SET item=? WHERE feed='hn' AND uid='1'", (json.dumps(hot),))
        self.assertIn("没有要导出的条目", self.export("second.jsonl")[0])

    def test_a_new_standard_version_hands_everything_out_again(self):
        self.judge_all()
        self.doc.write_text("> 标准版本：2\n", encoding="utf-8")
        text, head, items = self.export("second.jsonl")
        self.assertEqual((head["standard"], len(items)), ("2", 4))
        self.assertEqual(len(self.stored("source='rule'")), 6)
        self.assertEqual(len(self.stored("standard='1'")), 7)

    def test_standard_3_reopens_only_news_and_keeps_other_channels_at_2(self):
        self.doc.write_text("> 标准版本：2\n", encoding="utf-8")
        title = "Global funds look to India for growth beyond AI"
        with database(self.root) as db, db:
            db.executescript(news_text.SCHEMA)
            db.execute("INSERT INTO news_articles(key,site,url,first_seen,read_at,via,level,title) "
                       "VALUES('a','bloomberg',?,?,?,'feed','只有标题',?)", (POST, SEEN, SEEN, title))
        _, head, items = self.export()
        self.answer(head, [result(item["id"], "O") for item in items.values()])

        self.doc.write_text("> 标准版本：3\n", encoding="utf-8")
        _, head, pending = self.export("news.jsonl")
        self.assertEqual((head["standard"], list(pending)), ("3", [title]))
        self.assertEqual(len(self.stored("source='rule'")), 3)
        self.answer(head, [result(pending[title]["id"], "V", need_more=True)], "news-in.jsonl")
        self.assertIsNone(self.export("again.jsonl")[1])
        self.assertEqual([r["label"] for r in self.stored("channel='news'")], ["O", "V"])

    def test_a_correction_by_a_person_outranks_the_reader_and_survives_changes(self):
        head, items = self.judge_all()
        ident = items["Acme 发布 Model X"]["id"]
        self.answer(head, [result(ident, "M", reason="其实是软文")], "fix.jsonl", source="human", judge="用户")
        with database(self.root) as db, db:
            db.execute("UPDATE channel_bodies SET body='全文换了'")
        self.doc.write_text("> 标准版本：2\n", encoding="utf-8")
        _, _, items = self.export("second.jsonl")
        self.assertNotIn("Acme 发布 Model X", items)
        with read_database(self.root) as raw, judge.screened(self.root) as sdb:
            listed = judge.show(raw, sdb, [], now=NOW, channels=["wechat"])
        self.assertIn("[M] Acme 发布 Model X", listed)
        self.assertIn("判断后素材变了", listed)
        self.assertIn("其实是软文（用户）", listed)

    def test_rows_that_cannot_be_checked_are_refused_one_by_one(self):
        _, head, items = self.export()
        post, article, repo = (items[t]["id"] for t in ("Acme releases Model X", "Acme 发布 Model X",
                                                       "acme/agent-kit"))
        bad = [
            result("0" * 12),
            result(post, "X"),
            result(post, "V", role=""),
            result(post, "?", need_more=False),
            result(post, "V", what=""),
            result(post, "V", subjects=["Globex"]),
            result(article, "V", facts=[{"fact": "上下文 300 万", "quote": "上下文 300 万"}]),
            result(article, "V", points_to=["https://evil.example/"]),
            dict(result(repo), extra=1),
            "not an object",
        ]
        good = [
            result(article, "V", subjects=["Acme", "Model X", "测试号"],
                   facts=[{"fact": "上下文 100 万", "quote": "今天发布 Model X，上下文 100 万"}],
                   points_to=["https://acme.example/docs/model-x", "https://mp.weixin.qq.com/s?mid=1"]),
            result(repo, "V", subjects=["acme/agent-kit"]),
            result(repo, "O"),
        ]
        report, refused = self.answer(head, bad + good)
        self.assertTrue(refused)
        for reason in ("编号不是这次导出的", "标签不在七类里", "角色不在约定范围内", "看不出的条目没有标 need_more",
                       "没有写", "主体“Globex”不在素材里", "原句在素材里找不到", "链接不在素材里", "字段和约定不符",
                       "编号重复"):
            self.assertIn(reason, report)
        self.assertIn("收下 2 条，拒收 11 条，还有 2 条没有判断", report)
        kept = {r["title"]: r for r in self.stored("source='model'")}
        self.assertEqual(set(kept), {"Acme 发布 Model X", "acme/agent-kit"})
        self.assertEqual(json.loads(kept["Acme 发布 Model X"]["facts"])[0]["fact"], "上下文 100 万")
        self.assertEqual(kept["acme/agent-kit"]["label"], "V")

    def test_typography_does_not_decide_whether_a_quote_was_read(self):
        with database(self.root) as db, db:
            db.execute("UPDATE channel_bodies SET body=?", ("We’re introducing GPT‑6 Astra — “our best”  model.",))
        _, head, items = self.export()
        row = result(items["Acme 发布 Model X"]["id"], subjects=["GPT-6 Astra"],
                     facts=[{"fact": "称是最好的模型", "quote": 'introducing GPT-6 Astra - "our best" model'}])
        report, refused = self.answer(head, [row])
        self.assertFalse(refused, report)

    def test_a_result_file_can_also_carry_a_chinese_title_and_its_evidence(self):
        _, head, items = self.export()
        post, article, repo = (items[t]["id"] for t in ("Acme releases Model X", "Acme 发布 Model X",
                                                       "acme/agent-kit"))
        report, refused = self.answer(head, [
            result(post, title_zh="Acme 发布新模型", quote="releases Model X"),
            result(article, title_zh="Acme 发布新模型", quote="别的条目里的话"),
            result(repo, title_zh="Agent kit"),
            result(repo),
        ])
        self.assertTrue(refused)
        for reason in ("收下 2 条，拒收 2 条", "依据在素材里找不到", "title_zh 应为一行中文"):
            self.assertIn(reason, report)
        self.assertIn("1 行、9 字、不含汉字", report)
        with read_database(self.root) as raw, judge.screened(self.root) as sdb:
            listed = json.loads(judge.show(raw, sdb, [], now=NOW, labels=["V"], as_json=True))["items"]
        self.assertEqual({r["title"]: r["title_zh"] for r in listed},
                         {"Acme releases Model X": "Acme 发布新模型", "acme/agent-kit": ""})

    def test_a_file_that_cannot_be_tied_to_its_export_is_refused_whole(self):
        _, head, items = self.export()
        row = result(items["acme/agent-kit"]["id"])
        for name, header in (("标准版本", dict(standard="9")), ("导出编号不存在", dict(export=99)),
                             ("source 只能是", dict(source="robot")), ("judge 为空", dict(judge=" ")),
                             ("时间缺少时区", dict(judged_at="2026-03-09T07:00:00")),
                             ("判断时间在未来", dict(judged_at="2026-03-10T07:00:00+00:00"))):
            with self.assertRaisesRegex(CollectionError, name):
                self.answer(head, [row], **header)
        (self.root / "out.jsonl").write_text((self.root / "out.jsonl").read_text(encoding="utf-8")
                                             .replace("A toolkit", "A changed toolkit"), encoding="utf-8")
        with self.assertRaisesRegex(CollectionError, "和导出时不一样"):
            self.answer(head, [row])
        self.assertEqual(self.stored("source<>'rule'"), [])

    def test_undated_pages_from_a_first_collection_are_left_unread(self):
        with database(self.root) as db, db:
            db.execute("INSERT INTO runs (source, observed, status) VALUES ('acme-news', ?, 'baseline')", (SEEN,))

        def refs(*_, **kwargs):
            for uid, published, seen in (("old", "", SEEN), ("dated", "2026-03-08", SEEN),
                                         ("later", "", "2026-03-09T07:30:00+00:00")):
                yield Evidence("official/acme-news", "Acme · News",
                               Signal(uid, uid, f"https://acme.example/{uid}", published, "导语"), seen, seen)

        with patch.object(judge, "observations", refs), read_database(self.root) as raw:
            found = list(judge.materials(raw, [], "2026-03-03", "2026-03-09"))
        self.assertEqual([(m.uid, m.level, m.basis) for m in found],
                         [("dated", "导语", "发表"), ("later", "导语", "首次发现")])

    def test_a_derived_model_is_left_to_its_base_model(self):
        with database(self.root) as db, db:
            for uid, group in (("acme/model-x", "acme/model-x"), ("fan/Model-X-GGUF", "acme/model-x")):
                row = entry(uid, uid, url=f"https://huggingface.co/{uid}", published="", rank=1, group=group,
                            relation="量化版")
                db.execute("INSERT INTO channel_entries VALUES ('models', ?, ?, 1, 1)", (uid, json.dumps(row)))
        _, _, items = self.export(channels=["models"])
        self.assertEqual([(t, i["level"]) for t, i in items.items()], [("acme/model-x", "结构化")])

    def test_commands_read_the_collection_and_write_only_the_screened_file(self):
        out, err = StringIO(), StringIO()
        target = self.root / "cli.jsonl"
        with patch("sys.argv", ["news", "judge", "export", "--data-dir", str(self.root), "--since", "2026-03-01",
                                "--channel", "hn", "--output", str(target)]), redirect_stdout(out):
            self.assertEqual(main(), 0)
        self.assertIn("本次导出 2 条", out.getvalue())
        head = json.loads(target.read_text(encoding="utf-8").splitlines()[0])
        ident = json.loads(target.read_text(encoding="utf-8").splitlines()[1])["id"]
        answers = self.root / "cli-in.jsonl"
        first = dict(type="judgments", export=head["export"], judge="命令行", source="model",
                     judged_at="2026-03-09T07:59:00+00:00", standard="1")
        answers.write_text(json.dumps(first) + "\n" + json.dumps(result(ident, "X")) + "\n", encoding="utf-8")
        with patch("sys.argv", ["news", "judge", "import", "--data-dir", str(self.root), str(answers)]), \
                redirect_stdout(out):
            self.assertEqual(main(), 1)
        self.assertIn("标签不在七类里", out.getvalue())
        with patch("sys.argv", ["news", "judge", "status", "--data-dir", str(self.root), "--since", "2026-03-01"]), \
                redirect_stdout(out):
            self.assertEqual(main(), 0)
        self.assertIn("hn | 2 | 0 | 0 | 2 |", out.getvalue())
        with patch("sys.argv", ["news", "judge", "export", "--data-dir", str(self.root), "--output", str(target)]), \
                redirect_stderr(err):
            self.assertEqual(main(), 1)
        self.assertIn("已存在", err.getvalue())
