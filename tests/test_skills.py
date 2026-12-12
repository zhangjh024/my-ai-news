import json
from unittest import TestCase
from unittest.mock import Mock

from my_ai_news.http import CollectionError, Restricted
from my_ai_news.skills import check

URL = "https://www.skills.sh/trending"


def listing(**edit):
    def skill(source, slug, count):
        return {"source": source, "name": slug, "skillId": slug, "installs": count}

    items = [skill("owner/tools", "agent", 1340), skill("owner/tools", "hidden", 1339),
             skill("site.example", "agent", 230), skill("other/tools", "agent", 99)]
    items[1].update(edit)
    payload = json.dumps([1, json.dumps({"initialSkills": items})])
    return f"""<link rel="canonical" href="{URL}">
        <script>self.__next_f.push({payload})</script>
        <main><div>
        <div><a href="/owner/tools/agent"><div>1</div><div><h3>agent</h3>
        <p>owner/tools</p></div><div>1.3K</div></a></div>
        <div><div role="button"><span>+<!-- -->1 more from</span>
        <span>owner/tools</span></div></div>
        <div><a href="/site/site.example/agent"><div>3</div><div><h3>agent</h3>
        <p>site.example</p></div><div>230</div></a></div>
        </div></main>""".encode()


class SkillsTests(TestCase):
    def test_visible_folded_and_list_only_entries(self):
        client = Mock()
        client.get.return_value = listing()
        result = check(client)
        client.get.assert_called_once_with(URL)
        self.assertIn("初始网页显示 2 项，折叠 1 项，其余 1 项", result)
        self.assertIn("1 个名称重复", result)
        self.assertIn("https://www.skills.sh/owner/tools/agent", result)
        self.assertIn("| 2 | hidden | 仓库 · owner/tools | 1339 | 折叠 |", result)
        self.assertIn("网站 · site.example | 230 | 卡片", result)
        self.assertIn("| 4 | agent | 仓库 · other/tools | 99 | 仅列表 |", result)
        self.assertNotIn("/other/tools", result)

    def test_name_filter_keeps_different_origins(self):
        client = Mock()
        client.get.return_value = listing()
        result = check(client, "AGENT")
        self.assertNotIn("hidden", result)
        self.assertEqual(result.count("| 仓库 · "), 2)
        self.assertIn("网站 · site.example", result)
        self.assertIn("不能据此判断是否下榜", check(client, "unknown"))

    def test_mismatches_are_not_a_result(self):
        client = Mock()
        for data in [listing(installs=True), listing(installs=2000), listing(source="another/owner"),
                     listing(skillId="agent"), listing(change=1), listing(skillId="../bad"), b"<main/>"]:
            with self.subTest(data=data[:100]):
                client.get.return_value = data
                with self.assertRaises(CollectionError):
                    check(client)
        for src, dst in [(b'/trending', b'/hot'), (b'>3</div>', b'>2</div>'),
                         (b'1 more from', b'2 more from'), (b"1.3K", b"1.2K"),
                         (b'/site/site.example', b'/made/up'), (b'<p>owner', b'<p>other'),
                         (b'230</div>', b'231</div>'), (b'<h3>agent', b'<h3>else')]:
            with self.subTest(src=src):
                client.get.return_value = listing().replace(src, dst)
                with self.assertRaises(CollectionError):
                    check(client)

    def test_no_request_on_blank_and_no_retry_on_restriction(self):
        client = Mock()
        with self.assertRaises(CollectionError):
            check(client, " ")
        client.get.assert_not_called()
        client.get.side_effect = Restricted("stop")
        with self.assertRaises(Restricted):
            check(client)
        client.get.assert_called_once_with(URL)
