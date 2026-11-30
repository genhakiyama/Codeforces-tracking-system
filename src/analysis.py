"""Analysis of Codeforces submissions, rating trends, focus tags, and problem selection."""

from __future__ import annotations

import time
from collections import defaultdict
from typing import Any


def solved_set(subs: list[dict[str, Any]]) -> set[tuple[int | None, str]]:
    """Return the set of (contestId, index) pairs solved with verdict OK."""
    return {
        (s["problem"].get("contestId"), s["problem"]["index"])
        for s in subs
        if s.get("verdict") == "OK" and "problem" in s
    }


def attempted_set(subs: list[dict[str, Any]]) -> set[tuple[int | None, str]]:
    """Return the set of all (contestId, index) pairs attempted."""
    return {
        (s["problem"].get("contestId"), s["problem"]["index"])
        for s in subs
        if "problem" in s
    }   


def tag_stats(
    subs: list[dict[str, Any]],
    ignore_verdicts: list[str] | set[str],
) -> dict[str, dict[str, int]]:
    """Aggregate attempts, wrong submissions, and last submission timestamp per tag."""
    ignored = set(ignore_verdicts)
    st: dict[str, dict[str, int]] = defaultdict(lambda: {"attempts": 0, "wrong": 0, "last_ts": 0})
    for s in subs:
        v = s.get("verdict")
        if v in ignored:
            continue
        ts = int(s.get("creationTimeSeconds", 0))
        for tag in s.get("problem", {}).get("tags", []):
            d = st[tag]
            d["attempts"] += 1
            d["wrong"] += int(v != "OK")
            d["last_ts"] = max(d["last_ts"], ts)
    return dict(st)


def compute_window(
    rating: int,
    tier: dict[str, Any],
    bounds: dict[str, Any],
) -> tuple[int, int]:
    """Compute target difficulty window [lo, hi] clamped to problem_rating_bounds."""
    lo = int(rating) + int(tier["min_offset"])
    hi = int(rating) + int(tier["max_offset"])
    b_min = int(bounds["min"])
    b_max = int(bounds["max"])
    if hi < b_min or lo > b_max:  # on_window_outside_bounds = use_bounds
        return b_min, b_max
    return max(lo, b_min), min(hi, b_max)


def resolve_band(rating: int, bands: list[dict[str, Any]]) -> dict[str, Any]:
    """Resolve the adaptive rating band for a given rating."""
    for band in bands:
        if int(band["min"]) <= int(rating) <= int(band["max"]):
            return band
    if rating < int(bands[0]["min"]):
        return bands[0]
    return bands[-1]


def lookback_metrics(
    subs: list[dict[str, Any]],
    rating_history: list[dict[str, Any]],
    lookback_hours: float = 48.0,
    ignore_verdicts: list[str] | set[str] | None = None,
    now_ts: float | None = None,
) -> dict[str, Any]:
    """Compute recent lookback metrics defined in config/topic.json."""
    now_ts = time.time() if now_ts is None else float(now_ts)
    cutoff = now_ts - float(lookback_hours) * 3600.0
    ignored = set(ignore_verdicts or [])

    recent = [s for s in subs if float(s.get("creationTimeSeconds", 0)) >= cutoff]
    accepted = [s for s in recent if s.get("verdict") == "OK"]
    counted = [s for s in recent if s.get("verdict") not in ignored]
    wrong_count = sum(1 for s in counted if s.get("verdict") != "OK")
    wa_rate = round(wrong_count / len(counted), 4) if counted else 0.0

    rated_problems = [
        int(s["problem"]["rating"])
        for s in accepted
        if s.get("problem", {}).get("rating") is not None
    ]
    avg_problem_rating = round(sum(rated_problems) / len(rated_problems), 1) if rated_problems else None

    rating_change = 0
    for rc in rating_history:
        if float(rc.get("ratingUpdateTimeSeconds", 0)) >= cutoff:
            rating_change += int(rc.get("newRating", 0)) - int(rc.get("oldRating", 0))

    tag_dist: dict[str, int] = defaultdict(int)
    for s in recent:
        for t in s.get("problem", {}).get("tags", []):
            tag_dist[t] += 1

    return {
        "lookback_hours": lookback_hours,
        "new_submissions": len(recent),
        "accepted_count": len(accepted),
        "wrong_answer_rate": wa_rate,
        "avg_problem_rating": avg_problem_rating,
        "rating_change": rating_change,
        "tag_distribution": dict(sorted(tag_dist.items(), key=lambda kv: (-kv[1], kv[0]))),
    }


def is_stagnant(
    rating_history: list[dict[str, Any]],
    subs: list[dict[str, Any]],
    no_progress_days: int = 30,
    now_ts: float | None = None,
) -> bool:
    """Return True if user had no positive rating gain and no accepted submissions in `no_progress_days`."""
    now_ts = time.time() if now_ts is None else float(now_ts)
    cutoff = now_ts - int(no_progress_days) * 86400.0

    recent_rating_gain = any(
        float(rc.get("ratingUpdateTimeSeconds", 0)) >= cutoff
        and int(rc.get("newRating", 0)) > int(rc.get("oldRating", 0))
        for rc in rating_history
    )
    if recent_rating_gain:
        return False

    recent_accepted = any(
        float(s.get("creationTimeSeconds", 0)) >= cutoff and s.get("verdict") == "OK"
        for s in subs
    )
    return not recent_accepted


def apply_stagnation(
    lo: int,
    hi: int,
    bounds: dict[str, Any],
    stagnant: bool,
    action: str = "lower_window_by_100",
) -> tuple[int, int]:
    """Adjust difficulty window when stagnation is detected."""
    if not stagnant:
        return lo, hi
    if action == "lower_window_by_100":
        b_min = int(bounds["min"])
        b_max = int(bounds["max"])
        new_lo = max(b_min, lo - 100)
        new_hi = max(new_lo, min(b_max, hi - 100))
        return new_lo, new_hi
    return lo, hi


def rank_focus_tags(
    stats: dict[str, dict[str, int]],
    catalog_tags: set[str] | list[str],
    focus_priority: list[dict[str, Any]],
    now_ts: float | None = None,
) -> list[dict[str, Any]]:
    """Rank weak/focus tags according to the ordered focus_priority rules in config/topic.json."""
    now_ts = time.time() if now_ts is None else float(now_ts)
    all_tags = sorted(set(catalog_tags) | set(stats.keys()))
    seen: set[str] = set()
    ranked: list[dict[str, Any]] = []

    for rule_cfg in focus_priority:
        rule = rule_cfg["rule"]
        label = rule_cfg.get("label", rule)
        matched: list[tuple[float, str, dict[str, Any]]] = []

        if rule == "high_wa_rate":
            min_attempts = int(rule_cfg.get("min_attempts", 3))
            wa_threshold = float(rule_cfg.get("wa_threshold", 0.4))
            for tag in all_tags:
                if tag in seen:
                    continue
                d = stats.get(tag)
                if not d or d["attempts"] < min_attempts:
                    continue
                wa_rate = d["wrong"] / d["attempts"]
                if wa_rate >= wa_threshold:
                    metrics = {
                        "attempts": d["attempts"],
                        "wrong": d["wrong"],
                        "wa_rate": round(wa_rate, 4),
                        "last_ts": d["last_ts"],
                    }
                    # Higher WA rate first, then more attempts
                    matched.append((-wa_rate - d["attempts"] * 1e-6, tag, metrics))

        elif rule == "never_tried":
            for tag in sorted(set(catalog_tags)):
                if tag in seen:
                    continue
                d = stats.get(tag)
                if not d or d["attempts"] == 0:
                    metrics = {"attempts": 0, "wrong": 0, "wa_rate": 0.0, "last_ts": 0}
                    matched.append((0.0, tag, metrics))

        elif rule == "stale_tag":
            inactive_days = int(rule_cfg.get("inactive_days", 30))
            for tag in all_tags:
                if tag in seen:
                    continue
                d = stats.get(tag)
                if not d or d["attempts"] == 0 or d["last_ts"] <= 0:
                    continue
                days_since = (now_ts - d["last_ts"]) / 86400.0
                if days_since >= inactive_days:
                    wa_rate = d["wrong"] / d["attempts"]
                    metrics = {
                        "attempts": d["attempts"],
                        "wrong": d["wrong"],
                        "wa_rate": round(wa_rate, 4),
                        "days_since_last": round(days_since, 1),
                        "last_ts": d["last_ts"],
                    }
                    # Most stale first
                    matched.append((-days_since, tag, metrics))

        matched.sort(key=lambda item: (item[0], item[1]))
        for _, tag, metrics in matched:
            seen.add(tag)
            ranked.append(
                {
                    "tag": tag,
                    "rule": rule,
                    "label": label,
                    "metrics": metrics,
                }
            )

    return ranked


def select_problems(
    algo: dict[str, Any],
    problemset: list[dict[str, Any]],
    solved_keys: set[tuple[int | None, str]],
    lo: int,
    hi: int,
    tier: dict[str, Any],
    bounds: dict[str, Any],
    problem_filter: dict[str, Any],
    target_count: int = 3,
    min_count: int = 1,
    attempted_keys: set[tuple[int | None, str]] | None = None,
    url_template: str = "https://codeforces.com/problemset/problem/{contestId}/{index}",
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Select unsolved, rated problems for an algorithm with fallback window expansion."""
    algo_tags = set(algo.get("tags", []))
    exclude_solved = bool(problem_filter.get("exclude_solved", True))
    exclude_attempted = bool(problem_filter.get("exclude_attempted_unsolved", False))
    require_rating = bool(problem_filter.get("require_rating", True))
    exclude_tags = set(problem_filter.get("exclude_tags", ["*special"]))

    b_min = int(bounds["min"])
    b_max = int(bounds["max"])
    fallback_step = int(tier.get("fallback_step", 100))
    max_expansions = int(tier.get("max_expansions", 2))

    # Pre-filter eligible problems matching the algorithm's tags
    eligible: list[dict[str, Any]] = []
    for p in problemset:
        contest_id = p.get("contestId")
        index = p.get("index", "")
        if contest_id is None or not index:
            continue
        key = (contest_id, index)
        if exclude_solved and key in solved_keys:
            continue
        if exclude_attempted and attempted_keys and key in attempted_keys:
            continue
        rating = p.get("rating")
        if require_rating and rating is None:
            continue
        p_tags = set(p.get("tags", []))
        if exclude_tags & p_tags:
            continue
        if not (algo_tags & p_tags):
            continue
        eligible.append(p)

    cur_lo, cur_hi = int(lo), int(hi)
    expansions_used = 0
    matched: list[dict[str, Any]] = []

    for exp in range(max_expansions + 1):
        expansions_used = exp
        matched = [
            p
            for p in eligible
            if p.get("rating") is not None and cur_lo <= int(p["rating"]) <= cur_hi
        ]
        if len(matched) >= target_count:
            break
        if exp < max_expansions:
            cur_lo = max(b_min, cur_lo - fallback_step)
            cur_hi = min(b_max, cur_hi + fallback_step)

    # Prefer problems matching more algorithm tags and newer contests, then sort by rising rating
    matched.sort(
        key=lambda p: (
            -len(algo_tags & set(p.get("tags", []))),
            -int(p.get("contestId", 0)),
            int(p.get("rating", 0)),
        )
    )
    chosen = matched[:target_count]
    chosen.sort(key=lambda p: (int(p.get("rating", 0)), int(p.get("contestId", 0)), p.get("index", "")))

    formatted = [
        {
            "contestId": p["contestId"],
            "index": p["index"],
            "name": p.get("name", f"{p['contestId']}{p['index']}"),
            "rating": p.get("rating"),
            "tags": p.get("tags", []),
            "url": url_template.format(contestId=p["contestId"], index=p["index"]),
        }
        for p in chosen
    ]

    meta = {
        "initial_window": [int(lo), int(hi)],
        "final_window": [cur_lo, cur_hi],
        "expansions_used": expansions_used,
        "meets_min_count": len(formatted) >= min_count,
    }
    return formatted, meta
