import json
from unittest import TestCase
from unittest.mock import Mock

from my_ai_news.http import CollectionError, Restricted
from my_ai_news.models import check

SITE = "https://huggingface.co"
NAMES = ("Lab/App", "Lab/Small", "Lab/Extension")


def home(names=NAMES, **changes):
    cards = "".join(f'<article><a href="/{s}"><h4>{s}</h4></a></article>' for s in names)
    values = dict(sortBy="trending", pageIndex=0, activeFilters={}, searchQuery="", numItemsPerPage=len(names),
                  models=[dict(id=s, private=False, gated=False) for s in names])
    props = json.dumps({"initialValues": {**values, **changes}})
    return f"""<div data-target="ModelList" data-props='{props}'>{cards}</div>""".encode()


def detail(name, kind="", **changes):
    parent = NAMES[0]
    edge = f"base_model:{kind}:{parent}"
    model = dict(id=name, private=False, gated=False, isQuantized=kind == "quantized",
                 tags=["base_model:" + parent, edge] if kind else [])
    props = json.dumps({"model": {**model, **changes}})
    relation = f"""<div>Base model <a href="/{parent}">{parent}</a></div>
        <div><a href="/models?other={edge}">{kind.title()} (1,240)</a> this model</div>""" if kind else ""
    return f"""<link rel="canonical" href="{SITE}/{name}">
        <div data-target="ModelHeader" data-props='{props}'>Quantized MLX</div>
        <h2>Model tree for {name}</h2><!-- optional --><div>{relation}
        <div>Quantizations 123 models</div></div>""".encode()


class TestModels(TestCase):
    def test_only_requested_cards_and_no_following_base_links(self):
        client = Mock()
        client.get.side_effect = [home(), detail(NAMES[1], "quantized"), detail(NAMES[2], "adapter")]
        result = check(client, [3, 2])
        self.assertEqual([a.args[0] for a in client.get.call_args_list],
                         [SITE + "/models?sort=trending", SITE + "/Lab/Small", SITE + "/Lab/Extension"])
        self.assertIn("## `Lab/App`", result)
        self.assertIn("## `Lab/Extension`", result)
        self.assertIn("适配器", result)

    def test_no_grouping_on_ambiguous_or_inconsistent_evidence(self):
        data = detail(NAMES[1], "quantized")
        for page in [detail(NAMES[1]), data.replace(b"this model", b"other"),
                     data.replace(b'href="/Lab/App"', b'href="/Lab/Other"'),
                     data.replace(b"Quantized (", b"Adapter ("),
                     detail(NAMES[1], "quantized", isQuantized=False),
                     detail(NAMES[1], "quantized", tags=["base_model:Lab/App", "base_model:quantized:Lab/Other"])]:
            client = Mock()
            client.get.side_effect = [home(), page]
            self.assertIn("## `Lab/Small`", check(client, [2]))

    def test_fail_closed_before_accessing_restricted_or_mismatched_models(self):
        client = Mock()
        for ranks in [[], [0], [1, 1], [1, 2, 3, 4]]:
            with self.assertRaises(CollectionError):
                check(client, ranks)
        client.get.assert_not_called()
        for page in [home(pageIndex=1), home(sortBy="likes"), home(activeFilters={"other": ["a"]}),
                     home(names=("A/B", "A/B")), home(names=("X/../outside",)),
                     home().replace(b'<h4>Lab/App', b'<h4>Lab/Other'), home(numItemsPerPage=6)]:
            client.get.side_effect = [page]
            with self.assertRaises(CollectionError):
                check(client, [1])
        for value in [b'"manual"', b'"auto"', b'null']:
            client.get.side_effect = [home().replace(b'"gated": false', b'"gated": ' + value)]
            with self.assertRaises(Restricted):
                check(client, [1])
        client.get.side_effect = [home(), detail(NAMES[0], gated="auto")]
        with self.assertRaises(Restricted):
            check(client, [1, 2])
        client.get.side_effect = [home(), detail("Lab/Other")]
        with self.assertRaises(CollectionError):
            check(client, [1, 2])
