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
    p1 = ProviderConfig("groq-1", "k1", "https://api.groq.com/openai/v1", "openai/gpt-oss-120b")
    p2 = ProviderConfig("openrouter-1", "k2", "https://openrouter.ai/api/v1", "nvidia/nemotron-3-ultra-550b-a55b:free")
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
                        content = '<think>reasoning</think>\n```json\n{"status": "ok"}\n```'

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


def test_llm_client_fast_failover_on_404_without_retries() -> None:
    p1 = ProviderConfig("groq-1", "k1", "https://api.groq.com/openai/v1", "deprecated-model")
    p2 = ProviderConfig("groq-2", "k1", "https://api.groq.com/openai/v1", "openai/gpt-oss-120b")
    client = LLMClient(providers=[p1, p2], max_retries=3, retry_base_delay=0)
    calls: list[str] = []

    class NotFoundError(RuntimeError):
        status_code = 404

    class MockOpenAI:
        class chat:
            class completions:
                @staticmethod
                def create(**kw: Any) -> Any:
                    calls.append(kw["model"])
                    if kw["model"] == "deprecated-model":
                        raise NotFoundError("Error code: 404 - model not found")

                    class Msg:
                        content = "hello"

                    class Choice:
                        message = Msg()

                    class Resp:
                        choices = [Choice()]

                    return Resp()

    client._clients = {f"{p1.base_url}|{p1.api_key}": MockOpenAI()}
    assert client.chat("sys", "usr") == "hello"
    # Should not retry the 404 model 4 times; only 1 attempt before switching
    assert calls == ["deprecated-model", "openai/gpt-oss-120b"]


def test_llm_client_immediate_swap_and_cooldown_on_429() -> None:
    p1 = ProviderConfig("groq-1", "k1", "https://api.groq.com/openai/v1", "openai/gpt-oss-120b")
    p2 = ProviderConfig("openrouter-1", "k2", "https://openrouter.ai/api/v1", "nvidia/nemotron-3-ultra-550b-a55b:free")
    client = LLMClient(providers=[p1, p2], max_retries=2, retry_base_delay=0)
    calls: list[str] = []

    class RateLimitError(RuntimeError):
        status_code = 429

    class RateLimitedGroq:
        class chat:
            class completions:
                @staticmethod
                def create(**kw: Any) -> Any:
                    calls.append(kw["model"])
                    raise RateLimitError("Error code: 429 - Rate limit reached. Please try again in 30s.")

    class WorkingOpenRouter:
        class chat:
            class completions:
                @staticmethod
                def create(**kw: Any) -> Any:
                    calls.append(kw["model"])

                    class Msg:
                        content = "fallback ok"

                    class Choice:
                        message = Msg()

                    class Resp:
                        choices = [Choice()]

                    return Resp()

    client._clients = {
        f"{p1.base_url}|{p1.api_key}": RateLimitedGroq(),
        f"{p2.base_url}|{p2.api_key}": WorkingOpenRouter(),
    }

    # First call: tries groq-1 once, immediately swaps to openrouter-1 without retrying groq-1
    assert client.chat("sys", "usr") == "fallback ok"
    # Second call: groq-1 is on cooldown, so it goes straight to openrouter-1
    assert client.chat("sys", "usr") == "fallback ok"
    assert calls == [
        "openai/gpt-oss-120b",
        "nvidia/nemotron-3-ultra-550b-a55b:free",
        "nvidia/nemotron-3-ultra-550b-a55b:free",
    ]


def test_load_providers_keeps_qwen_only_on_groq_and_excludes_gpt_oss(monkeypatch: Any) -> None:
    monkeypatch.setenv("LLM_API_KEY", "groq-test-key")
    monkeypatch.delenv("LLM_MODELS", raising=False)
    monkeypatch.delenv("LLM_MODEL", raising=False)
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-test-key")
    monkeypatch.delenv("OPENROUTER_MODELS", raising=False)
    monkeypatch.delenv("OPENROUTER_MODEL", raising=False)
    monkeypatch.delenv("LLM_FALLBACK_MODELS", raising=False)
    monkeypatch.delenv("LLM_FALLBACK_MODEL", raising=False)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "ds-test-key")
    monkeypatch.delenv("DEEPSEEK_MODELS", raising=False)
    monkeypatch.delenv("DEEPSEEK_MODEL", raising=False)

    providers = LLMClient._load_providers_from_env()
    names = [p.name for p in providers]
    assert names[0] == "primary-1"
    assert providers[0].model == "qwen/qwen3.8-27b"
    assert names.index("primary-1") < names.index("openrouter-1") < names.index("deepseek-1")
    # Only Qwen on Groq — no gpt-oss models
    assert all("gpt-oss" not in p.model for p in providers)


def test_chinese_blog_pre_checks_and_tavily_discovery(monkeypatch: Any) -> None:
    from src.blogs import search_chinese_blog_with_tavily

    now = datetime(2026, 11, 30, tzinfo=timezone.utc)
    sug, state, ps_index, solved = _base_valid_fixture()
    algo = next(e for e in CATALOG if e["name"] == "Digit DP")

    class FakeResp:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return {
                "results": [
                    {
                        "url": "https://blog.csdn.net/example/article/details/123",
                        "title": "数位 DP - CSDN",
                        "score": 0.95,
                        "raw_content": "数位 DP 详解 " * 80,
                    },
                    {
                        "url": "https://oi-wiki.org/dp/number/",
                        "title": "数位 DP - OI Wiki",
                        "score": 0.85,
                        "raw_content": "数位 DP（Digit DP）是 OI 中常见的动态规划模型。" * 40,
                    },
                ]
            }

    monkeypatch.setattr("src.blogs.requests.post", lambda *a, **kw: FakeResp())

    blog = search_chinese_blog_with_tavily(
        algo=algo,
        cf_client=None,
        state=state,
        topic_cfg=TOPIC_CFG,
        api_key="tvly-test-key",
    )
    assert blog is not None
    # oi-wiki.org should be prioritized over blog.csdn.net
    assert blog["url"] == "https://oi-wiki.org/dp/number/"
    assert blog["source"] == "chinese_blog"

    zh_sug = {**sug, "blog": blog}
    passed, failed = run_pre_checks(zh_sug, CATALOG, state, ps_index, solved, TOPIC_CFG, now=now)
    assert passed is True and failed == []

    # Reused Chinese blog URL should fail blog_url_valid
    used_state = {
        "handle": "Raiden_Shougun",
        "suggested": [
            {
                "canonical_name": "Other",
                "aliases": [],
                "blog_ids": [],
                "blog_urls": ["https://oi-wiki.org/dp/number/"],
                "date": "2020-01-01",
                "status": "suggested",
            }
        ],
    }
    passed, failed = run_pre_checks(zh_sug, CATALOG, used_state, ps_index, solved, TOPIC_CFG, now=now)
    assert not passed and any(f["id"] == "blog_url_valid" for f in failed)


def test_vietnamese_language_guard_and_rewrite() -> None:
    from src.llm import ensure_vietnamese, is_vietnamese_text

    # Proper Vietnamese (even with code block, LaTeX, URL, and short Chinese paper title) passes
    good_vi = (
        "Thuật toán Cat Tree (猫树) rất phù hợp với bạn vì tỷ lệ sai ở tag data structures đạt 60%. "
        "Độ phức tạp truy vấn là $O(1)$ với tiền xử lý $O(n \\log n)$.\n"
        "```cpp\nint query(int l, int r) { return 0; }\n```\n"
        "Tham khảo thêm tại https://oi-wiki.org/ds/cat-tree/."
    )
    assert is_vietnamese_text(good_vi) is True

    # Untranslated Chinese paragraph fails
    bad_zh = "猫树是一种用于处理无修改区间查询的数据结构，它可以在离线或在线情况下以极快的速度回答静态区间问题，常用于优化分治查询。"
    assert is_vietnamese_text(bad_zh) is False

    # Pure English paragraph fails
    bad_en = "This algorithm is recommended because your wrong answer rate on data structures is high and you should practice divide and conquer."
    assert is_vietnamese_text(bad_en) is False

    # ensure_vietnamese triggers a rewrite only when needed
    class RewriteMockLLM(LLMClient):
        def __init__(self) -> None:
            self.calls = 0

        def chat(self, system_prompt: str, user_prompt: str, *, temperature: float = 0.2, json_mode: bool = False) -> str:
            self.calls += 1
            return "Đây là bản dịch tiếng Việt hoàn chỉnh cho thuật toán này."

    mock = RewriteMockLLM()
    assert ensure_vietnamese(mock, good_vi) == good_vi
    assert mock.calls == 0

    rewritten = ensure_vietnamese(mock, bad_zh, context_label="test")
    assert mock.calls == 1
    assert is_vietnamese_text(rewritten) is True


def test_proactive_routing_skips_groq_when_request_exceeds_otpm_or_window() -> None:
    p1 = ProviderConfig(
        "primary-1",
        "k1",
        "https://api.groq.com/openai/v1",
        "qwen/qwen3.8-27b",
        otpm_limit=1000,
        itpm_limit=7000,
    )
    p2 = ProviderConfig(
        "openrouter-1",
        "k2",
        "https://openrouter.ai/api/v1",
        "nvidia/nemotron-3-ultra-550b-a55b:free",
    )
    client = LLMClient(providers=[p1, p2], max_retries=0, retry_base_delay=0)
    calls: list[tuple[str, int | None]] = []

    class Usage:
        def __init__(self, p: int, c: int) -> None:
            self.prompt_tokens = p
            self.completion_tokens = c

    class FakeOpenAI:
        class chat:
            class completions:
                @staticmethod
                def create(**kw: Any) -> Any:
                    calls.append((kw["model"], kw.get("max_tokens")))

                    class Msg:
                        content = "Nội dung tiếng Việt ngắn gọn."

                    class Choice:
                        message = Msg()

                    class Resp:
                        choices = [Choice()]
                        usage = Usage(200, 850)

                    return Resp()

    client._clients = {
        f"{p1.base_url}|{p1.api_key}": FakeOpenAI(),
        f"{p2.base_url}|{p2.api_key}": FakeOpenAI(),
    }

    # 1. Large translation request (max_tokens=2000 > 1000 OTPM) skips Groq completely
    # OpenRouter has no otpm_limit, so max_tokens is omitted to avoid truncating reasoning models
    client.chat("sys", "usr", max_tokens=2000)
    assert calls[-1] == ("nvidia/nemotron-3-ultra-550b-a55b:free", None)

    # 2. Small request (max_tokens=450) uses Groq (with max_tokens enforced) and records 850 output tokens
    client.chat("sys", "usr", max_tokens=450)
    assert calls[-1] == ("qwen/qwen3.8-27b", 450)

    # 3. Immediate next small request (450 + 850 > 950) proactively routes to OpenRouter instead of hitting 429
    client.chat("sys", "usr", max_tokens=450)
    assert calls[-1] == ("nvidia/nemotron-3-ultra-550b-a55b:free", None)


def test_selective_revision_skips_retranslation_and_fails_fast_on_bad_blog() -> None:
    sug, state, ps_index, solved = _base_valid_fixture()
    algo = next(e for e in CATALOG if e["name"] == "Digit DP")

    class CountingMockLLM(LLMClient):
        def __init__(self) -> None:
            self.chat_prompts: list[str] = []
            self.judge_calls = 0

        def chat(
            self,
            system_prompt: str,
            user_prompt: str,
            *,
            temperature: float = 0.2,
            json_mode: bool = False,
            max_tokens: int | None = None,
        ) -> str:
            self.chat_prompts.append(system_prompt)
            if "<<<REASON_VI>>>" in system_prompt:
                return (
                    "<<<REASON_VI>>>\n"
                    "Thuật toán Digit DP rất phù hợp với bạn vì tỷ lệ sai ở tag dp cao.\n"
                    "<<<SUMMARY_VI>>>\n"
                    "- **Ý tưởng chính**: Quy hoạch động theo từng chữ số."
                )
            return "Bản dịch tiếng Việt hoàn chỉnh cho bài viết về Digit DP."

        def chat_json(
            self,
            system_prompt: str,
            user_prompt: str,
            *,
            schema: dict[str, Any] | None = None,
            temperature: float = 0.1,
            max_tokens: int | None = None,
        ) -> dict[str, Any]:
            self.judge_calls += 1
            if self.judge_calls == 1:
                # Only fit_with_weaknesses failed; translation & summary are fine (4)
                return {
                    "algorithm": "Digit DP",
                    "scores": {
                        "fit_with_weaknesses": 2,
                        "difficulty_fit": 4,
                        "blog_quality": 4,
                        "translation_summary_accuracy": 4,
                        "presentation": 4,
                    },
                    "weighted_total": 3.4,
                    "decision": "revise",
                    "issues": [{"criterion": "fit_with_weaknesses", "note": "Cite exact WA rate."}],
                    "revision_instructions": ["Cite exact WA rate 60%."],
                }
            return {
                "algorithm": "Digit DP",
                "scores": {
                    "fit_with_weaknesses": 5,
                    "difficulty_fit": 4,
                    "blog_quality": 4,
                    "translation_summary_accuracy": 4,
                    "presentation": 4,
                },
                "weighted_total": 4.3,
                "decision": "accept",
                "issues": [],
                "revision_instructions": [],
            }

    mock = CountingMockLLM()
    _, verdict = write_and_judge_suggestion(
        client=mock,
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
    assert verdict["decision"] == "accept"
    assert mock.judge_calls == 2
    # Attempt 0: 1 translate + 1 combined reason&summary = 2 calls
    # Attempt 1: only 1 generate_reason call (no re-translation, no re-summary!)
    assert len(mock.chat_prompts) == 3

    # Fail-fast when blog_quality < 2 (unfixable by text revision)
    class BadBlogJudgeLLM(CountingMockLLM):
        def chat_json(self, *a: Any, **kw: Any) -> dict[str, Any]:
            self.judge_calls += 1
            return {
                "algorithm": "Digit DP",
                "scores": {
                    "fit_with_weaknesses": 4,
                    "difficulty_fit": 4,
                    "blog_quality": 1,
                    "translation_summary_accuracy": 4,
                    "presentation": 4,
                },
                "weighted_total": 3.4,
                "decision": "revise",
                "issues": [{"criterion": "blog_quality", "note": "Unrelated blog."}],
                "revision_instructions": ["Pick another blog."],
            }

    bad_mock = BadBlogJudgeLLM()
    _, bad_verdict = write_and_judge_suggestion(
        client=bad_mock,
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
    assert bad_verdict["decision"] == "drop"
    assert bad_mock.judge_calls == 1


def test_translation_and_tavily_local_caches(tmp_path: Path, monkeypatch: Any) -> None:
    from src.blogs import search_chinese_blog_with_tavily
    from src.llm import translate_blog

    # 1. Translation cache avoids repeat LLM calls
    class OneShotLLM(LLMClient):
        def __init__(self) -> None:
            self.calls = 0

        def chat(self, system_prompt: str, user_prompt: str, *, temperature: float = 0.2, json_mode: bool = False, max_tokens: int | None = None) -> str:
            self.calls += 1
            return "Đây là bản dịch tiếng Việt đã được lưu bộ nhớ đệm."

    llm = OneShotLLM()
    blog = {"title": "Test", "author": "author", "url": "https://oi-wiki.org/test", "content": "Hello world"}
    t_cfg = TOPIC_CFG["suggestion"]["learning_material"]["translation"]
    t_cache = tmp_path / "translations"

    first = translate_blog(llm, blog, t_cfg, cache_dir=t_cache)
    second = translate_blog(llm, blog, t_cfg, cache_dir=t_cache)
    assert first == second
    assert llm.calls == 1

    # 2. Tavily cache avoids repeat HTTP calls
    http_calls = 0

    class FakeResp:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return {
                "results": [
                    {
                        "url": "https://oi-wiki.org/dp/number/",
                        "title": "数位 DP - OI Wiki",
                        "score": 0.9,
                        "raw_content": "数位 DP（Digit DP）是 OI 中常见的动态规划模型。" * 40,
                    }
                ]
            }

    def fake_post(*a: Any, **kw: Any) -> FakeResp:
        nonlocal http_calls
        http_calls += 1
        return FakeResp()

    monkeypatch.setattr("src.blogs.requests.post", fake_post)
    algo = next(e for e in CATALOG if e["name"] == "Digit DP")
    tv_cache = tmp_path / "tavily"

    r1 = search_chinese_blog_with_tavily(algo, None, {"suggested": []}, TOPIC_CFG, api_key="k", cache_dir=tv_cache)
    r2 = search_chinese_blog_with_tavily(algo, None, {"suggested": []}, TOPIC_CFG, api_key="k", cache_dir=tv_cache)
    assert r1 is not None and r2 is not None and r1["url"] == r2["url"]
    assert http_calls == 1
