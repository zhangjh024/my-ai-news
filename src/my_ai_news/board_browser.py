"""Optional Chrome DevTools MCP connection for the two community rankings.

Only attach to the user's already authorized Chrome. Never open a fresh profile, export
credentials, change debugging settings or reuse a tab found in the initial inventory.
"""

from contextlib import contextmanager
import json
import os
from queue import Empty, Queue
import re
import subprocess
from threading import Thread
from time import monotonic


class Unavailable(ValueError):
    """Leave the work on the to-do list. No reason to retry a browser request now."""


class Stopped(Unavailable):
    """A website needs its user. Keep the page and wait for an explicit resume."""


@contextmanager
def connect(executable):
    """Use the installed local MCP server over stdio. Never print its page list or diagnostic stream."""
    env = {k: os.environ[k] for k in ("PATH", "HOME", "USER", "TMPDIR", "LANG") if k in os.environ}
    command = [str(executable), "--autoConnect", "--no-usage-statistics", "--no-performance-crux"]
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          text=True, encoding="utf-8", env=env) as proc:
        inbox = Queue()

        def listen():
            try:
                for line in proc.stdout:
                    if line.startswith("{"):
                        inbox.put(json.loads(line))
            finally:
                inbox.put(None)

        reader = Thread(target=listen, daemon=True)
        reader.start()
        try:
            client = Client(proc.stdin, inbox)
            client.initialize()
            yield client
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            reader.join(timeout=1)


class Client:
    def __init__(self, stream, inbox):
        self.stream, self.inbox, self.number = stream, inbox, 0

    def request(self, method, params, *, notify=False):
        self.number += 1
        data = dict(jsonrpc="2.0", method=method, params=params)
        if not notify:
            data["id"] = self.number
        print(json.dumps(data), file=self.stream, flush=True)
        if notify:
            return
        until = monotonic() + 75
        while True:
            try:
                message = self.inbox.get(timeout=max(0, until - monotonic()))
            except Empty:
                raise Unavailable("Chrome 没有回应，请核对浏览器是否已开并允许连接") from None
            if message is None:
                raise Unavailable("Chrome DevTools MCP 已断开")
            if message.get("id") == self.number:
                result = message.get("result") or {}
                if "error" in message or result.get("isError"):
                    raise Unavailable("Chrome DevTools MCP 没完成 " + params.get("name", method))
                return result

    def initialize(self):
        self.request("initialize", dict(protocolVersion="2025-03-26", capabilities={},
                                         clientInfo=dict(name="my-ai-news", version="1")))
        self.request("notifications/initialized", {}, notify=True)
        tools = {t["name"]: t["inputSchema"].get("properties", {}) for t in self.request("tools/list", {})["tools"]}
        if not all("pageId" in tools.get(tool, {}) for tool in ("evaluate_script", "press_key", "close_page")):
            raise Unavailable("需要能按 pageId 指定标签页的 Chrome DevTools MCP")

    def call(self, name, **args):
        result = self.request("tools/call", dict(name=name, arguments=args))
        return "\n".join(piece["text"] for piece in result.get("content", []) if piece.get("type") == "text")

    def open(self, url):
        before = set(re.findall(r"(?m)^(\d+): ", self.call("list_pages")))
        if not before:
            raise Unavailable("请确认本机 Chrome 已打开并允许连接")
        out = self.call("new_page", url=url, background=True, timeout=45000)
        # Never guess which tab to operate if another tab was opened concurrently.
        matches = []
        for line in out.splitlines():
            n, _, label = line.partition(": ")
            if not n.isdigit() or n in before or not label.endswith(" [selected]"):
                continue
            label = label.removesuffix(" [selected]")
            if label == url or label.endswith(f"({url})"):
                matches.append(n)
        if len(matches) != 1:
            raise Unavailable("新标签页地址或编号无法确认，已停止操作")
        return Page(self, int(matches[0]), url)


class Page:
    def __init__(self, client, number, url):
        self.client, self.number, self.url = client, number, url

    def read(self, script):
        """Run only packaged readers on the exact ranking URL. Treat all returned data as untrusted."""
        fn = ("async () => {if(location.href !== " + json.dumps(self.url) + ") return {moved:true};"
              "return (" + script + ")();}")
        out = self.client.call("evaluate_script", pageId=self.number, function=fn, waitForStableDom=False)
        match = re.search(r"\x60{3}(?:json)?\s*(.*)\s*\x60{3}", out, re.S)
        if not match:
            raise Unavailable("Chrome 没有返回可校验的榜单")
        value = json.loads(match[1])
        if not isinstance(value, dict) or value.get("moved"):
            raise Unavailable("标签页地址已改变，停止读取")
        return value

    def close(self):
        self.read("() => ({})")  # An intervening navigation must not close a user's page.
        self.client.call("close_page", pageId=self.number)
