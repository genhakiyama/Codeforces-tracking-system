"""Blog discovery (Tavily Chinese CP blog research -> Codeforces blogs -> trusted docs) and HTML-to-Markdown extraction."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus, urljoin, urlparse

import requests
from bs4 import BeautifulSoup, NavigableString, Tag

logger = logging.getLogger(__name__)

CODEFORCES_BASE = "https://codeforces.com"
TAVILY_SEARCH_URL = "https://api.tavily.com/search"
DEFAULT_CHINESE_BLOG_DOMAINS = [
    "oi-wiki.org",
    "luogu.com.cn",
    "zhuanlan.zhihu.com",
    "cnblogs.com",
    "blog.csdn.net",
]


def used_blog_ids(state: dict[str, Any]) -> set[int]:
    """Extract all blog IDs already recorded in state/suggested_algorithms.json."""
    used: set[int] = set()
    for item in state.get("suggested", []):
        for bid in item.get("blog_ids", []):
            try:
                used.add(int(bid))
            except (TypeError, ValueError):
                continue
    return used


def used_blog_urls(state: dict[str, Any]) -> set[str]:
    """Extract all non-Codeforces blog URLs already recorded in state."""
    used: set[str] = set()
    for item in state.get("suggested", []):
        for u in item.get("blog_urls", []):
            if isinstance(u, str) and u.strip():
                used.add(u.strip().rstrip("/"))
    return used


def _normalize_cf_latex(text: str) -> str:
    """Convert Codeforces MathJax delimiters ($$$...$$$) to standard Markdown LaTeX."""
    text = re.sub(r"\${6}(.+?)\${6}", r"$$\1$$", text, flags=re.DOTALL)
    text = re.sub(r"\${3}(.+?)\${3}", r"$\1$", text, flags=re.DOTALL)
    return text


def _render_node(node: Any, base_url: str = CODEFORCES_BASE) -> str:
    if isinstance(node, NavigableString):
        return str(node)
    if not isinstance(node, Tag):
        return ""

    name = node.name.lower()
    if name in {"script", "style", "noscript"}:
        return ""

    if name == "pre":
        code_text = node.get_text()
        return f"\n\n```\n{code_text.strip()}\n```\n\n"

    if name == "code":
        if node.parent and node.parent.name and node.parent.name.lower() == "pre":
            return node.get_text()
        inline = node.get_text().strip()
        return f"`{inline}`" if inline else ""

    if name == "br":
        return "\n"

    if name == "a":
        href = (node.get("href") or "").strip()
        label = "".join(_render_node(c, base_url) for c in node.children).strip()
        if not href:
            return label
        full_url = urljoin(base_url, href)
        return f"[{label or full_url}]({full_url})"

    if name in {"h1", "h2", "h3", "h4"}:
        level = int(name[1])
        inner = "".join(_render_node(c, base_url) for c in node.children).strip()
        return f"\n\n{'#' * level} {inner}\n\n" if inner else ""

    if name == "li":
        inner = "".join(_render_node(c, base_url) for c in node.children).strip()
        return f"- {inner}\n" if inner else ""

    if name in {"ul", "ol"}:
        inner = "".join(_render_node(c, base_url) for c in node.children).strip()
        return f"\n\n{inner}\n\n" if inner else ""

    if name == "blockquote":
        inner = "".join(_render_node(c, base_url) for c in node.children).strip()
        quoted = "\n".join(f"> {line}" for line in inner.splitlines())
        return f"\n\n{quoted}\n\n" if inner else ""

    if name in {"p", "div", "section", "article"}:
        inner = "".join(_render_node(c, base_url) for c in node.children).strip()
        return f"\n\n{inner}\n\n" if inner else ""

    if name in {"strong", "b"}:
        inner = "".join(_render_node(c, base_url) for c in node.children).strip()
        return f"**{inner}**" if inner else ""

    if name in {"em", "i"}:
        inner = "".join(_render_node(c, base_url) for c in node.children).strip()
        return f"*{inner}*" if inner else ""

    return "".join(_render_node(c, base_url) for c in node.children)


def html_to_markdown(html: str, base_url: str = CODEFORCES_BASE) -> str:
    """Convert HTML into clean Markdown while preserving code blocks, LaTeX, and URLs."""
    if not html or not html.strip():
        return ""
    soup = BeautifulSoup(html, "html.parser")
    root = soup.select_one("div.ttypography") or soup.select_one("article") or soup.body or soup
    rendered = _render_node(root, base_url=base_url)
    rendered = _normalize_cf_latex(rendered)
    rendered = re.sub(r"\n{3,}", "\n\n", rendered)
    return rendered.strip()


def _fallback_doc_urls(algo: dict[str, Any], trusted_domains: list[str]) -> list[str]:
    """Build candidate fallback documentation URLs from catalog `doc_urls` or cp-algorithms/usaco search."""
    urls: list[str] = []
    for u in algo.get("doc_urls", []):
        if any(domain in u for domain in trusted_domains):
            urls.append(u)

    slug = re.sub(r"[^a-z0-9]+", "-", algo["name"].lower()).strip("-")
    if "cp-algorithms.com" in trusted_domains:
        urls.append(f"https://cp-algorithms.com/index.html?q={quote_plus(algo['name'])}")
    if "wiki.vnoi.info" in trusted_domains and slug:
        urls.append(f"https://wiki.vnoi.info/algo/data-structures/{slug}")
    return urls


def _domain_rank(url: str, domains: list[str]) -> int:
    """Return index of matching preferred domain (lower is higher priority), or len(domains)."""
    host = (urlparse(url).netloc or "").lower()
    for idx, d in enumerate(domains):
        if d.lower() in host:
            return idx
    return len(domains)


def _clean_tavily_content(raw: str, url: str) -> str:
    text = (raw or "").strip()
    if not text:
        return ""
    # If Tavily returned raw HTML, convert it cleanly to Markdown
    if "<html" in text.lower() or "<div" in text.lower() or "<p>" in text.lower():
        return html_to_markdown(text, base_url=url)
    text = _normalize_cf_latex(text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def search_chinese_blog_with_tavily(
    algo: dict[str, Any],
    cf_client: Any,
    state: dict[str, Any],
    topic_cfg: dict[str, Any],
    *,
    api_key: str | None = None,
    timeout: float = 20.0,
    cache_dir: str | Path | None = None,
    cache_ttl_hours: float = 168.0,
) -> dict[str, Any] | None:
    """Research and retrieve the best Chinese CP tutorial blog via Tavily Search API (with local cache)."""
    key = (api_key if api_key is not None else os.getenv("TAVILY_API_KEY", "")).strip()
    if not key:
        logger.debug("TAVILY_API_KEY not set; skipping Tavily Chinese blog research.")
        return None

    blog_cfg = topic_cfg["suggestion"]["learning_material"]["blog"]
    tavily_cfg = blog_cfg.get("tavily", {})
    if not tavily_cfg.get("enabled", True):
        return None

    chinese_domains = blog_cfg.get("chinese_domains") or DEFAULT_CHINESE_BLOG_DOMAINS
    skip_used = bool(blog_cfg.get("skip_used_blogs", True))
    used_urls = used_blog_urls(state) if skip_used else set()

    # Build query template from discovery config or default (use Chinese name if available)
    query_template = "{algorithm} 算法 详解 模板"
    for item in blog_cfg.get("discovery", []):
        if item.get("method") == "tavily_chinese_search" and item.get("query_template"):
            query_template = item["query_template"]
            break
    algo_query_name = f"{algo['zh_name']} {algo['name']}" if algo.get("zh_name") else algo["name"]
    query = query_template.format(algorithm=algo_query_name)

    # Local cache lookup (skip disk cache when test passes explicit api_key without cache_dir)
    effective_cache_dir: Path | None = None
    if cache_dir is not None:
        effective_cache_dir = Path(cache_dir)
    elif api_key is None and tavily_cfg.get("use_cache", True):
        runtime_cache = topic_cfg.get("runtime", {}).get("cache", {})
        effective_cache_dir = Path(runtime_cache.get("tavily_cache_dir", ".cache/tavily"))

    cache_path: Path | None = None
    data: dict[str, Any] | None = None
    if effective_cache_dir is not None:
        digest = hashlib.sha256(f"{query}||{','.join(chinese_domains)}".encode("utf-8")).hexdigest()[:16]
        cache_path = effective_cache_dir / f"{digest}.json"
        if cache_path.exists():
            try:
                age = time.time() - cache_path.stat().st_mtime
                if age <= float(cache_ttl_hours) * 3600.0:
                    cached = json.loads(cache_path.read_text(encoding="utf-8"))
                    if isinstance(cached, dict) and isinstance(cached.get("results"), list):
                        logger.info("Loaded Tavily results for '%s' from cache (%s).", algo["name"], cache_path)
                        data = cached
            except Exception as exc:
                logger.warning("Failed reading Tavily cache %s: %s", cache_path, exc)

    if data is None:
        payload: dict[str, Any] = {
            "api_key": key,
            "query": query,
            "search_depth": tavily_cfg.get("search_depth", "advanced"),
            "max_results": int(tavily_cfg.get("max_results", 5)),
            "include_domains": list(chinese_domains),
            "include_raw_content": bool(tavily_cfg.get("include_raw_content", True)),
        }

        try:
            resp = requests.post(TAVILY_SEARCH_URL, json=payload, timeout=timeout)
            resp.raise_for_status()
            data = resp.json()
        except Exception as exc:
            logger.warning("Tavily search failed for '%s': %s", algo["name"], exc)
            return None

        if cache_path is not None and isinstance(data, dict) and data.get("results"):
            try:
                cache_path.parent.mkdir(parents=True, exist_ok=True)
                cache_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            except Exception as exc:
                logger.warning("Failed writing Tavily cache %s: %s", cache_path, exc)

    results = data.get("results") or []
    if not results:
        logger.info("Tavily returned no Chinese blog results for '%s'.", algo["name"])
        return None

    # Sort by preferred Chinese CP domain order first, then highest Tavily relevance score
    ranked = sorted(
        results,
        key=lambda r: (
            _domain_rank(r.get("url", ""), chinese_domains),
            -float(r.get("score") or 0.0),
        ),
    )

    min_chars = int(tavily_cfg.get("min_content_chars", 300))
    for item in ranked:
        url = (item.get("url") or "").strip()
        if not url:
            continue
        if url.rstrip("/") in used_urls:
            logger.info("Skipping already-used Chinese blog URL %s for '%s'.", url, algo["name"])
            continue

        content_md = _clean_tavily_content(item.get("raw_content") or "", url)
        if len(content_md) < min_chars and cf_client is not None:
            try:
                html = cf_client.fetch_html(url)
                fetched_md = html_to_markdown(html, base_url=url)
                if len(fetched_md) > len(content_md):
                    content_md = fetched_md
            except Exception as exc:
                logger.debug("Direct fetch fallback failed for %s: %s", url, exc)

        if len(content_md) < min_chars:
            snippet = _clean_tavily_content(item.get("content") or "", url)
            if len(snippet) > len(content_md):
                content_md = snippet

        if len(content_md) < min_chars:
            continue

        host = (urlparse(url).netloc or "Chinese CP Blog").lower()
        logger.info("Selected Chinese blog via Tavily for '%s': %s", algo["name"], url)
        return {
            "id": None,
            "title": (item.get("title") or f"{algo['name']} — Chinese CP Tutorial").strip(),
            "author": host,
            "rating": None,
            "tags": algo.get("tags", []),
            "url": url,
            "content": content_md,
            "source": "chinese_blog",
            "language": "zh",
            "is_fallback_doc": False,
        }

    return None


def discover_blog_for_algorithm(
    algo: dict[str, Any],
    cf_client: Any,
    state: dict[str, Any],
    topic_cfg: dict[str, Any],
) -> dict[str, Any] | None:
    """Discover and retrieve the best tutorial blog: Chinese blog via Tavily -> Codeforces blog -> trusted docs."""
    sug_cfg = topic_cfg["suggestion"]
    lm_cfg = sug_cfg["learning_material"]
    blog_cfg = lm_cfg["blog"]
    sel_cfg = blog_cfg.get("selection", {})

    # 1. Prioritize Chinese CP blogs researched via Tavily when enabled
    if blog_cfg.get("prioritize_chinese", False):
        zh_blog = search_chinese_blog_with_tavily(algo, cf_client, state, topic_cfg)
        if zh_blog is not None:
            return zh_blog

    # 2. Codeforces blogs from catalog blog_ids
    skip_used = bool(blog_cfg.get("skip_used_blogs", True))
    min_rating = int(sel_cfg.get("min_blog_rating", 20))
    prefer_tags = {t.lower() for t in sel_cfg.get("prefer_tags", ["tutorial"])}
    used = used_blog_ids(state) if skip_used else set()

    candidates: list[dict[str, Any]] = []
    for raw_bid in algo.get("blog_ids", []):
        try:
            bid = int(raw_bid)
        except (TypeError, ValueError):
            continue
        if bid in used:
            logger.info("Skipping already-used blog %d for '%s'.", bid, algo["name"])
            continue
        try:
            entry = cf_client.blog_entry(bid)
        except Exception as exc:
            logger.warning("Failed fetching blog %d for '%s': %s", bid, algo["name"], exc)
            continue

        rating = int(entry.get("rating", 0))
        if rating < min_rating:
            logger.info("Skipping blog %d (rating %d < %d).", bid, rating, min_rating)
            continue

        content_md = html_to_markdown(entry.get("raw_html", ""), base_url=CODEFORCES_BASE)
        if not content_md:
            logger.info("Skipping blog %d (empty content).", bid)
            continue

        entry_tags = {t.lower() for t in entry.get("tags", [])}
        has_prefer_tag = bool(prefer_tags & entry_tags)
        candidates.append(
            {
                "id": bid,
                "title": entry.get("title", f"Blog {bid}"),
                "author": entry.get("author", "Unknown"),
                "rating": rating,
                "tags": entry.get("tags", []),
                "url": entry.get("url", f"{CODEFORCES_BASE}/blog/entry/{bid}"),
                "content": content_md,
                "is_fallback_doc": False,
                "_has_prefer_tag": has_prefer_tag,
            }
        )

    if candidates:
        candidates.sort(key=lambda b: (not b["_has_prefer_tag"], -b["rating"], b["id"]))
        best = dict(candidates[0])
        best.pop("_has_prefer_tag", None)
        return best

    # Fallback to trusted documentation domains when no suitable CF blog is available
    fallback_cfg = lm_cfg.get("fallback", {})
    if fallback_cfg.get("use_trusted_doc_domains", True):
        trusted = sug_cfg.get("trusted_doc_domains", [])
        for url in _fallback_doc_urls(algo, trusted):
            try:
                html = cf_client.fetch_html(url)
                content_md = html_to_markdown(html, base_url=url)
                if len(content_md) >= 200:
                    return {
                        "id": None,
                        "title": f"{algo['name']} — Reference Documentation",
                        "author": "Trusted Documentation",
                        "rating": None,
                        "tags": algo.get("tags", []),
                        "url": url,
                        "content": content_md,
                        "is_fallback_doc": True,
                    }
            except Exception as exc:
                logger.debug("Fallback doc fetch failed for %s: %s", url, exc)

    return None
