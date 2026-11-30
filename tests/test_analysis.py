"""Offline unit tests for src/analysis.py."""

from __future__ import annotations

import json
from pathlib import Path

from src.analysis import (
    apply_stagnation,
    compute_window,
    is_stagnant,
    lookback_metrics,
    rank_focus_tags,
    resolve_band,
    select_problems,
    solved_set,
    tag_stats,
)

ROOT = Path(__file__).resolve().parent.parent
TOPIC_CFG = json.loads((ROOT / "config/topic.json").read_text(encoding="utf-8"))


def test_solved_set_and_tag_stats_ignore_verdicts() -> None:
    subs = [
        {"verdict": "OK", "creationTimeSeconds": 1000, "problem": {"contestId": 100, "index": "A", "tags": ["dp"]}},
        {"verdict": "WRONG_ANSWER", "creationTimeSeconds": 2000, "problem": {"contestId": 100, "index": "B", "tags": ["dp", "math"]}},
        {"verdict": "COMPILATION_ERROR", "creationTimeSeconds": 3000, "problem": {"contestId": 100, "index": "C", "tags": ["dp"]}},
        {"verdict": "SKIPPED", "creationTimeSeconds": 4000, "problem": {"contestId": 100, "index": "D", "tags": ["math"]}},
    ]
    assert solved_set(subs) == {(100, "A")}

    stats = tag_stats(subs, TOPIC_CFG["tracking"]["ignore_verdicts_for_wa_rate"])
    assert stats["dp"] == {"attempts": 2, "wrong": 1, "last_ts": 2000}
    assert stats["math"] == {"attempts": 1, "wrong": 1, "last_ts": 2000}


def test_compute_window_in_bounds_and_fallback() -> None:
    tier3 = TOPIC_CFG["suggestion"]["difficulty_tiers"]["tier_3"]
    bounds = TOPIC_CFG["suggestion"]["problem_rating_bounds"]

    # Rating 1900 -> [2100, 2400], inside [2000, 3500]
    assert compute_window(1900, tier3, bounds) == (2100, 2400)

    # Rating 1200 -> [1400, 1700], completely below bounds [2000, 3500] -> fallback to bounds
    assert compute_window(1200, tier3, bounds) == (2000, 3500)

    # Rating 3400 -> [3600, 3900], completely above bounds -> fallback to bounds
    assert compute_window(3400, tier3, bounds) == (2000, 3500)

    # Rating 1700 -> [1900, 2200], partially overlaps -> clamped to [2000, 2200]
    assert compute_window(1700, tier3, bounds) == (2000, 2200)


def test_resolve_band_and_stagnation() -> None:
    bands = TOPIC_CFG["adaptive"]["bands"]
    bounds = TOPIC_CFG["suggestion"]["problem_rating_bounds"]

    assert resolve_band(900, bands)["name"] == "newbie"
    assert resolve_band(1750, bands)["name"] == "expert"
    assert resolve_band(2200, bands)["name"] == "candidate"

    now_ts = 1_700_000_000.0
    old_sub = [{"verdict": "OK", "creationTimeSeconds": now_ts - 40 * 86400, "problem": {"contestId": 1, "index": "A", "tags": ["dp"]}}]
    recent_sub = [{"verdict": "OK", "creationTimeSeconds": now_ts - 5 * 86400, "problem": {"contestId": 2, "index": "A", "tags": ["dp"]}}]

    assert is_stagnant([], old_sub, no_progress_days=30, now_ts=now_ts) is True
    assert is_stagnant([], recent_sub, no_progress_days=30, now_ts=now_ts) is False
    assert apply_stagnation(2200, 2500, bounds, stagnant=True) == (2100, 2400)
    assert apply_stagnation(2000, 2200, bounds, stagnant=True) == (2000, 2100)
    assert apply_stagnation(2200, 2500, bounds, stagnant=False) == (2200, 2500)


def test_lookback_metrics() -> None:
    now_ts = 1_700_000_000.0
    subs = [
        {"verdict": "OK", "creationTimeSeconds": now_ts - 3600, "problem": {"contestId": 1, "index": "A", "rating": 2100, "tags": ["dp"]}},
        {"verdict": "WRONG_ANSWER", "creationTimeSeconds": now_ts - 7200, "problem": {"contestId": 1, "index": "B", "rating": 2300, "tags": ["dp"]}},
        {"verdict": "OK", "creationTimeSeconds": now_ts - 72 * 3600, "problem": {"contestId": 1, "index": "C", "rating": 1800, "tags": ["math"]}},
    ]
    ratings = [
        {"ratingUpdateTimeSeconds": now_ts - 3600, "oldRating": 1800, "newRating": 1850},
    ]
    m = lookback_metrics(subs, ratings, lookback_hours=48, ignore_verdicts=["COMPILATION_ERROR"], now_ts=now_ts)
    assert m["new_submissions"] == 2
    assert m["accepted_count"] == 1
    assert m["wrong_answer_rate"] == 0.5
    assert m["avg_problem_rating"] == 2100.0
    assert m["rating_change"] == 50


def test_rank_focus_tags_priority_order() -> None:
    now_ts = 1_700_000_000.0
    stats = {
        "dp": {"attempts": 5, "wrong": 3, "last_ts": int(now_ts - 86400)},  # 60% WA -> high_wa_rate
        "trees": {"attempts": 4, "wrong": 1, "last_ts": int(now_ts - 45 * 86400)},  # 25% WA, 45d old -> stale_tag
        "math": {"attempts": 4, "wrong": 0, "last_ts": int(now_ts - 2 * 86400)},  # healthy
    }
    ranked = rank_focus_tags(
        stats,
        catalog_tags={"dp", "trees", "math", "flows"},
        focus_priority=TOPIC_CFG["suggestion"]["focus_priority"],
        now_ts=now_ts,
    )
    assert [(r["tag"], r["rule"]) for r in ranked] == [
        ("dp", "high_wa_rate"),
        ("flows", "never_tried"),
        ("trees", "stale_tag"),
    ]


def test_select_problems_filtering_and_fallback_expansion() -> None:
    tier3 = TOPIC_CFG["suggestion"]["difficulty_tiers"]["tier_3"]
    bounds = TOPIC_CFG["suggestion"]["problem_rating_bounds"]
    pfilter = TOPIC_CFG["suggestion"]["problem_filter"]

    algo = {"name": "Digit DP", "tags": ["dp"]}
    solved = {(10, "A")}
    problemset = [
        {"contestId": 10, "index": "A", "name": "Solved", "rating": 2200, "tags": ["dp"]},
        {"contestId": 10, "index": "B", "name": "Unrated", "tags": ["dp"]},
        {"contestId": 10, "index": "C", "name": "Special", "rating": 2200, "tags": ["dp", "*special"]},
        {"contestId": 10, "index": "D", "name": "InWindow", "rating": 2200, "tags": ["dp"]},
        {"contestId": 11, "index": "E", "name": "Expanded1", "rating": 2050, "tags": ["dp"]},
        {"contestId": 12, "index": "F", "name": "Expanded2", "rating": 2450, "tags": ["dp"]},
    ]

    picked, meta = select_problems(
        algo=algo,
        problemset=problemset,
        solved_keys=solved,
        lo=2150,
        hi=2300,
        tier=tier3,
        bounds=bounds,
        problem_filter=pfilter,
        target_count=3,
        min_count=1,
    )
    assert len(picked) == 3
    assert [p["rating"] for p in picked] == [2050, 2200, 2450]
    assert meta["expansions_used"] == 2
    assert meta["meets_min_count"] is True
