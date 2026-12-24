import json
from io import BytesIO
from unittest import TestCase
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from fake_x import ago, link, person, post, Service
from my_ai_news import fxtwitter
from my_ai_news.http import CollectionError, NotFound, Restricted

REPO = "https://github.com/Acme/Widget"


def article(blocks, *entities):
    return dict(title="How it  works", preview_text="Opening lines", content=dict(blocks=blocks, entityMap=[
        dict(key=str(n), value=dict(type="LINK", data=data)) for n, data in enumerate(entities)]))


def block(text, kind="unstyled", *keys):
    return dict(type=kind, text=text, entityRanges=[dict(key=k, offset=0, length=1) for k in keys])


class ParseTest(TestCase):
    def test_full_links_come_from_the_facets_and_the_text_stays_verbatim(self):
        text = "Long\xa0post \n\n<path> & more\n" + REPO
        row = post(ago(hours=1), text, links=[REPO, "https://x.com/acme/status/1", REPO + "/?utm_source=x"],
                   card=dict(url="https://acme.example/card"), media=dict(all=[{}, {}]))
        row["raw_text"]["facets"] += [link("https://t.co/zz", "https://t.co/zz"), dict(type="mention", original="a"),
                                      link("https://t.co/xx", "http://[broken"),
                                      link("https://t.co/yy", "http://acme.example/a?id=1")]
        found = fxtwitter.parse(row)
        self.assertEqual(found.text, text)
        self.assertEqual(found.links, (REPO, "http://acme.example/a?id=1", "https://acme.example/card"))
        self.assertEqual((found.media, found.counts["likes"]), (2, 5))
        self.assertEqual(found.url, f"https://x.com/OpenAI/status/{row['id']}")

    def test_article_is_read_whole_or_marked_as_an_opening(self):
        address = "https://x.com/i/article/123"
        stub = fxtwitter.parse(post(ago(hours=1), address, links=[address], article=article([])))
        self.assertEqual((stub.text, stub.whole, stub.article), ("【文章】How it works\n\nOpening lines", False, "How it works"))
        whole = fxtwitter.parse(post(ago(hours=1), address, article=article(
            [block("First"), block("Part", "header-two"), block("one", "unordered-list-item", 0), block(" ", "atomic", 1)],
            dict(url=REPO), dict(markdown="`code`"))))
        self.assertEqual(whole.text, "【文章】How it works\n\nFirst\n\n## Part\n\n- one\n\n`code`")
        self.assertEqual((whole.links, whole.whole), ((REPO,), True))

    def test_quotes_answers_and_polls(self):
        first = post(ago(hours=2), "Question", author=person("sama", "1605"))
        row = post(ago(hours=1), "Mine", answers=first, quote=first, reposted_by=dict(id="77"),
                   poll=dict(choices=[dict(label="Yes", percentage=60), dict(label="No", percentage=40)]))
        found = fxtwitter.parse(row)
        self.assertEqual((found.parent, found.reply_to, found.reposted_by), (first["id"], "sama", "77"))
        self.assertEqual((found.quoted.author, found.quoted.text), ("sama", "Question"))
        self.assertEqual(found.text, "Mine\n\n【投票】Yes / No")
        gone = fxtwitter.parse(row | dict(quote=dict(type="tombstone", url="https://x.com/i/status/9", reason="deleted")))
        self.assertEqual((gone.quoted, gone.quoted_url), (None, "https://x.com/i/status/9"))

    def test_changed_format_is_an_error_and_not_an_empty_answer(self):
        service = Service()
        api = fxtwitter.Api(service)
        good = post(ago(hours=1), "x")
        for change in (dict(id=5), dict(id="abc"), dict(text=None), dict(created_timestamp="now"), dict(author={}),
                       dict(author=person("a b"))):
            service.timeline([good | change])
            with self.subTest(change=change), self.assertRaisesRegex(CollectionError, "格式"):
                api.timeline("4398626122")
        for answer in (dict(code=200), dict(code=500, results=[]), [], "x"):
            service.answers["profile/id:4398626122/statuses?with_replies=1"] = answer
            with self.assertRaises(CollectionError):
                api.timeline("4398626122")

    def test_unavailable_posts_are_absent_and_never_parsed(self):
        service, keep = Service(), Mock()
        api = fxtwitter.Api(service, keep)
        row, stone = post(ago(hours=1), "x"), dict(type="tombstone", id="5", reason="unavailable")
        service.answers["status/5"] = service.answers["thread/5"] = dict(code=200, status=stone, thread=[stone])
        for read in (api.status, api.thread):
            with self.assertRaises(NotFound):
                read("5")
        service.answers["thread/6"] = dict(code=200, status=row, thread=[stone, row])
        self.assertEqual([p.id for p in api.thread("6")], [row["id"]])
        self.assertEqual(keep.save.call_count, 3)
        self.assertEqual(json.loads(keep.save.call_args.args[0])["status"]["id"], row["id"])


class ConnectionTest(TestCase):
    def setUp(self):
        self.sleep = self.enterContext(patch("my_ai_news.http.time.sleep"))
        self.api = fxtwitter.connect()
        self.api.client.pause = 0
        self.open = self.api.client._open = Mock()

    def error(self, status, **headers):
        return HTTPError(fxtwitter.API, status, "", headers, BytesIO(b'{"code":%d}' % status))

    def answer(self):
        return BytesIO(json.dumps(dict(code=200, user=dict(id="7", screen_name="acme"))).encode())

    def test_waits_longer_each_time_and_gives_up_after_five(self):
        self.open.side_effect = [self.error(500), self.error(502), self.answer()]
        self.assertEqual(self.api.profile("id:7"), ("7", "acme"))
        self.assertEqual([c.args[0] for c in self.sleep.call_args_list], [2, 4])
        self.open.side_effect = [self.error(500) for _ in range(5)]
        with self.assertRaisesRegex(CollectionError, "500"):
            self.api.profile("id:7")
        self.assertEqual((self.api.client.sent, self.api.client.retried), (8, 6))
        self.assertNotIn("my-ai-news", self.open.call_args.args[0].get_header("User-agent"))

    def test_private_or_missing_post_does_not_stop_the_service(self):
        for status in (401, 404):
            self.open.side_effect = [self.error(status), self.answer()]
            with self.assertRaises(NotFound):
                self.api.status("5")
            self.assertEqual(self.api.profile("id:7")[1], "acme")

    def test_waits_as_asked_but_not_forever(self):
        self.open.side_effect = [self.error(429, **{"Retry-After": "30"}), self.answer()]
        self.api.profile("id:7")
        self.sleep.assert_called_once_with(30)
        for headers in ({}, {"Retry-After": "600"}):
            api = fxtwitter.connect()
            api.client._open = Mock(side_effect=[self.error(429, **headers), self.answer()])
            for _ in range(2):
                with self.assertRaises(Restricted):
                    api.profile("id:7")
            self.assertEqual(api.client._open.call_count, 1)

    def test_markup_quoted_in_a_post_is_not_a_login_page(self):
        row = post(ago(hours=1), "Use <input type='password'> or <title>Sign in</title>")
        self.open.side_effect = [BytesIO(json.dumps(dict(code=200, status=row)).encode())]
        self.assertIn("password", self.api.status(row["id"]).text)

    def test_named_host_is_skipped_without_a_request(self):
        api = fxtwitter.connect(skip=[fxtwitter.HOST])
        api.client._open = Mock()
        with self.assertRaises(Restricted):
            api.profile("id:7")
        api.client._open.assert_not_called()
