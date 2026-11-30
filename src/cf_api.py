"""Codeforces API client with rate limiting, retries, and local file caching."""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any

import requests
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

BASE = "https://codeforces.com/api"
BLOG_PAGE_TEMPLATE = "https://codeforces.com/blog/entry/{blog_id}"


class CF:
    def __init__(
        self,
        delay: float = 2.0,
        timeout: float = 20.0,
        retries: int = 3,
        problemset_cache_file: str | Path = ".cache/problemset.json",
        problemset_ttl_hours: float = 24.0,
        blogs_cache_dir: str | Path = ".cache/blogs",
    ) -> None:
        self.delay = float(delay)
        self.timeout = float(timeout)
        self.retries = int(retries)
        self.problemset_cache_file = Path(problemset_cache_file)
        self.problemset_ttl_seconds = float(problemset_ttl_hours) * 3600.0
        self.blogs_cache_dir = Path(blogs_cache_dir)
        self._session = requests.Session()
        self._session.headers.update({"User-Agent": "AutoLoopAndJudging-CFTracker/1.0"})

    @classmethod
    def from_config(cls, topic_cfg: dict[str, Any]) -> "CF":
        runtime = topic_cfg.get("runtime", {})
        cache = runtime.get("cache", {})
        return cls(
            delay=runtime.get("request_delay_seconds", 2),
            timeout=runtime.get("timeout_seconds", 20),
            retries=runtime.get("max_retries", 3),
            problemset_cache_file=cache.get("problemset_cache_file", ".cache/problemset.json"),
            problemset_ttl_hours=cache.get("problemset_ttl_hours", 24),
            blogs_cache_dir=cache.get("blogs_cache_dir", ".cache/blogs"),
        )

    def call(self, method: str, **params: Any) -> Any:
        for attempt in range(self.retries):
            try:
                if self.delay > 0:
                    time.sleep(self.delay)
                r = self._session.get(f"{BASE}/{method}", params=params, timeout=self.timeout)
                r.raise_for_status()
                data = r.json()
                if data.get("status") == "OK":
                    return data["result"]
                raise RuntimeError(data.get("comment", "Codeforces API error"))
            except Exception as exc:
                logger.warning(
                    "CF API call '%s' failed (attempt %d/%d): %s",
                    method,
                    attempt + 1,
                    self.retries,
                    exc,
                )
                if attempt == self.retries - 1:
                    raise
                time.sleep((2**attempt) * 2)

    def fetch_html(self, url: str) -> str:
        """Fetch an HTML page with retries and polite delay."""
        for attempt in range(self.retries):
            try:
                if self.delay > 0:
                    time.sleep(self.delay)
                r = self._session.get(url, timeout=self.timeout)
                r.raise_for_status()
                return r.text
            except Exception as exc:
                logger.warning(
                    "HTML fetch '%s' failed (attempt %d/%d): %s",
                    url,
                    attempt + 1,
                    self.retries,
                    exc,
                )
                if attempt == self.retries - 1:
                    raise
                time.sleep((2**attempt) * 2)
        return ""

    def user_info(self, handle: str) -> dict[str, Any]:
        return self.call("user.info", handles=handle)[0]

    def user_rating(self, handle: str) -> list[dict[str, Any]]:
        """Fetch user rating history (`user.rating`)."""
        return self.call("user.rating", handle=handle)

    def all_submissions(self, handle: str, page: int = 500, max_pages: int = 10) -> list[dict[str, Any]]:
        subs: list[dict[str, Any]] = []
        start = 1  # Codeforces 1-indexed "from"
        for _ in range(max_pages):
            part = self.call("user.status", handle=handle, **{"from": start, "count": page})
            subs.extend(part)
            if len(part) < page:
                break
            start += page
        return subs

    def problemset(self, use_cache: bool = True) -> list[dict[str, Any]]:
        """Fetch Codeforces problemset, using `.cache/problemset.json` within TTL."""
        if use_cache and self.problemset_cache_file.exists():
            try:
                age = time.time() - self.problemset_cache_file.stat().st_mtime
                if age <= self.problemset_ttl_seconds:
                    with self.problemset_cache_file.open("r", encoding="utf-8") as f:
                        cached = json.load(f)
                    if isinstance(cached, list) and cached:
                        logger.info("Loaded %d problems from cache (%s).", len(cached), self.problemset_cache_file)
                        return cached
            except Exception as exc:
                logger.warning("Failed reading problemset cache: %s", exc)

        problems = self.call("problemset.problems")["problems"]
        if use_cache:
            try:
                self.problemset_cache_file.parent.mkdir(parents=True, exist_ok=True)
                with self.problemset_cache_file.open("w", encoding="utf-8") as f:
                    json.dump(problems, f, ensure_ascii=False)
            except Exception as exc:
                logger.warning("Failed writing problemset cache: %s", exc)
        return problems

    def blog_entry(self, blog_id: int, use_cache: bool = True, fetch_body: bool = True) -> dict[str, Any]:
        """Fetch Codeforces blog metadata via API + optional HTML body, cached in `.cache/blogs/{id}.json`."""
        blog_id = int(blog_id)
        cache_path = self.blogs_cache_dir / f"{blog_id}.json"

        if use_cache and cache_path.exists():
            try:
                with cache_path.open("r", encoding="utf-8") as f:
                    cached = json.load(f)
                if isinstance(cached, dict) and cached.get("id") == blog_id:
                    if not fetch_body or cached.get("raw_html"):
                        logger.info("Loaded blog %d from cache (%s).", blog_id, cache_path)
                        return cached
            except Exception as exc:
                logger.warning("Failed reading blog cache %s: %s", cache_path, exc)

        entry = self.call("blogEntry.view", blogEntryId=blog_id)
        raw_title = entry.get("title", "")
        clean_title = BeautifulSoup(raw_title, "html.parser").get_text(" ", strip=True)
        url = BLOG_PAGE_TEMPLATE.format(blog_id=blog_id)

        raw_html = entry.get("content") or ""
        if fetch_body and not raw_html:
            try:
                page_html = self.fetch_html(url)
                soup = BeautifulSoup(page_html, "html.parser")
                body_node = soup.select_one("div.ttypography")
                raw_html = str(body_node) if body_node else ""
            except Exception as exc:
                logger.warning("Could not fetch HTML body for blog %d: %s", blog_id, exc)

        result = {
            "id": blog_id,
            "title": clean_title,
            "author": entry.get("authorHandle", "Unknown"),
            "rating": entry.get("rating", 0),
            "tags": entry.get("tags", []),
            "creation_time": entry.get("creationTimeSeconds", 0),
            "url": url,
            "raw_html": raw_html,
        }

        if use_cache:
            try:
                self.blogs_cache_dir.mkdir(parents=True, exist_ok=True)
                with cache_path.open("w", encoding="utf-8") as f:
                    json.dump(result, f, ensure_ascii=False, indent=2)
            except Exception as exc:
                logger.warning("Failed writing blog cache %s: %s", cache_path, exc)

        return result
