"""Candidate algorithm filtering (dedupe, cooldown, status, level overlap) and ranking."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def norm(s: str) -> str:
    return " ".join(s.lower().split())


def suggested_keys(
    state: dict[str, Any],
    cooldown_days: int = 90,
    now: datetime | None = None,
) -> set[str]:
    """Return normalized names/aliases blocked by status (learned/skipped) or active cooldown."""
    now = now or datetime.now(timezone.utc)
    blocked: set[str] = set()

    for item in state.get("suggested", []):
        status = (item.get("status") or "").lower()
        is_permanent_skip = status in {"learned", "skipped"}

        in_cooldown = False
        date_str = item.get("date")
        if date_str:
            try:
                prev_dt = datetime.fromisoformat(date_str.replace("Z", "+00:00"))
                if prev_dt.tzinfo is None:
                    prev_dt = prev_dt.replace(tzinfo=timezone.utc)
                in_cooldown = (now - prev_dt).days < int(cooldown_days)
            except ValueError:
                # Unparseable date: fail-safe by treating as blocked
                in_cooldown = True
        else:
            # Missing date on an existing suggestion: treat as blocked
            in_cooldown = True

        if is_permanent_skip or in_cooldown:
            blocked.add(norm(item.get("canonical_name", "")))
            blocked.update(norm(a) for a in item.get("aliases", []))

    blocked.discard("")
    return blocked


def candidates(
    catalog: list[dict[str, Any]],
    state: dict[str, Any],
    lo: int,
    hi: int,
    *,
    cooldown_days: int = 90,
    focus_tags: list[dict[str, Any]] | None = None,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Filter catalog by dedupe/cooldown/status/level overlap, then rank by weak-tag priority."""
    blocked = suggested_keys(state, cooldown_days=cooldown_days, now=now)
    out: list[dict[str, Any]] = []

    for entry in catalog:
        names = [entry["name"]] + list(entry.get("aliases", []))
        if any(norm(n) in blocked for n in names):
            continue
        if int(entry["level_min"]) <= int(hi) and int(entry["level_max"]) >= int(lo):
            out.append(entry)

    if not focus_tags:
        return out

    tag_rank = {item["tag"]: idx for idx, item in enumerate(focus_tags)}
    fallback_rank = len(focus_tags) + 1

    def sort_key(entry: dict[str, Any]) -> tuple[int, int, int, str]:
        e_tags = set(entry.get("tags", []))
        matched_ranks = [tag_rank[t] for t in e_tags if t in tag_rank]
        best_rank = min(matched_ranks) if matched_ranks else fallback_rank
        overlap_count = len(matched_ranks)
        # Prefer algorithms matching the highest-priority focus tag, then more weak tags,
        # then closer level_min to lo, then alphabetical name for determinism.
        return (best_rank, -overlap_count, abs(int(entry["level_min"]) - int(lo)), entry["name"])

    out.sort(key=sort_key)
    return out
