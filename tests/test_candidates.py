"""Offline unit tests for src/candidates.py."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from src.candidates import candidates


SAMPLE_CATALOG = [
    {
        "name": "Digit DP",
        "aliases": ["dp chữ số"],
        "tags": ["dp", "math"],
        "level_min": 2000,
        "level_max": 2600,
        "blog_ids": [],
    },
    {
        "name": "Interval DP",
        "aliases": ["range dp"],
        "tags": ["dp"],
        "level_min": 2000,
        "level_max": 2600,
        "blog_ids": [],
    },
    {
        "name": "Maximum Flow (Dinic)",
        "aliases": ["dinic", "max flow"],
        "tags": ["flows", "graphs"],
        "level_min": 2200,
        "level_max": 2900,
        "blog_ids": [],
    },
    {
        "name": "Matroid Intersection",
        "aliases": ["matroid"],
        "tags": ["greedy", "graphs"],
        "level_min": 3200,
        "level_max": 3500,
        "blog_ids": [],
    },
]


def test_candidates_alias_dedupe_cooldown_and_status() -> None:
    now = datetime(2026, 11, 30, tzinfo=timezone.utc)
    state = {
        "handle": "Raiden_Shougun",
        "suggested": [
            # Matched by alias within 90d cooldown -> excluded
            {
                "canonical_name": "Something Else",
                "aliases": ["DP chữ số"],
                "blog_ids": [],
                "date": (now - timedelta(days=15)).date().isoformat(),
                "status": "suggested",
            },
            # Past 90d cooldown, but status is learned -> permanently excluded
            {
                "canonical_name": "Interval DP",
                "aliases": [],
                "blog_ids": [],
                "date": (now - timedelta(days=200)).date().isoformat(),
                "status": "learned",
            },
            # Past 90d cooldown and status is suggested -> eligible again!
            {
                "canonical_name": "Maximum Flow (Dinic)",
                "aliases": ["dinic"],
                "blog_ids": [],
                "date": (now - timedelta(days=120)).date().isoformat(),
                "status": "suggested",
            },
        ],
    }

    res = candidates(SAMPLE_CATALOG, state, lo=2000, hi=2600, cooldown_days=90, now=now)
    names = [c["name"] for c in res]
    assert "Digit DP" not in names
    assert "Interval DP" not in names
    assert "Maximum Flow (Dinic)" in names
    # Level [3200, 3500] does not overlap [2000, 2600]
    assert "Matroid Intersection" not in names


def test_candidates_ranked_by_focus_tag_priority() -> None:
    now = datetime(2026, 11, 30, tzinfo=timezone.utc)
    empty_state = {"handle": "Raiden_Shougun", "suggested": []}
    focus_tags = [
        {"tag": "flows", "rule": "high_wa_rate", "label": "high wa", "metrics": {}},
        {"tag": "dp", "rule": "never_tried", "label": "never tried", "metrics": {}},
        {"tag": "math", "rule": "stale_tag", "label": "stale", "metrics": {}},
    ]

    res = candidates(SAMPLE_CATALOG, empty_state, lo=2000, hi=2600, focus_tags=focus_tags, now=now)
    names = [c["name"] for c in res]
    # Maximum Flow matches top-priority tag 'flows' -> first
    assert names[0] == "Maximum Flow (Dinic)"
    # Digit DP matches both 'dp' and 'math' -> ahead of Interval DP (only 'dp')
    assert names[1] == "Digit DP"
    assert names[2] == "Interval DP"


def test_candidates_prioritize_paper_algorithms() -> None:
    now = datetime(2026, 11, 30, tzinfo=timezone.utc)
    empty_state = {"handle": "Raiden_Shougun", "suggested": []}
    catalog = [
        *SAMPLE_CATALOG,
        {
            "name": "Cat Tree (Divide & Conquer Sparse Table)",
            "zh_name": "猫树",
            "origin": "chinese_paper",
            "paper_ref": {"title": "猫树", "author": "immortalCO", "year": 2018, "venue": "Chinese OI", "url": "https://oi-wiki.org/ds/cat-tree/"},
            "aliases": ["cat tree"],
            "tags": ["data structures"],
            "level_min": 2100,
            "level_max": 2800,
            "blog_ids": [],
        },
    ]
    focus_tags = [{"tag": "flows", "rule": "high_wa_rate", "label": "high wa", "metrics": {}}]

    res = candidates(
        catalog,
        empty_state,
        lo=2000,
        hi=2600,
        focus_tags=focus_tags,
        prioritize_paper_algorithms=True,
        now=now,
    )
    assert res[0]["name"] == "Cat Tree (Divide & Conquer Sparse Table)"
