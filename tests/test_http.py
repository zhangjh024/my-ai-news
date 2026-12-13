import gzip
from io import BytesIO
import ssl
from unittest import TestCase
from unittest.mock import MagicMock, Mock, patch
from urllib.error import HTTPError, URLError

from my_ai_news.http import Client, CollectionError, Redirect, Restricted

URL = "https://example.org/news"


def error(status, body=b"", **headers):
    return HTTPError(URL, status, "Error", headers, BytesIO(body))


class TestBrowserAccess(TestCase):
    def setUp(self):
        api = MagicMock(Error=TimeoutError)
        self.enterContext(patch.dict("sys.modules", {"playwright.sync_api": api}))
        pw = api.sync_playwright.return_value.__enter__.return_value
        self.browser = pw.chromium.launch.return_value
        page = self.page = self.browser.new_page.return_value
        page.url = URL
        page.goto.return_value = Mock(ok=True, status=200, headers={})
        page.content.return_value = "<main>Public</main>"
        page.locator.return_value.count.return_value = 0
        self.wait = page.locator.return_value.first.wait_for
        self.client = Client(browser=True, pause=0)
        self.client._open = Mock(side_effect=AssertionError)

    def test_delayed_access_stop_blocks_later_requests_even_with_rows_present(self):
        for status, headers in ((429, {}), (401, {}), (200, {"Retry-After": "60"})):
            with self.subTest(status=status):
                def receive(**kwargs):
                    response = Mock(status=status, url=URL, headers=headers)
                    response.request.resource_type = "fetch"
                    self.page.on.call_args.args[1](response)
                    other = Mock()
                    other.request.method = "GET"
                    self.page.route.call_args.args[1](other)
                    other.abort.assert_called_once()

                self.wait.side_effect = receive
                client = Client(browser=True)
                with self.assertRaises(Restricted):
                    client.get(URL, wait_for="table")
                with self.assertRaisesRegex(Restricted, "同域名"):
                    client.get(URL + "/next")
        self.assertEqual(self.browser.close.call_count, 3)

    def test_delayed_prompt_is_not_a_transient_timeout(self):
        def late_prompt(**kwargs):
            self.page.content.return_value = "<title>Sign in</title>"
            raise TimeoutError

        self.page.locator.return_value.scroll_into_view_if_needed.side_effect = late_prompt
        with self.assertRaises(Restricted):
            self.client.get(URL, section="latest")
        with self.assertRaisesRegex(Restricted, "同域名"):
            self.client.get(URL + "/next")

    def test_skipped_hosts_receive_no_direct_or_embedded_browser_requests(self):
        self.client.skip_hosts({"blocked.example.org"}, explicit=True)
        self.client.skip_hosts({"earlier.example.org"})
        for host in ("blocked.example.org", "earlier.example.org"):
            with self.assertRaises(Restricted):
                self.client.get(f"https://{host}/feed", wait_for="table")
        self.browser.new_page.assert_not_called()
        self.assertIn(b"Public", self.client.get(URL, wait_for="table"))
        readonly = self.page.route.call_args.args[1]
        for host in ("blocked.example.org", "earlier.example.org", "assets.example.org"):
            route = Mock()
            route.request.method = "GET"
            route.request.resource_type = "image"
            route.request.is_navigation_request.return_value = False
            route.request.url = f"https://{host}/image"
            readonly(route)
            self.assertEqual(route.abort.called, host != "assets.example.org")
            self.assertEqual(route.continue_.called, host == "assets.example.org")

    def test_browser_check_stops_before_waiting_for_a_refresh(self):
        self.page.content.return_value = "<h1 class='status'>Checking your browser...</h1>"
        with self.assertRaises(Restricted):
            self.client.get(URL, wait_for="article")
        self.wait.assert_not_called()
        self.browser.close.assert_called_once()
        with self.assertRaisesRegex(Restricted, "同域名"):
            self.client.get(URL + "/feed")

    def test_official_browser_checks_the_final_page_before_reading_rows(self):
        client = Client(browser=True, official=True)
        self.page.url = "https://example.org/change-log/"
        with self.assertRaisesRegex(CollectionError, "更新日志"):
            client.get(URL, wait_for="article")
        self.page.content.assert_not_called()
        self.wait.assert_not_called()
        self.page.url = URL
        self.assertIn(b"Public", client.get(URL, wait_for="article"))

    def test_external_or_image_errors_do_not_block_public_rows(self):
        def load(**kwargs):
            for kind, address in (("xhr", "https://other.example.org/"), ("image", URL + "/pic")):
                response = Mock(status=403, url=address, headers={})
                response.request.resource_type = kind
                self.page.on.call_args.args[1](response)

        self.wait.side_effect = load
        self.assertIn(b"Public", self.client.get(URL, wait_for="table"))
        self.wait.side_effect = TimeoutError
        with self.assertRaisesRegex(CollectionError, "超时"):
            self.client.get(URL, wait_for="table")


class TestClient(TestCase):
    def setUp(self):
        self.client = Client(pause=0)
        self.client._open = Mock()

    def test_stop_immediately_and_skip_same_host_after_gate(self):
        for result in [error(401), error(403), error(429), error(503, b"<title>Just a moment..."),
                       error(503, gzip.compress(b"<title>Just a moment...</title>")),
                       error(302, Location="/other", **{"Retry-After": "60"}),
                       BytesIO(b"<title>Login - News</title>"),
                       error(302, Location="/login"), BytesIO(b'<input type="password">')]:
            with self.subTest(result=result):
                client = Client(pause=0)
                client._open = Mock(side_effect=[result, BytesIO(b"other")])
                with self.assertRaises(Restricted):
                    client.get(URL)
                with self.assertRaises(Restricted):
                    client.get(URL + "/feed")
                self.assertEqual(client._open.call_count, 1)
                self.assertEqual(client.get("https://other.example.org/"), b"other")

    def test_only_same_host_https_redirects(self):
        for location in ("https://other.example.org/", "http://example.org/", "//example.org:8000/"):
            self.client._open.side_effect = [error(302, Location=location)]
            with self.assertRaises(CollectionError):
                self.client.get(URL)
        self.client._open.side_effect = [error(301, Location="/latest"), BytesIO(b"ok")]
        self.assertEqual(self.client.get(URL), b"ok")
        req = self.client._open.call_args.args[0]
        self.assertEqual(req.full_url, "https://example.org/latest")
        self.assertEqual(req.get_method(), "GET")
        self.assertNotIn("Cookie", req.headers)

    def test_official_prompt_directory_survives_a_same_host_redirect(self):
        url = "https://platform.claude.com/docs/en/release-notes/system-prompts/overview"
        client = Client(pause=0, official=True)
        client._open = Mock(side_effect=[error(301, Location="./claude-one"), BytesIO(b"ok")])
        self.assertEqual(client.get(url), b"ok")
        self.assertEqual(client._open.call_count, 2)

    def test_can_observe_a_redirect_without_following_or_weakening_access_checks(self):
        target = "https://blog.example.org/post/"
        self.client._open.side_effect = [error(302, Location=target), error(302, Location=target)]
        with self.assertRaises(Redirect) as observed:
            self.client.get(URL, follow=False)
        self.assertEqual(observed.exception.target, target)
        with self.assertRaisesRegex(CollectionError, "域名变化"):
            self.client.get(URL)
        self.assertEqual([c.args[0].full_url for c in self.client._open.call_args_list], [URL, URL])
        for location in ("/login", "/release-notes", "http://blog.example.org/post"):
            client = Client(official=True, pause=0)
            client._open = Mock(side_effect=error(302, Location=location))
            with self.assertRaises(CollectionError) as fail:
                client.get(URL, follow=False)
            self.assertNotIsInstance(fail.exception, Redirect)
            if location == "/login":
                with self.assertRaises(Restricted):
                    client.get(URL)
            client._open.assert_called_once()

    def test_success_status_with_access_prompt_or_backoff_stops_the_host(self):
        for html, headers in [
            ("<title>环境异常</title>", {}),
            ("<title>服务入口</title><div>正在进行安全检测...</div><p>请耐心等待</p>", {}),
            ("<title>请先登录</title>", {}),
            ("<title>安全验证</title>", {}),
            ("<title>Checking your browser...</title>", {}),
            ("<h1>Checking your browser…</h1><p>Please wait.</p>", {}),
            ("<title>Oh noes!</title><p>Access Denied: error code example.</p>", {}),
            ("<main>waiting</main>", {"cf-mitigated": "challenge"}),
            ("<main>waiting</main>", {"Retry-After": "300"}),
        ]:
            with self.subTest(html=html, headers=headers):
                response = BytesIO(html.encode())
                response.status, response.headers = 200, headers
                client = Client(pause=0)
                client._open = Mock(side_effect=[response, BytesIO(b"next")])
                with self.assertRaises(Restricted):
                    client.get(URL)
                with self.assertRaises(Restricted):
                    client.get(URL + "/feed")
                self.assertEqual(client._open.call_count, 1)

    def test_ordinary_article_mentioning_sign_in_does_not_block_the_host(self):
        news = ("<title>登录体验优化</title><nav>请先登录</nav><article>升级安全验证</article>"
                "<h1>Checking your browser settings</h1><p>Checking your browser...</p>"
                "<p>What to do when you see Access Denied: error code example.</p>").encode()
        self.client._open.side_effect = [BytesIO(news), BytesIO(b"next")]
        self.assertEqual(self.client.get(URL), news)
        self.assertEqual(self.client.get(URL + "/feed"), b"next")

    def test_product_login_headline_is_not_the_document_title(self):
        rss = (b"<rss><channel><title>Updates</title><item><title>Sign in with Example</title>"
               b"<link>https://example.org/announcement</link></item></channel></rss>")
        atom = (b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Login changes</title>'
                b'<link href="https://example.org/announcement"/></entry></feed>')
        self.client._open.side_effect = [BytesIO(rss), BytesIO(gzip.compress(atom)), BytesIO(b"next")]
        for expected in (rss, atom, b"next"):
            self.assertEqual(self.client.get(URL), expected)
        self.client._open.side_effect = [error(503, rss), BytesIO(b"unexpected")]
        with self.assertRaises(Restricted):
            self.client.get(URL)
        self.assertEqual(self.client._open.call_count, 4)

    def test_feed_title_or_other_access_checks_still_stop_the_host(self):
        item = (b"<item><title>Sign in with Example</title>"
                b"<link>https://example.org/announcement</link></item>")
        for page in (b"<rss><channel><title>Sign in</title>" + item + b"</channel></rss>",
                     b"<html><body>" + item + b"</body></html>",
                     b"<rss><channel>" + item + b"</channel>",
                     b"<rss><channel>" + item + b'<input type="password"/></channel></rss>',
                     b"<rss><channel>" + item + b'<form id="challenge-form"/></channel></rss>',
                     b"<rss><channel><item><title>Login</title></item></channel></rss>"):
            with self.subTest(page=page):
                client = Client(pause=0)
                client._open = Mock(side_effect=[BytesIO(page), BytesIO(b"next")])
                for url in (URL, URL + "/other"):
                    with self.assertRaises(Restricted):
                        client.get(url)
                self.assertEqual(client._open.call_count, 1)

    @patch("my_ai_news.http.time.sleep")
    def test_denial_in_server_error_body_cancels_transient_retry(self, sleep):
        body = b"<h1>Oops</h1><p>Access denied: error code test.</p>"
        self.client._open.side_effect = [HTTPError(URL, 503, "", {}, BytesIO(body)), BytesIO(b"next")]
        for url in (URL, URL + "/feed"):
            with self.assertRaises(Restricted):
                self.client.get(url)
        self.assertEqual(self.client._open.call_count, 1)
        sleep.assert_not_called()

    @patch("my_ai_news.http.time.sleep")
    def test_retry_once_for_transient_errors_only(self, sleep):
        self.client._open.side_effect = [URLError(TimeoutError()), BytesIO(b"ok")]
        self.assertEqual(self.client.get(URL), b"ok")
        self.client._open.side_effect = [error(502), error(503)]
        with self.assertRaisesRegex(CollectionError, "503"):
            self.client.get(URL)
        self.assertEqual(self.client._open.call_count, 4)
        self.client._open.side_effect = [error(404)]
        with self.assertRaisesRegex(CollectionError, "404"):
            self.client.get(URL)

    @patch("my_ai_news.http._LIMIT", 10)
    def test_no_partial_or_empty_documents(self):
        self.client._open.side_effect = [BytesIO(b" " * 3), BytesIO(b"a" * 11)]
        for _ in range(2):
            with self.assertRaises(CollectionError):
                self.client.get(URL)

    @patch("my_ai_news.http.time.sleep")
    def test_only_retry_an_early_tls_eof_once_with_the_same_url(self, sleep):
        def early_close():
            return URLError(ssl.SSLEOFError("early close"))

        self.client._open.side_effect = [early_close(), BytesIO(b"news")]
        self.assertEqual(self.client.get(URL), b"news")
        self.assertEqual([args.args[0].full_url for args in self.client._open.call_args_list], [URL, URL])
        sleep.assert_called_once_with(1)
        for errors in ([early_close(), early_close()], [error(503), early_close()],
                       [URLError(ssl.SSLCertVerificationError("untrusted"))],
                       [URLError(ssl.SSLError("other"))], [ssl.SSLEOFError("body interrupted")]):
            client = Client(pause=0)
            client._open = Mock(side_effect=[*errors, BytesIO(b"unexpected")])
            with self.assertRaises(CollectionError):
                client.get(URL)
            self.assertEqual(client._open.call_count, len(errors))

    @patch("my_ai_news.http.time.sleep")
    def test_gate_after_opening_error_stops_the_host(self, sleep):
        self.client._open.side_effect = [URLError(ssl.SSLEOFError()), error(429), BytesIO(b"more")]
        for url in (URL, URL + "/feed"):
            with self.assertRaises(Restricted):
                self.client.get(url)
        self.assertEqual(self.client._open.call_count, 2)
        sleep.assert_called_once_with(1)

    def test_http_202_stops_the_host_even_with_a_plausible_listing(self):
        accepted = BytesIO(b"<article>Pending</article>")
        accepted.status = 202
        self.client._open.side_effect = [accepted, BytesIO(b"other")]
        with self.assertRaisesRegex(Restricted, "202"):
            self.client.get(URL)
        with self.assertRaises(Restricted):
            self.client.get(URL + "/feed")
        self.assertEqual(self.client._open.call_count, 1)
        self.assertEqual(self.client.get("https://other.example.org/"), b"other")

    def test_cut_off_html_and_content_range_cannot_replace_a_complete_list(self):
        truncated = BytesIO(b"<article>visible")
        truncated.headers = {"Content-Length": "1000"}
        partial = BytesIO(b"<article>part</article>")
        partial.status = 206
        complete = BytesIO(gzip.compress(b"<article>complete</article>"))
        complete.headers = {"Content-Length": str(len(complete.getvalue()))}
        self.client._open.side_effect = [truncated, partial, complete]
        with self.assertRaisesRegex(CollectionError, "截断"):
            self.client.get(URL)
        with self.assertRaisesRegex(CollectionError, "部分"):
            self.client.get(URL)
        self.assertIn(b"complete", self.client.get(URL))

    def test_network_error_reading_server_failure_stays_local(self):
        interrupted = Mock(closed=False)
        interrupted.read.side_effect = ConnectionResetError()
        self.client._open.side_effect = [HTTPError(URL, 503, "Error", {}, interrupted)]
        with self.assertRaisesRegex(CollectionError, "中断"):
            self.client.get(URL)
        self.assertEqual(self.client._open.call_count, 1)

    @patch("my_ai_news.http._LIMIT", 100)
    def test_gzip_checked_after_decompression(self):
        self.client._open.side_effect = [BytesIO(gzip.compress(b"<feed/>")),
                                        BytesIO(gzip.compress(b"a" * 101)),
                                        BytesIO(gzip.compress(b"broken")[:-2]),
                                        BytesIO(gzip.compress(b"<title>Access denied</title>"))]
        self.assertEqual(self.client.get(URL), b"<feed/>")
        with self.assertRaisesRegex(CollectionError, "读取上限"):
            self.client.get(URL)
        with self.assertRaisesRegex(CollectionError, "截断"):
            self.client.get(URL)
        with self.assertRaises(Restricted):
            self.client.get(URL)
