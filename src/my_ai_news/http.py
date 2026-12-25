"""Anonymous GET only. Never follow an access gate or an off-site redirect."""

import gzip
from http.client import HTTPException
from io import BytesIO
import json
from pathlib import PurePosixPath
import re
import socket
import ssl
import time
import zlib
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urljoin, urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request

from .catalog import is_changelog


class CollectionError(Exception):
    """The source did not provide a usable listing."""


class NotFound(CollectionError):
    """The address does not exist, as opposed to a server that failed to answer."""


class Redirect(CollectionError):
    """The first Location header, observed without requesting the target."""

    def __init__(self, target: str):
        super().__init__("原文地址发生跳转，未继续访问")
        self.target = target


class Restricted(CollectionError):
    """Stop fetching from this host for the rest of this run."""

    def __init__(self, message: str, *, host: str = ""):
        super().__init__(message)
        self.host = host


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_LIMIT = 12 * 1024 * 1024
_AGENT = "my-ai-news/0.1 (public news reader)"
_STOP_STATUSES = (401, 403, 407, 429, 451)
_GATE = re.compile((
    r"<title[^>]*>\s*(?:just a moment|access denied|attention required|"
    r"sign[ -]?in(?:\s|<)|log[ -]?in(?:\s|<)|security verification|verify you are human|captcha|"
    r"(?:环境异常|请先登录|登录|安全验证|人机验证)\s*(?:<|[-|]))"
    r"|<(?:title|h1)\b[^>]*>\s*checking\s+your\s+browser\s*(?:\.{3}|…)?\s*<"
    r"|>\s*(?:正在进行安全检测|请完成安全验证)(?:\.|。|…|\s)*<"
    r"|>\s*access denied:\s*error code\b"
    r"|/cdn-cgi/challenge-platform/|id=['\"]challenge-form['\"]"
    r"|<input\b[^>]*type=['\"]password['\"]"
).encode(), re.I)


def _backoff(headers) -> bool:
    return any(name.lower() in ("cf-mitigated", "retry-after") for name in headers)


def _check_url(url: str, host: str, official: bool) -> None:
    p = urlsplit(url)
    if (not host or p.scheme != "https" or p.hostname != host or
            p.port not in (None, 443) or p.username is not None):
        raise CollectionError("地址或跳转域名变化，需先核实")
    path = PurePosixPath(unquote(p.path).lower())
    if set(path.parts) & {"login", "log-in", "signin", "sign-in", "captcha", "challenge", "oauth"}:
        raise Restricted("需要登录或验证，已停止")
    if official and is_changelog("", url):
        raise CollectionError("官网地址指向更新日志或版本说明，已停止")


def _check_response(status, headers) -> None:
    if _backoff(headers):
        raise Restricted("收到验证或稍后重试提示，已停止")
    if status == 202:
        raise Restricted("HTTP 202 请求尚未完成，本轮停止访问该域名")
    if status == 206 or any(name.lower() == "content-range" for name in headers):
        raise CollectionError("仅收到部分页面，已停止")


def _feed_headlines_only(data: bytes) -> bool:
    """An article can announce a sign-in feature. Keep checking the feed itself."""
    from lxml import etree

    try:
        parser = etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True)
        root = etree.fromstring(data, parser)
    except etree.XMLSyntaxError:
        return False
    if root.getroottree().docinfo.doctype:
        return False
    if root.tag == "rss":
        entries = root.findall("channel/item")
    elif root.tag in ("feed", "{http://www.w3.org/2005/Atom}feed"):
        entries = root.findall("{*}entry")
    else:
        return False
    cleared = False
    for entry in entries:
        link = entry.find("{*}link")
        title = entry.find("{*}title")
        if (link is not None and (link.get("href") or link.text or "").strip()
                and title is not None and not len(title) and title.text
                and _GATE.match(b"<title>" + title.text.encode() + b"</title>")):
            title.text = ""
            cleared = True
    return cleared and not _GATE.search(etree.tostring(root, encoding="utf-8"))


def _is_json(data: bytes) -> bool:
    """A gate is a page. A post in an API answer may quote the same markup without being one."""
    try:
        return data[:1] in (b"{", b"[") and json.loads(data) is not None
    except (ValueError, RecursionError):
        return False


def response_body(response) -> bytes:
    """Check wire length before decompression, including on HTTP error pages."""
    headers = getattr(response, "headers", None) or {}
    _check_response(getattr(response, "status", None), headers)
    data = response.read(_LIMIT + 1)
    length = headers.get("Content-Length")
    if length is not None and int(length) != len(data) and len(data) <= _LIMIT:
        raise CollectionError("响应长度不符，页面可能截断")
    if data.startswith(b"\x1f\x8b") and len(data) <= _LIMIT:
        try:
            with gzip.GzipFile(fileobj=BytesIO(data)) as compressed:
                data = compressed.read(_LIMIT + 1)
        except (OSError, EOFError, zlib.error) as exc:
            raise CollectionError("压缩响应损坏或截断") from exc
    marker = _GATE.search(data[:131072])
    if marker:
        whole = len(data) <= _LIMIT and getattr(response, "status", 200) == 200
        may_be_headline = whole and marker[0].lower().startswith(b"<title")
        if not (may_be_headline and _feed_headlines_only(data)) and not (whole and _is_json(data)):
            raise Restricted("遇到验证页或登录页，已停止")
    if len(data) > _LIMIT:
        raise CollectionError("页面超过读取上限")
    return data


class Client:
    """waits holds the seconds before each retry of a failed server or a dropped connection.
    patience is the longest pause a busy server may ask for with 429. By default that stops the host.
    absent lists the statuses that only say this one address is not there."""

    def __init__(self, *, timeout: float = 20, pause: float = 1.0, browser: bool = False,
                 official: bool = False, waits: tuple[float, ...] = (1,), patience: int = 0,
                 absent: tuple[int, ...] = (404,), agent: str = _AGENT):
        self._open = build_opener(_NoRedirect()).open
        self._blocked: set[str] = set()
        self._explicit: set[str] = set()
        self._next: dict[str, float] = {}
        self.timeout = timeout
        self.pause = pause
        self.browser = browser
        self.official = official
        self.waits = waits
        self.patience = patience
        self.absent = absent
        self.agent = agent
        self.sent = self.retried = 0

    def skip_hosts(self, hosts: set[str], *, explicit: bool = False) -> None:
        """Skip prior stops, distinguishing a new instruction from a resumed slot."""
        self._blocked.update(hosts)
        if explicit:
            self._explicit.update(hosts)

    def get(self, url: str, *, section: str = "", until_ids: tuple[str, ...] = (),
            max_pages: int = 1, wait_for: str = "", follow: bool = True) -> bytes:
        host = urlsplit(url).hostname or ""
        if host in self._explicit:
            raise Restricted(f"按指定跳过 {host}，未发起请求", host=host)
        if host in self._blocked:
            raise Restricted("同域名本轮已遇到访问限制，跳过")
        try:
            if self.browser and (section or until_ids or wait_for):
                if not follow:
                    raise CollectionError("仅直接请求支持核对跳转前的地址")
                _check_url(url, host, self.official)
                return _render(url, host, section, self.timeout, until_ids, max_pages, wait_for,
                               self.official, self._blocked)
            return self._fetch(url, host, follow)
        except Restricted as exc:
            self._blocked.add(host)
            exc.host = host
            raise
        except (OSError, HTTPException) as exc:
            # Reading an error response can itself fail.
            raise CollectionError("读取响应时连接中断") from exc

    def _asked_pause(self, error: HTTPError) -> int | None:
        value = error.headers.get("Retry-After") or ""
        if error.code != 429 or not re.fullmatch(r"[0-9]{1,4}", value) or int(value) > self.patience:
            return None
        return int(value)

    def _fetch(self, url: str, host: str, follow: bool) -> bytes:
        retries = redirects = 0
        while True:
            pause = None
            _check_url(url, host, self.official)
            wait = self._next.get(host, 0) - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._next[host] = time.monotonic() + self.pause
            req = Request(url, headers={"User-Agent": self.agent, "Accept-Encoding": "gzip"})
            self.sent += 1
            try:
                with self._open(req, timeout=self.timeout) as response:
                    data = response_body(response)
                    if not data.strip():
                        raise CollectionError("空响应")
                    return data
            except HTTPError as exc:
                with exc:
                    status = exc.code
                    if self.patience and retries < len(self.waits):
                        pause = self._asked_pause(exc)
                    denied = status in _STOP_STATUSES and status not in self.absent
                    if pause is None and (denied or _backoff(exc.headers)):
                        raise Restricted(f"HTTP {status} 访问受限，已停止") from exc
                    if status in (301, 302, 303, 307, 308) and exc.headers.get("Location"):
                        if not follow:
                            target = urljoin(url, exc.headers["Location"])
                            _check_url(target, urlsplit(target).hostname or "", self.official)
                            raise Redirect(target) from exc
                        if redirects >= 3:
                            raise CollectionError("跳转过多")
                        redirects += 1
                        url = urljoin(url, exc.headers["Location"])
                        continue
                    if pause is None:
                        response_body(exc)
                        if status not in (500, 502, 503, 504) or retries == len(self.waits):
                            raise (NotFound if status in self.absent else CollectionError)(
                                f"HTTP {status}") from exc
            except (OSError, HTTPException) as exc:
                cause = exc.reason if isinstance(exc, URLError) else exc
                # Only count a TLS EOF wrapped by urllib while opening the URL.
                # Verification failures and other TLS errors remain final.
                opening_eof = isinstance(exc, URLError) and isinstance(cause, ssl.SSLEOFError)
                if (retries == len(self.waits)
                        or not (opening_eof or isinstance(cause, (socket.timeout, ConnectionError)))):
                    raise CollectionError(f"请求失败：{cause}") from exc
            time.sleep(self.waits[retries] if pause is None else pause)
            retries += 1
            self.retried += 1


def _render(url: str, host: str, section: str, timeout: float,
            until_ids: tuple[str, ...], max_pages: int, wait_for: str, official: bool, blocked: set[str]) -> bytes:
    """Use a fresh Chrome context. A blocked visit is never retried by another client."""
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError as exc:
        raise CollectionError("启用 --browser 需要额外安装 playwright 和 Chrome") from exc

    stopped = None

    def readonly(route):
        nonlocal stopped
        req = route.request
        if stopped or req.method not in ("GET", "HEAD") or urlsplit(req.url).hostname in blocked:
            return route.abort()
        if req.is_navigation_request() or (
                req.resource_type in ("fetch", "xhr") and urlsplit(req.url).hostname == host):
            try:
                _check_url(req.url, host, official)
            except Restricted as exc:
                stopped = exc
                return route.abort()
            except (CollectionError, ValueError):
                return route.abort()
        return route.continue_()

    def observe(response):
        nonlocal stopped
        # A listing can remain visible even when the request for its rows
        # has been denied. Do not treat unrelated assets as listing requests.
        if (not stopped and response.request.resource_type in ("document", "fetch", "xhr")
                and urlsplit(response.url).hostname == host
                and (response.status in _STOP_STATUSES or _backoff(response.headers))):
            stopped = Restricted(f"浏览器收到 HTTP {response.status} 访问限制或暂缓提示，已停止")

    def check(page):
        if stopped:
            raise stopped
        _check_url(page.url, host, official)
        data = page.content().encode()
        if _GATE.search(data[:131072]) or page.locator("#challenge-form, input[type=password]").count():
            raise Restricted("浏览器遇到验证或登录提示，已停止")
        if stopped:
            raise stopped
        if len(data) > _LIMIT:
            raise CollectionError("页面超过读取上限")
        return data

    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="chrome", headless=True)
            page = None
            try:
                page = browser.new_page(accept_downloads=False, service_workers="block")
                page.set_default_timeout(timeout * 1000)
                page.route("**/*", readonly)
                page.on("response", observe)
                response = page.goto(url, wait_until="domcontentloaded" if section or wait_for else "load")
                if not response or not response.ok:
                    raise Restricted("浏览器未能打开公开页面，已停止")
                _check_response(response.status, response.headers)
                check(page)
                if wait_for:
                    page.locator(wait_for).first.wait_for(state="visible")
                    return check(page)
                if section:
                    feed = page.locator(section)
                    feed.scroll_into_view_if_needed()
                    rows = feed.locator("article > a[href]")
                    rows.first.wait_for(state="attached")
                    more = feed.get_by_role("button", name="Explore more articles", exact=True)
                else:
                    rows = page.locator("main [data-listing-row]")
                    more = page.get_by_role("button", name="See more", exact=True)
                for _ in range(1, max_pages):
                    check(page)
                    if section:
                        seen = [href.rstrip("/") for href in rows.evaluate_all(
                            "nodes => nodes.map(node => node.href)")]
                    else:
                        seen = rows.evaluate_all("nodes => nodes.map(node => node.dataset.listingRow)")
                    if len(set(until_ids).intersection(seen)) >= min(2, len(until_ids)):
                        break
                    if more.count() != 1 or not more.is_visible():
                        break
                    before = rows.count()
                    check(page)
                    more.click()
                    rows.nth(before).wait_for(state="attached")
                return check(page)
            except Error:
                # A login prompt can replace the page while we wait for a row.
                if stopped:
                    raise stopped
                if page is not None and page.url.startswith("https://"):
                    check(page)
                raise
            finally:
                browser.close()
    except Error as exc:
        raise CollectionError("Chrome 无法启动、页面加载超时或动态栏目未出现，未重试") from exc
