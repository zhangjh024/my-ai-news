from unittest import TestCase
from unittest.mock import Mock, patch

from my_ai_news.http import Client, CollectionError, Restricted
from my_ai_news.terminal_bench import check

VERSION = '<button aria-label="Benchmark">1.3</button>'
EMPTY = "<table><tbody><tr><td></td></tr></tbody></table>"


def table(*rows):
    headers = ("MODEL", "RANK", "COST", "AGENT", "RELEASE DATE", "RESOLUTION RATE")
    head = "".join(f"<th>{title}</th>" for title in headers)
    body = "".join(f"""<tr><td><a href="/model">{name}</a>(high)</td>
                       <td>{rank}</td><td>$2</td><td>Tool</td>
                       <td>Mar 1, 2026</td><td>{rate}% ± 1.4%</td></tr>""" for name, rank, rate in rows)
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


RESULTS = table(("M2", 1, 50), ("M1", 1, 50), ("M0", 3, 35))


class TestTerminalBench(TestCase):
    def read(self, content):
        client = Mock()
        client.get.return_value = content.encode()
        output = check(client)
        client.get.assert_called_once()
        return output

    def test_reads_column_names_preserves_ties_settings_and_shared_addresses(self):
        output = self.read(VERSION + EMPTY + RESULTS)
        self.assertIn("Terminal-Bench 1.3", output)
        self.assertIn("3 个组合", output)
        self.assertEqual(output.count("| 1 |"), 2)
        self.assertIn("| 1 | M2(high) | Tool | 50% ± 1.4% | Mar 1, 2026 |", output)
        self.assertIn("| 1 | M1(high)", output)
        self.assertIn("| 3 | M0(high)", output)
        self.assertNotIn("$2", output)

    def test_rejects_loading_ambiguous_and_incomplete_tables(self):
        for html in (EMPTY * 2, VERSION + EMPTY, RESULTS, VERSION * 2 + RESULTS,
                     VERSION + RESULTS * 2, VERSION + RESULTS.replace("MODEL", "OTHER"),
                     VERSION + RESULTS.replace("<td>$2</td>", "", 1),
                     VERSION + RESULTS.replace("50% ± 1.4%", "pending", 1),
                     VERSION + RESULTS.replace("M2", "M1"),
                     VERSION + table(("A", 2, 50)), VERSION + table(("A", 1, 101)),
                     VERSION + table(("A", 1, 50), ("B", 3, 40)),
                     VERSION + table(("A", 1, 50), ("B", 1, 40)),
                     VERSION + table(("A", 1, 50), ("B", 2, 55))):
            with self.subTest(html=html), self.assertRaises(CollectionError):
                self.read(html)

    @patch("my_ai_news.http._render", side_effect=Restricted("stop"))
    def test_stops_at_browser_gate_without_requesting_again(self, render):
        client = Client(browser=True)
        client._open = Mock()
        with self.assertRaises(Restricted):
            check(client)
        with self.assertRaises(Restricted):
            check(client)
        render.assert_called_once()
        client._open.assert_not_called()
