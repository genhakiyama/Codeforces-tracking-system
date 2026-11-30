"""Codeforces blog discovery, filtering, HTML-to-Markdown extraction, and trusted-doc fallback."""

from __future__ import annotations

import logging
import re
from typing import Any
from urllib.parse import quote_plus, urljoin

from bs4 import BeautifulSoup, NavigableString, Tag

logger = logging.getLogger(__name__)

CODEFORCES_BASE = "https://codeforces.com"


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


def discover_blog_for_algorithm(
    algo: dict[str, Any],
    cf_client: Any,
    state: dict[str, Any],
    topic_cfg: dict[str, Any],
) -> dict[str, Any] | None:
    """Discover and retrieve the best Codeforces blog for an algorithm, or fall back to trusted docs."""
    sug_cfg = topic_cfg["suggestion"]
    lm_cfg = sug_cfg["learning_material"]
    blog_cfg = lm_cfg["blog"]
    sel_cfg = blog_cfg.get("selection", {})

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
