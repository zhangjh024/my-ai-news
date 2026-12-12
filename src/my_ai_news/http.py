"""Anonymous GET only. Never follow an access gate or an off-site redirect."""

import gzip
from http.client import HTTPException
from io import BytesIO
from pathlib import PurePosixPath
import re
import socket
import time
import zlib
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urljoin, urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request


class CollectionError(Exception):
    """The source did not provide a usable listing."""


class Restricted(CollectionError):
    """Stop fetching from this host for the rest of this run."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_LIMIT = 12 * 1024 * 1024
_GATE = re.compile(
    rb"<title[^>]*>\s*(?:just a moment|access denied|attention required|"
    rb"sign in(?:\s|<)|log in(?:\s|<)|security verification|verify you are human)"
    rb"|/cdn-cgi/challenge-platform/|id=['\"]challenge-form['\"]"
    rb"|<input\b[^>]*type=['\"]password['\"]", re.I
)


def _check_url(url: str, host: str) -> None:
    p = urlsplit(url)
    if (not host or p.scheme != "https" or p.hostname != host or
            p.port not in (None, 443) or p.username is not None):
        raise CollectionError("地址或跳转域名变化，需先核实")
    path = PurePosixPath(unquote(p.path).lower())
    if set(path.parts) & {"login", "log-in", "signin", "sign-in", "captcha", "challenge", "oauth"}:
        raise Restricted("需要登录或验证，已停止")


class Client:
    def __init__(self, *, timeout: float = 20, pause: float = 1.0):
        self._open = build_opener(_NoRedirect()).open
        self._blocked: set[str] = set()
        self._next: dict[str, float] = {}
        self.timeout = timeout
        self.pause = pause

    def get(self, url: str) -> bytes:
        host = urlsplit(url).hostname or ""
        if host in self._blocked:
            raise Restricted("同域名本轮已遇到访问限制，跳过")
        try:
            return self._fetch(url, host)
        except Restricted:
            self._blocked.add(host)
            raise

    def _fetch(self, url: str, host: str) -> bytes:
        retries = redirects = 0
        while True:
            _check_url(url, host)
            wait = self._next.get(host, 0) - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._next[host] = time.monotonic() + self.pause
            req = Request(url, headers={"User-Agent": "my-ai-news/0.1 (public news reader)",
                                        "Accept-Encoding": "gzip"})
            try:
                with self._open(req, timeout=self.timeout) as response:
                    data = response.read(_LIMIT + 1)
                    if data.startswith(b"\x1f\x8b") and len(data) <= _LIMIT:
                        try:
                            with gzip.GzipFile(fileobj=BytesIO(data)) as compressed:
                                data = compressed.read(_LIMIT + 1)
                        except (OSError, EOFError, zlib.error) as exc:
                            raise CollectionError("压缩响应损坏或截断") from exc
                    if _GATE.search(data[:131072]):
                        raise Restricted("遇到验证页或登录页，已停止")
                    if len(data) > _LIMIT:
                        raise CollectionError("页面超过读取上限")
                    if not data.strip():
                        raise CollectionError("空响应")
                    return data
            except HTTPError as exc:
                with exc:
                    status = exc.code
                    if status in (301, 302, 303, 307, 308) and exc.headers.get("Location"):
                        if redirects >= 3:
                            raise CollectionError("跳转过多")
                        redirects += 1
                        url = urljoin(url, exc.headers["Location"])
                        continue
                    if (status in (401, 403, 407, 429, 451) or "Retry-After" in exc.headers or
                            exc.headers.get("cf-mitigated") or _GATE.search(exc.read(16384))):
                        raise Restricted(f"HTTP {status} 访问受限，已停止") from exc
                    if status not in (500, 502, 503, 504) or retries:
                        raise CollectionError(f"HTTP {status}") from exc
            except (OSError, HTTPException) as exc:
                cause = exc.reason if isinstance(exc, URLError) else exc
                if retries or not isinstance(cause, (socket.timeout, ConnectionError)):
                    raise CollectionError(f"请求失败：{cause}") from exc
            retries += 1
            time.sleep(1)
