"""Offline unit tests for src/llm.py pre-checks, rubric scoring, revision loop, and failover."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from src.llm import (
    LLMClient,
    ProviderConfig,
    compute_weighted_total,
    decide,
    run_pre_checks,
    write_and_judge_suggestion,
)

ROOT = Path(__file__).resolve().parent.parent
TOPIC_CFG = json.loads((ROOT / "config/topic.json").read_text(encoding="utf-8"))
RUBRIC = json.loads((ROOT / "config/rubric.json").read_text(encoding="utf-8"))
CATALOG = json.loads((ROOT / "data/algorithms_catalog.json").read_text(encoding="utf-8"))


def _base_valid_fixture() -> tuple[dict[str, Any], dict[str, Any], dict[tuple[int | None, str], dict[str, Any]], set[tuple[int | None, str]]]:
    suggestion = {
        "algorithm": "Digit DP",
        "aliases": ["dp chữ số"],
        "problems": [{"contestId": 1000, "index": "E", "name": "Prob E", "rating": 2200, "tags": ["dp"]}],
        "blog": {
            "id": 55555,
            "title": "Digit DP Tutorial",
            "author": "tourist",
            "url": "https://codeforces.com/blog/entry/55555",
            "content": "Full tutorial text about Digit DP with examples and O(N) complexity.",
            "is_fallback_doc": False,
        },
    }
    state = {"handle": "Raiden_Shougun", "suggested": []}
    ps_index = {(1000, "E"): {"contestId": 1000, "index": "E", "rating": 2200, "tags": ["dp"]}}
    solved: set[tuple[int | None, str]] = set()
    return suggestion, state, ps_index, solved


def test_all_8_pre_checks_pass_and_individual_failures() -> None:
    now = datetime(2026, 11, 30, tzinfo=timezone.utc)
    sug, state, ps_index, solved = _base_valid_fixture()

    passed, failed = run_pre_checks(sug, CATALOG, state, ps_index, solved, TOPIC_CFG, now=now)
    assert passed is True and failed == []

    # 1. in_catalog
    bad = {**sug, "algorithm": "Nonexistent Algo"}
    passed, failed = run_pre_checks(bad, CATALOG, state, ps_index, solved, TOPIC_CFG, now=now)
    assert not passed and any(f["id"] == "in_catalog" for f in failed)

    # 2 & 3. no_duplicate + status_ok
    dup_state = {
        "handle": "Raiden_Shougun",
        "suggested": [
            {
                "canonical_name": "Digit DP",
                "aliases": [],
                "blog_ids": [],
                "date": (now - timedelta(days=5)).date().isoformat(),
                "status": "learned",
            }
        ],
    }
    passed, failed = run_pre_checks(sug, CATALOG, dup_state, ps_index, solved, TOPIC_CFG, now=now)
    ids = {f["id"] for f in failed}
    assert "no_duplicate" in ids and "status_ok" in ids

    # 4. level_overlap
    low_catalog = [{**CATALOG[17], "level_min": 800, "level_max": 1200}]
    passed, failed = run_pre_checks(sug, low_catalog, state, ps_index, solved, TOPIC_CFG, now=now)
    assert not passed and any(f["id"] == "level_overlap" for f in failed)

    # 5. problems_valid (already solved)
    passed, failed = run_pre_checks(sug, CATALOG, state, ps_index, {(1000, "E")}, TOPIC_CFG, now=now)
    assert not passed and any(f["id"] == "problems_valid" for f in failed)

    # 6. problem_count
    no_probs = {**sug, "problems": []}
    passed, failed = run_pre_checks(no_probs, CATALOG, state, ps_index, solved, TOPIC_CFG, now=now)
    assert not passed and any(f["id"] == "problem_count" for f in failed)

    # 7. blog_url_valid (reused blog id)
    used_blog_state = {
        "handle": "Raiden_Shougun",
        "suggested": [{"canonical_name": "Other", "aliases": [], "blog_ids": [55555], "date": "2020-01-01", "status": "suggested"}],
    }
    passed, failed = run_pre_checks(sug, CATALOG, used_blog_state, ps_index, solved, TOPIC_CFG, now=now)
    assert not passed and any(f["id"] == "blog_url_valid" for f in failed)

    # 8. blog_content_retrieved
    empty_blog = {**sug, "blog": {**sug["blog"], "content": "   "}}
    passed, failed = run_pre_checks(empty_blog, CATALOG, state, ps_index, solved, TOPIC_CFG, now=now)
    assert not passed and any(f["id"] == "blog_content_retrieved" for f in failed)


def test_weighted_total_and_veto_decision_rules() -> None:
    good = {
        "fit_with_weaknesses": 4,
        "difficulty_fit": 4,
        "blog_quality": 4,
        "translation_summary_accuracy": 4,
        "presentation": 5,
    }
    wt = compute_weighted_total(good, RUBRIC)
    assert wt == 4.1
    assert decide(wt, good, RUBRIC, retries_used=0) == "accept"

    # High average (4.2) but one criterion < 2 triggers veto -> revise then drop
    veto = {
        "fit_with_weaknesses": 5,
        "difficulty_fit": 5,
        "blog_quality": 5,
        "translation_summary_accuracy": 5,
        "presentation": 1,
    }
    wt_veto = compute_weighted_total(veto, RUBRIC)
    assert wt_veto == 4.6
    assert decide(wt_veto, veto, RUBRIC, retries_used=0) == "revise"
    assert decide(wt_veto, veto, RUBRIC, retries_used=1) == "revise"
    assert decide(wt_veto, veto, RUBRIC, retries_used=2) == "drop"


def test_write_and_judge_revision_loop_with_mock_llm() -> None:
    sug, state, ps_index, solved = _base_valid_fixture()
    algo = next(e for e in CATALOG if e["name"] == "Digit DP")

    class MockLLM(LLMClient):
        def __init__(self) -> None:
            self.judge_calls = 0

        def chat(self, system_prompt: str, user_prompt: str, *, temperature: float = 0.2, json_mode: bool = False) -> str:
            return "Nội dung tiếng Việt hợp lệ."

        def chat_json(self, system_prompt: str, user_prompt: str, *, schema: dict[str, Any] | None = None, temperature: float = 0.1) -> dict[str, Any]:
            self.judge_calls += 1
            if self.judge_calls == 1:
                # First attempt: triggers revise (below threshold)
                return {
                    "algorithm": "Digit DP",
                    "scores": {
                        "fit_with_weaknesses": 3,
                        "difficulty_fit": 3,
                        "blog_quality": 3,
                        "translation_summary_accuracy": 3,
                        "presentation": 3,
                    },
                    "weighted_total": 3.0,
                    "decision": "revise",
                    "issues": [{"criterion": "fit_with_weaknesses", "note": "Cite exact WA rate."}],
                    "revision_instructions": ["Include exact WA rate from metrics."],
                }
            # Second attempt: passes threshold
            return {
                "algorithm": "Digit DP",
                "scores": {
                    "fit_with_weaknesses": 5,
                    "difficulty_fit": 4,
                    "blog_quality": 4,
                    "translation_summary_accuracy": 4,
                    "presentation": 4,
                },
                "weighted_total": 0.0,  # Intentionally wrong to verify Python recomputes it
                "decision": "drop",
                "issues": [],
                "revision_instructions": [],
            }

    mock_llm = MockLLM()
    result_sug, verdict = write_and_judge_suggestion(
        client=mock_llm,
        algo=algo,
        problems=sug["problems"],
        blog=sug["blog"],
        focus_rule={"rule": "high_wa_rate", "label": "tag có tỷ lệ sai cao", "tag": "dp"},
        tag_metrics={"dp": {"attempts": 5, "wrong": 3, "wa_rate": 0.6}},
        context={"handle": "Raiden_Shougun"},
        catalog=CATALOG,
        state=state,
        problemset_index=ps_index,
        solved_keys=solved,
        topic_cfg=TOPIC_CFG,
        rubric=RUBRIC,
    )
    assert mock_llm.judge_calls == 2
    assert verdict["decision"] == "accept"
    assert verdict["weighted_total"] == 4.3
    assert result_sug["reason_vi"]


def test_llm_client_failover_from_groq_to_openrouter() -> None:
    p1 = ProviderConfig("groq-1", "k1", "https://api.groq.com/openai/v1", "llama-3.3-70b-versatile")
    p2 = ProviderConfig("openrouter-1", "k2", "https://openrouter.ai/api/v1", "qwen/qwen3-32b:free")
    client = LLMClient(providers=[p1, p2], max_retries=0, retry_base_delay=0)

    class FailingOpenAI:
        class chat:
            class completions:
                @staticmethod
                def create(**kw: Any) -> Any:
                    raise RuntimeError("429 Too Many Requests")

    class WorkingOpenAI:
        class chat:
            class completions:
                @staticmethod
                def create(**kw: Any) -> Any:
                    class Msg:
                        content = '```json\n{"status": "ok"}\n```'

                    class Choice:
                        message = Msg()

                    class Resp:
                        choices = [Choice()]

                    return Resp()

    client._clients = {
        f"{p1.base_url}|{p1.api_key}": FailingOpenAI(),
        f"{p2.base_url}|{p2.api_key}": WorkingOpenAI(),
    }
    assert client.chat_json("sys", "usr") == {"status": "ok"}
