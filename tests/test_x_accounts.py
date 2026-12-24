from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from fake_x import ago, person, post, Service
from my_ai_news import x_accounts
from my_ai_news.__main__ import main
from my_ai_news.http import CollectionError

LIST = """# X
## 一级：官方账号
| 名称 | 地址 | 备注 |
|---|---|---|
| Acme | https://x.com/Acme | 做工具 |
| Beta | <https://x.com/_beta__> | |
## 三级：媒体和个人
| Carol | https://x.com/carol | 记者 |
| Site | https://example.org/x | 不是账号 |
"""


class AccountsTest(TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.config = folder / "x-accounts.toml"
        (folder / "x.md").write_text(LIST, encoding="utf-8")
        self.enterContext(patch.object(x_accounts, "LIST", folder / "x.md"))
        self.enterContext(patch.object(x_accounts, "CONFIG", self.config))
        self.enterContext(patch.object(x_accounts, "ROOT", folder))
        self.service = Service()
        self.enterContext(patch("my_ai_news.http.Client", return_value=self.service))

    def cli(self, *args):
        out, err = StringIO(), StringIO()
        with patch("sys.argv", ["news", "x-accounts", *args]), redirect_stdout(out), redirect_stderr(err):
            return main(), out.getvalue() + err.getvalue()

    def known(self, number, name, *asked):
        for who in ("id:" + number, *asked):
            self.service.answers["profile/" + who] = dict(code=200, user=person(name, number))

    def ids(self):
        return {a.handle: a.id for a in x_accounts.listed().values()}

    def test_list_gives_names_tiers_and_notes(self):
        accounts = x_accounts.listed()
        self.assertEqual(list(accounts), ["acme", "_beta__", "carol"])
        self.assertEqual(accounts["acme"], x_accounts.Account("Acme", "Acme", "一级：官方账号", "做工具"))
        self.assertEqual((accounts["carol"].tier, accounts["carol"].feed), ("三级：媒体和个人", "x/carol"))
        self.assertEqual([a.handle for a in x_accounts.chosen(["@ACME", "acme"])], ["Acme"])
        with self.assertRaisesRegex(ValueError, "不在清单"):
            x_accounts.chosen(["dave"])

    def test_fill_by_name_by_post_and_by_the_old_number_after_a_rename(self):
        self.config.write_text('[accounts]\nold_carol = { id = "33", checked = 2026-01-01 }\n')
        self.known("11", "Acme", "Acme")
        self.known("33", "carol")
        self.known("22", "_beta__")
        code, text = self.cli("--fill")
        self.assertEqual(code, 1)
        self.assertIn("@_beta__ 按用户名没查到", text)
        self.assertEqual(self.ids(), {"Acme": "11", "_beta__": "", "carol": "33"})
        row = post(ago(days=1), "x", author=person("_beta__", "22"))
        self.service.status(row)
        code, text = self.cli("--fill", "--post", f"https://x.com/_beta__/status/{row['id']}?s=20")
        self.assertEqual((code, self.ids()), (0, {"Acme": "11", "_beta__": "22", "carol": "33"}), text)
        # What the library holds under the old name stays with the account.
        self.assertEqual({a.handle: a.feed for a in x_accounts.listed().values()},
                         {"Acme": "x/acme", "_beta__": "x/_beta__", "carol": "x/old_carol"})
        asked = len(self.service.asked)
        self.assertEqual(self.cli("--fill")[0], 0)
        self.assertEqual(self.cli()[0], 0)
        self.assertEqual(len(self.service.asked), asked)

    def test_number_whose_name_left_the_list_is_kept_until_it_is_recognized(self):
        self.config.write_text('[accounts]\nold_carol = { id = "33", checked = 2026-01-01 }\n')
        self.known("11", "Acme", "Acme")
        self.known("22", "_beta__", "_beta__")
        self.service.answers["profile/id:33"] = CollectionError("HTTP 500")
        self.assertEqual(self.cli("--fill")[0], 1)
        self.assertEqual(self.ids(), {"Acme": "11", "_beta__": "22", "carol": ""})
        self.known("33", "carol")
        code, text = self.cli("--fill")
        self.assertEqual((code, self.ids()["carol"]), (0, "33"))
        self.assertIn("就是以前的 @old_carol", text)
        # Back to the first name, nothing special is left to remember.
        (x_accounts.LIST).write_text(LIST.replace("carol", "old_carol"), encoding="utf-8")
        self.known("33", "old_carol")
        self.assertEqual(self.cli("--fill")[0], 0)
        self.assertEqual(x_accounts.listed()["old_carol"].feed, "x/old_carol")
        self.assertNotIn("feed", self.config.read_text().partition("[accounts]")[2])

    def test_new_account_under_an_abandoned_name_gets_a_place_of_its_own(self):
        self.config.write_text('[accounts]\nAcme = { id = "11", checked = 2026-01-01 }\n'
                               'carol = { id = "33", checked = 2026-01-01, feed = "_beta__" }\n')
        self.known("22", "_beta__", "_beta__")
        self.assertEqual(self.cli("--fill")[0], 0)
        self.assertEqual({a.handle: a.feed for a in x_accounts.listed().values()},
                         {"Acme": "x/acme", "_beta__": "x/_beta__-2", "carol": "x/_beta__"})

    def test_number_of_another_account_is_never_saved(self):
        self.known("11", "impostor", "Acme")
        self.known("44", "stranger")
        row = post(ago(days=1), "x", author=person("stranger", "44"))
        self.service.status(row)
        code, text = self.cli("--fill", "--post", f"https://x.com/stranger/status/{row['id']}")
        self.assertEqual(code, 1)
        self.assertIn("现在属于 @impostor", text)
        self.assertIn("不是缺 ID 的清单账号", text)
        self.assertFalse(self.config.exists())
        self.assertEqual(self.cli("--post", "https://x.com/a/status/1")[0], 1)
        self.assertEqual(self.cli("--fill", "--post", "https://example.org/a")[0], 1)

    def test_check_reports_a_new_name_and_writes_nothing(self):
        text = ('[accounts]\nAcme = { id = "11", checked = 2026-01-01 }\n_beta__ = { id = "22", checked = 2026-01-01 }\n'
                'carol = { id = "33", checked = 2026-01-01 }\n')
        self.config.write_text(text)
        self.known("11", "acme")
        self.known("22", "beta_new")
        self.service.answers["profile/id:33"] = CollectionError("HTTP 500")
        code, shown = self.cli("--check")
        self.assertEqual((code, self.config.read_text()), (1, text))
        self.assertIn("@_beta__ 现在叫 @beta_new", shown)
        self.assertIn("@carol 没能核实。HTTP 500", shown)
        self.assertNotIn("@Acme", shown)

    def test_broken_numbers_are_rejected(self):
        for rows in ('Acme = "11"', 'Acme = { id = 11, checked = 2026-01-01 }', 'Acme = { id = "11" }',
                     'Acme = { id = "0", checked = 2026-01-01 }', 'Acme = { id = "11", checked = "today" }',
                     'Acme = { id = "11", checked = 2026-01-01 }\ncarol = { id = "11", checked = 2026-01-01 }',
                     'Acme = { id = "11", checked = 2026-01-01, feed = "outside-list" }',
                     'Acme = { id = "11", checked = 2026-01-01 }\nx = { id = "12", checked = 2026-01-01, feed = "acme" }'):
            self.config.write_text("[accounts]\n" + rows)
            with self.subTest(rows=rows):
                self.assertEqual(self.cli()[0], 1)

    def test_shipped_numbers_cover_the_shipped_list(self):
        from my_ai_news.catalog import ROOT
        with patch.object(x_accounts, "LIST", ROOT / "docs/sources/x/x.md"), \
                patch.object(x_accounts, "CONFIG", ROOT / "config/x-accounts.toml"):
            accounts = x_accounts.listed()
        self.assertTrue(accounts)
        self.assertEqual([a.handle for a in accounts.values() if not a.id], [])
        self.assertTrue(all(a.tier for a in accounts.values()))
