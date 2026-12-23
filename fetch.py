"""Polite page fetching, with an optional on-disk cache for local runs."""
import codecs
import hashlib
import os
import re
import time

import requests

USER_AGENT = "collectabi-data-updater (personal ticket log; https://github.com/Toddd12345232/collectabi-data)"
RETRY_WAIT = 10  # seconds before the one second try, when a site times out or has a server error
MAX_RETRIES = 10  # second tries per run, so a site that is down can't use up the 60-minute job


class FetchError(Exception):
    pass


def declared_encoding(content, header="", default="utf-8"):
    """The encoding the site says it uses (its header, else the page's own <meta>), else `default`.

    michieki.jp went from Shift_JIS to UTF-8 in late November 2026 without changing anything else, and every page read
    as Shift_JIS came out garbled. So what the page says now always wins over what we expect.
    """
    head = content[:2048].decode("ascii", errors="ignore")
    for text in (header or "", head):
        m = re.search(r"""charset=["']?([\w-]+)""", text, re.I)
        if not m:
            continue
        name = m.group(1).lower()
        if name in ("shift_jis", "shift-jis", "sjis", "x-sjis", "windows-31j"):
            return "cp932"   # Windows' Shift_JIS, which also has ① and other extra characters
        try:
            return codecs.lookup(name).name
        except LookupError:
            pass
    return default


class Fetcher:
    def __init__(self, cache_dir=None, delay=1.0):
        self.cache_dir = cache_dir
        self.delay = delay
        self._last = 0.0
        self._retries_left = MAX_RETRIES
        self.session = requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        if cache_dir:
            os.makedirs(cache_dir, exist_ok=True)

    def _cache_path(self, url):
        return os.path.join(self.cache_dir, hashlib.sha1(url.encode("utf-8")).hexdigest())

    def get(self, url, encoding="utf-8"):
        if self.cache_dir and os.path.exists(self._cache_path(url)):
            with open(self._cache_path(url), "rb") as f:
                content = f.read()
            return content.decode(declared_encoding(content, "", encoding), errors="replace")
        try:
            res = self._request(url)
            problem = f"HTTP {res.status_code}" if res.status_code != 200 else None
            hiccup = res.status_code >= 500
        except requests.RequestException as e:
            problem, hiccup = str(e), True
        if hiccup and self._retries_left > 0:
            self._retries_left -= 1
            time.sleep(RETRY_WAIT)
            try:
                res = self._request(url)
            except requests.RequestException as e:
                raise FetchError(f"{url}: {e} (tried twice)") from e
            problem = f"HTTP {res.status_code} (tried twice)" if res.status_code != 200 else None
        if problem:
            raise FetchError(f"{url}: {problem}")
        if self.cache_dir:
            with open(self._cache_path(url), "wb") as f:
                f.write(res.content)
        header = getattr(res, "headers", {}).get("Content-Type", "")
        return res.content.decode(declared_encoding(res.content, header, encoding), errors="replace")

    def _request(self, url):
        wait = self.delay - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        try:
            return self.session.get(url, timeout=30)
        finally:
            self._last = time.monotonic()
