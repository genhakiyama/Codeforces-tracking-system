"""LLM client (Groq primary + OpenRouter fallback), Vietnamese writer, and rubric judge."""

from __future__ import annotations

import json
import logging
import os
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import jsonschema
from dotenv import load_dotenv

logger = logging.getLogger(__name__)

DEFAULT_PRIMARY_BASE_URL = "https://api.groq.com/openai/v1"
DEFAULT_PRIMARY_MODELS = [
    "llama-3.3-70b-versatile",
    "qwen/qwen3-32b",
    "llama-3.1-8b-instant",
]
DEFAULT_FALLBACK_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_FALLBACK_MODELS = [
    "qwen/qwen3-32b:free",
    "meta-llama/llama-3.3-70b-instruct:free",
    "deepseek/deepseek-chat-v3-0324:free",
    "google/gemma-3-27b-it:free",
]

BLOG_URL_RE = re.compile(r"^https?://codeforces\.com/blog/entry/(\d+)/?$")


def _parse_model_list(
    multi_env: str,
    single_env: str,
    defaults: list[str],
) -> list[str]:
    """Build an ordered, deduplicated model list from env vars and defaults."""
    raw_multi = os.getenv(multi_env, "").strip()
    if raw_multi:
        models = [m.strip() for m in raw_multi.split(",") if m.strip()]
        if models:
            return list(dict.fromkeys(models))

    single = os.getenv(single_env, "").strip()
    if single:
        return list(dict.fromkeys([single, *defaults]))

    return list(defaults)


@dataclass(frozen=True)
class ProviderConfig:
    name: str
    api_key: str
    base_url: str
    model: str
    extra_headers: dict[str, str] | None = None


class LLMClient:
    """OpenAI-compatible client with automatic primary (Groq) -> fallback (OpenRouter) failover."""

    def __init__(
        self,
        providers: list[ProviderConfig] | None = None,
        timeout: float = 60.0,
        max_retries: int = 2,
        retry_base_delay: float = 2.0,
    ) -> None:
        load_dotenv()
        self.providers = providers if providers is not None else self._load_providers_from_env()
        if not self.providers:
            raise ValueError(
                "No LLM provider configured. Set LLM_API_KEY (Groq) and/or "
                "LLM_FALLBACK_API_KEY (OpenRouter) in .env or environment variables."
            )
        self.timeout = timeout
        self.max_retries = max_retries
        self.retry_base_delay = retry_base_delay
        self._clients: dict[str, Any] = {}

    @staticmethod
    def _load_providers_from_env() -> list[ProviderConfig]:
        providers: list[ProviderConfig] = []

        primary_key = os.getenv("LLM_API_KEY", "").strip()
        if primary_key:
            primary_base = os.getenv("LLM_BASE_URL", DEFAULT_PRIMARY_BASE_URL).strip()
            primary_models = _parse_model_list("LLM_MODELS", "LLM_MODEL", DEFAULT_PRIMARY_MODELS)
            for idx, model in enumerate(primary_models, start=1):
                providers.append(
                    ProviderConfig(
                        name=f"primary-{idx}",
                        api_key=primary_key,
                        base_url=primary_base,
                        model=model,
                    )
                )

        fallback_key = os.getenv("LLM_FALLBACK_API_KEY", "").strip()
        if fallback_key:
            fallback_base = os.getenv("LLM_FALLBACK_BASE_URL", DEFAULT_FALLBACK_BASE_URL).strip()
            fallback_models = _parse_model_list(
                "LLM_FALLBACK_MODELS", "LLM_FALLBACK_MODEL", DEFAULT_FALLBACK_MODELS
            )
            headers = None
            if "openrouter.ai" in fallback_base:
                headers = {"X-Title": "AutoLoopAndJudging-CodeforcesTracker"}
            for idx, model in enumerate(fallback_models, start=1):
                providers.append(
                    ProviderConfig(
                        name=f"fallback-{idx}",
                        api_key=fallback_key,
                        base_url=fallback_base,
                        model=model,
                        extra_headers=headers,
                    )
                )

        return providers

    def list_models(self) -> list[str]:
        """Return ordered list of configured provider:model entries."""
        return [f"{p.name}:{p.model}" for p in self.providers]

    def _get_client(self, provider: ProviderConfig) -> Any:
        client_key = f"{provider.base_url}|{provider.api_key}"
        if client_key not in self._clients:
            from openai import OpenAI

            kwargs: dict[str, Any] = {
                "api_key": provider.api_key,
                "base_url": provider.base_url,
                "timeout": self.timeout,
            }
            if provider.extra_headers:
                kwargs["default_headers"] = provider.extra_headers
            self._clients[client_key] = OpenAI(**kwargs)
        return self._clients[client_key]

    def chat(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        temperature: float = 0.2,
        json_mode: bool = False,
    ) -> str:
        """Send a chat completion request, retrying and failing over across providers."""
        last_error: Exception | None = None

        for provider in self.providers:
            client = self._get_client(provider)
            for attempt in range(self.max_retries + 1):
                try:
                    req: dict[str, Any] = {
                        "model": provider.model,
                        "temperature": temperature,
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                    }
                    if json_mode:
                        req["response_format"] = {"type": "json_object"}

                    resp = client.chat.completions.create(**req)
                    content = (resp.choices[0].message.content or "").strip()
                    if not content:
                        raise RuntimeError(f"Empty response from {provider.name} ({provider.model})")
                    return content
                except Exception as exc:
                    last_error = exc
                    logger.warning(
                        "LLM call failed on %s (%s), attempt %d/%d: %s",
                        provider.name,
                        provider.model,
                        attempt + 1,
                        self.max_retries + 1,
                        exc,
                    )
                    if attempt < self.max_retries:
                        time.sleep(self.retry_base_delay * (2**attempt))

            logger.info("Switching from %s to next configured LLM provider.", provider.name)

        raise RuntimeError(f"All LLM providers failed. Last error: {last_error}") from last_error

    def chat_json(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        schema: dict[str, Any] | None = None,
        temperature: float = 0.1,
    ) -> dict[str, Any]:
        """Request JSON output, strip fences if present, and optionally validate against a schema."""
        prompt = user_prompt
        last_error: Exception | None = None

        for attempt in range(2):
            raw = self.chat(
                system_prompt,
                prompt,
                temperature=temperature,
                json_mode=True,
            )
            try:
                parsed = _extract_json(raw)
                if schema is not None:
                    jsonschema.validate(instance=parsed, schema=schema)
                return parsed
            except (json.JSONDecodeError, jsonschema.ValidationError) as exc:
                last_error = exc
                logger.warning("Invalid JSON from LLM (attempt %d/2): %s", attempt + 1, exc)
                prompt = (
                    f"{user_prompt}\n\n"
                    f"Previous output was invalid JSON or failed schema validation: {exc}. "
                    "Return ONLY a single valid JSON object matching the required schema."
                )

        raise ValueError(f"LLM failed to return valid JSON: {last_error}") from last_error


def _extract_json(raw: str) -> dict[str, Any]:
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start = text.find("{")
        end = text.rfind("}")
        if start == -1 or end == -1 or end <= start:
            raise
        data = json.loads(text[start : end + 1])
    if not isinstance(data, dict):
        raise json.JSONDecodeError("Expected a JSON object", text, 0)
    return data


# ---------------------------------------------------------------------------
# Writer helpers
# ---------------------------------------------------------------------------


def chunk_text(text: str, max_chars: int = 6000) -> list[str]:
    """Split text into chunks of at most max_chars without splitting fenced code blocks."""
    if len(text) <= max_chars:
        return [text]

    chunks: list[str] = []
    current: list[str] = []
    current_len = 0
    in_code_block = False

    for line in text.splitlines(keepends=True):
        if line.lstrip().startswith("```"):
            in_code_block = not in_code_block

        if current and not in_code_block and current_len + len(line) > max_chars:
            chunks.append("".join(current))
            current = []
            current_len = 0

        current.append(line)
        current_len += len(line)

    if current:
        chunks.append("".join(current))
    return chunks


def generate_reason(
    client: LLMClient,
    algo: dict[str, Any],
    focus_rule: dict[str, Any],
    tag_metrics: dict[str, Any],
    revision_instructions: list[str] | None = None,
) -> str:
    """Generate the data-backed Vietnamese explanation ('vì sao hợp với bạn')."""
    system_prompt = (
        "Bạn là huấn luyện viên lập trình thi đấu Codeforces. "
        "Viết đoạn giải thích ngắn gọn bằng tiếng Việt (3-5 câu) giải thích vì sao thuật toán này phù hợp với người dùng. "
        "BẮT BUỘC: trích dẫn chính xác số liệu được cung cấp, nêu rõ quy tắc ưu tiên (focus rule) đã kích hoạt, "
        "và KHÔNG được bịa thêm bất kỳ con số nào không có trong dữ liệu."
    )
    payload = {
        "algorithm": algo["name"],
        "algorithm_tags": algo.get("tags", []),
        "level_range": [algo.get("level_min"), algo.get("level_max")],
        "triggered_focus_rule": focus_rule,
        "tag_metrics": tag_metrics,
    }
    user_prompt = f"Dữ liệu đầu vào:\n```json\n{json.dumps(payload, ensure_ascii=False, indent=2)}\n```"
    if revision_instructions:
        user_prompt += "\n\nYêu cầu chỉnh sửa từ giám khảo:\n- " + "\n- ".join(revision_instructions)

    return client.chat(system_prompt, user_prompt, temperature=0.2)


def translate_blog(
    client: LLMClient,
    blog: dict[str, Any],
    translation_cfg: dict[str, Any],
    revision_instructions: list[str] | None = None,
) -> str:
    """Translate a Codeforces blog to Vietnamese in chunks while preserving code, LaTeX, and URLs."""
    chunk_chars = int(translation_cfg.get("chunk_chars", 6000))
    keep_list = ", ".join(translation_cfg.get("keep_untranslated", ["code_blocks", "latex", "urls", "algorithm_names"]))

    system_prompt = (
        "Bạn là dịch giả chuyên ngành lập trình thi đấu (competitive programming). "
        "Dịch toàn bộ nội dung sang tiếng Việt tự nhiên, chính xác, giữ nguyên thuật ngữ tiếng Anh chuyên ngành. "
        f"TUYỆT ĐỐI GIỮ NGUYÊN KHÔNG DỊCH VÀ KHÔNG SỬA: {keep_list}. "
        "Không bịa thêm nội dung, không thay đổi độ phức tạp hay điều kiện biên."
    )

    chunks = chunk_text(blog.get("content", ""), max_chars=chunk_chars)
    translated_parts: list[str] = []
    for idx, chunk in enumerate(chunks, start=1):
        user_prompt = f"Phần {idx}/{len(chunks)} của bài viết:\n\n{chunk}"
        if revision_instructions:
            user_prompt += "\n\nLưu ý chỉnh sửa từ giám khảo:\n- " + "\n- ".join(revision_instructions)
        translated_parts.append(client.chat(system_prompt, user_prompt, temperature=0.1))

    header_lines: list[str] = [f"# {blog.get('title', 'Untitled Blog')}"]
    if translation_cfg.get("include_author", True):
        header_lines.append(f"- **Tác giả:** {blog.get('author', 'Unknown')}")
    if translation_cfg.get("include_original_link", True):
        header_lines.append(f"- **Bài gốc:** {blog.get('url', '')}")
    header_lines.append("")

    return "\n".join(header_lines) + "\n" + "\n\n".join(translated_parts)


def summarize_blog(
    client: LLMClient,
    blog: dict[str, Any],
    translated_text: str,
    summary_cfg: dict[str, Any],
    revision_instructions: list[str] | None = None,
) -> str:
    """Generate a <= 300-word Vietnamese summary with all required sections."""
    max_words = int(summary_cfg.get("max_words", 300))
    sections = summary_cfg.get(
        "sections",
        ["Ý tưởng chính", "Khi nào dùng", "Độ phức tạp", "Cách cài đặt (tóm tắt)", "Lỗi thường gặp"],
    )
    sections_md = "\n".join(f"- **{sec}**" for sec in sections)

    system_prompt = (
        "Bạn là trợ lý tóm tắt bài học lập trình thi đấu bằng tiếng Việt. "
        f"Tóm tắt KHÔNG ĐƯỢC vượt quá {max_words} từ. "
        "Bắt buộc có đầy đủ tất cả các mục sau:\n"
        f"{sections_md}\n"
        "Nếu bài viết gốc không đề cập đến mục nào, ghi rõ: 'Bài viết gốc không đề cập' — KHÔNG được bịa thêm. "
        "Giữ nguyên công thức LaTeX, độ phức tạp và tên thuật toán."
    )

    source_excerpt = translated_text[:12000]
    user_prompt = (
        f"Tiêu đề bài viết: {blog.get('title', '')}\n"
        f"Tác giả: {blog.get('author', '')}\n\n"
        f"Nội dung:\n{source_excerpt}"
    )
    if revision_instructions:
        user_prompt += "\n\nYêu cầu chỉnh sửa từ giám khảo:\n- " + "\n- ".join(revision_instructions)

    return client.chat(system_prompt, user_prompt, temperature=0.2)


# ---------------------------------------------------------------------------
# Deterministic pre-checks & Judge loop (config/rubric.json)
# ---------------------------------------------------------------------------


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


def run_pre_checks(
    suggestion: dict[str, Any],
    catalog: list[dict[str, Any]],
    state: dict[str, Any],
    problemset_index: dict[tuple[int | None, str], dict[str, Any]],
    solved_keys: set[tuple[int | None, str]],
    topic_cfg: dict[str, Any],
    now: datetime | None = None,
) -> tuple[bool, list[dict[str, str]]]:
    """Run all 8 deterministic code pre-checks defined in config/rubric.json."""
    now = now or datetime.now(timezone.utc)
    failed: list[dict[str, str]] = []

    algo_name = suggestion.get("algorithm", "")
    algo_norm = _norm(algo_name)

    # 1. in_catalog
    catalog_entry = next((e for e in catalog if _norm(e["name"]) == algo_norm), None)
    if catalog_entry is None:
        failed.append({"id": "in_catalog", "reason": f"Algorithm '{algo_name}' not found in catalog."})

    # 2. no_duplicate & 3. status_ok
    sug_cfg = topic_cfg["suggestion"]
    cooldown_days = int(sug_cfg["dedupe"].get("cooldown_days", 90))
    candidate_names = {algo_norm}
    if catalog_entry:
        candidate_names.update(_norm(a) for a in catalog_entry.get("aliases", []))

    duplicate_reason = None
    status_reason = None
    used_blog_ids: set[int] = set()

    for item in state.get("suggested", []):
        for bid in item.get("blog_ids", []):
            try:
                used_blog_ids.add(int(bid))
            except (TypeError, ValueError):
                pass

        item_names = {_norm(item.get("canonical_name", ""))} | {
            _norm(a) for a in item.get("aliases", [])
        }
        if candidate_names & item_names:
            status = (item.get("status") or "").lower()
            if status in {"learned", "skipped"}:
                status_reason = f"Algorithm '{algo_name}' already has status '{status}'."
            date_str = item.get("date")
            if date_str:
                try:
                    prev_dt = datetime.fromisoformat(date_str.replace("Z", "+00:00"))
                    if prev_dt.tzinfo is None:
                        prev_dt = prev_dt.replace(tzinfo=timezone.utc)
                    age_days = (now - prev_dt).days
                    if age_days < cooldown_days:
                        duplicate_reason = (
                            f"Algorithm '{algo_name}' was suggested {age_days}d ago (< cooldown {cooldown_days}d)."
                        )
                except ValueError:
                    duplicate_reason = f"Algorithm '{algo_name}' already exists in state."
            else:
                duplicate_reason = f"Algorithm '{algo_name}' already exists in state."

    if duplicate_reason:
        failed.append({"id": "no_duplicate", "reason": duplicate_reason})
    if status_reason:
        failed.append({"id": "status_ok", "reason": status_reason})

    # 4. level_overlap
    bounds = sug_cfg["problem_rating_bounds"]
    if catalog_entry is not None:
        if not (
            catalog_entry["level_min"] <= bounds["max"]
            and catalog_entry["level_max"] >= bounds["min"]
        ):
            failed.append(
                {
                    "id": "level_overlap",
                    "reason": (
                        f"Catalog level [{catalog_entry['level_min']}, {catalog_entry['level_max']}] "
                        f"does not overlap bounds [{bounds['min']}, {bounds['max']}]."
                    ),
                }
            )
    else:
        failed.append({"id": "level_overlap", "reason": "Skipped because algorithm is not in catalog."})

    # 5. problems_valid & 6. problem_count
    problems = suggestion.get("problems", [])
    excluded_tags = set(sug_cfg["problem_filter"].get("exclude_tags", ["*special"]))
    invalid_problems: list[str] = []
    for p in problems:
        key = (p.get("contestId"), p.get("index", ""))
        ps_prob = problemset_index.get(key)
        if ps_prob is None:
            invalid_problems.append(f"{key}: not in problemset")
            continue
        if ps_prob.get("rating") is None:
            invalid_problems.append(f"{key}: missing rating")
        if excluded_tags & set(ps_prob.get("tags", [])):
            invalid_problems.append(f"{key}: contains excluded tag")
        if key in solved_keys:
            invalid_problems.append(f"{key}: already solved")

    if invalid_problems:
        failed.append({"id": "problems_valid", "reason": "; ".join(invalid_problems)})

    min_problems = int(sug_cfg.get("min_problems_per_suggestion", 1))
    if len(problems) < min_problems:
        failed.append(
            {
                "id": "problem_count",
                "reason": f"Found {len(problems)} problems, expected at least {min_problems}.",
            }
        )

    # 7. blog_url_valid & 8. blog_content_retrieved
    blog = suggestion.get("blog") or {}
    blog_url = (blog.get("url") or "").strip()
    is_fallback_doc = bool(blog.get("is_fallback_doc", False))

    if not is_fallback_doc:
        match = BLOG_URL_RE.match(blog_url)
        if not match:
            failed.append({"id": "blog_url_valid", "reason": f"Invalid Codeforces blog URL: '{blog_url}'."})
        else:
            blog_id = int(match.group(1))
            if sug_cfg["learning_material"]["blog"].get("skip_used_blogs", True) and blog_id in used_blog_ids:
                failed.append({"id": "blog_url_valid", "reason": f"Blog ID {blog_id} was already used."})
    else:
        trusted = sug_cfg.get("trusted_doc_domains", [])
        if not any(domain in blog_url for domain in trusted):
            failed.append(
                {"id": "blog_url_valid", "reason": f"Fallback URL '{blog_url}' is not in trusted_doc_domains."}
            )

    blog_content = (blog.get("content") or "").strip()
    if not blog_content:
        failed.append({"id": "blog_content_retrieved", "reason": "Blog/documentation text content is empty."})

    return len(failed) == 0, failed


def compute_weighted_total(scores: dict[str, int], rubric: dict[str, Any]) -> float:
    """Compute weighted_total strictly in Python using weights from config/rubric.json."""
    total = 0.0
    for criterion in rubric["criteria"]:
        cid = criterion["id"]
        total += float(scores[cid]) * float(criterion["weight"])
    return round(total, 4)


def decide(
    weighted_total: float,
    scores: dict[str, int],
    rubric: dict[str, Any],
    retries_used: int,
) -> str:
    """Enforce accept / revise / drop decision rules from config/rubric.json."""
    dec_cfg = rubric["decision"]
    threshold = float(dec_cfg["accept_threshold"])
    min_score = int(dec_cfg["min_score_per_criterion"])
    max_retries = int(dec_cfg["max_retries_on_invalid"])

    if weighted_total >= threshold and all(int(v) >= min_score for v in scores.values()):
        return "accept"
    if retries_used < max_retries:
        return "revise"
    return "drop"


def judge_suggestion(
    client: LLMClient,
    suggestion: dict[str, Any],
    context: dict[str, Any],
    rubric: dict[str, Any],
    retries_used: int = 0,
) -> dict[str, Any]:
    """Score a suggestion against config/rubric.json and compute weighted_total/decision in code."""
    system_prompt = (
        "You are a strict, evidence-based judge for a Codeforces algorithm recommendation pipeline. "
        "Follow the provided rubric guidelines and anchors strictly. "
        "Quote concrete evidence for every score below 4. "
        "Return ONLY valid JSON matching judge_output_schema."
    )
    user_prompt = json.dumps(
        {
            "rubric_criteria": rubric["criteria"],
            "rubric_guidelines": rubric["guidelines"],
            "output_schema": rubric["judge_output_schema"],
            "context": context,
            "suggestion": {
                "algorithm": suggestion["algorithm"],
                "reason_vi": suggestion.get("reason_vi", ""),
                "problems": suggestion.get("problems", []),
                "blog_meta": {
                    "title": (suggestion.get("blog") or {}).get("title"),
                    "author": (suggestion.get("blog") or {}).get("author"),
                    "url": (suggestion.get("blog") or {}).get("url"),
                    "is_fallback_doc": (suggestion.get("blog") or {}).get("is_fallback_doc", False),
                },
                "blog_source_excerpt": ((suggestion.get("blog") or {}).get("content") or "")[:4000],
                "translation_vi_excerpt": (suggestion.get("translation_vi") or "")[:4000],
                "summary_vi": suggestion.get("summary_vi", ""),
            },
        },
        ensure_ascii=False,
    )

    result = client.chat_json(
        system_prompt,
        user_prompt,
        schema=rubric["judge_output_schema"],
        temperature=0.1,
    )

    # Always recompute weighted_total and decision in Python per rubric.json
    weighted_total = compute_weighted_total(result["scores"], rubric)
    decision = decide(weighted_total, result["scores"], rubric, retries_used)
    result["weighted_total"] = weighted_total
    result["decision"] = decision
    return result


def write_and_judge_suggestion(
    client: LLMClient,
    algo: dict[str, Any],
    problems: list[dict[str, Any]],
    blog: dict[str, Any],
    focus_rule: dict[str, Any],
    tag_metrics: dict[str, Any],
    context: dict[str, Any],
    catalog: list[dict[str, Any]],
    state: dict[str, Any],
    problemset_index: dict[tuple[int | None, str], dict[str, Any]],
    solved_keys: set[tuple[int | None, str]],
    topic_cfg: dict[str, Any],
    rubric: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Run deterministic pre-checks, then execute the Writer -> Judge -> Revise loop."""
    suggestion: dict[str, Any] = {
        "algorithm": algo["name"],
        "aliases": algo.get("aliases", []),
        "problems": problems,
        "blog": blog,
    }

    passed, failed_checks = run_pre_checks(
        suggestion=suggestion,
        catalog=catalog,
        state=state,
        problemset_index=problemset_index,
        solved_keys=solved_keys,
        topic_cfg=topic_cfg,
    )
    if not passed:
        logger.warning("Pre-checks failed for '%s': %s", algo["name"], failed_checks)
        return suggestion, {
            "algorithm": algo["name"],
            "decision": "drop",
            "pre_check_failed": failed_checks,
            "weighted_total": 0.0,
            "scores": {},
            "issues": [{"criterion": c["id"], "note": c["reason"]} for c in failed_checks],
            "revision_instructions": [],
        }

    max_retries = int(rubric["decision"]["max_retries_on_invalid"])
    learning_cfg = topic_cfg["suggestion"]["learning_material"]
    revision_instructions: list[str] | None = None
    verdict: dict[str, Any] = {}

    for attempt in range(max_retries + 1):
        suggestion["reason_vi"] = generate_reason(
            client, algo, focus_rule, tag_metrics, revision_instructions=revision_instructions
        )
        suggestion["translation_vi"] = translate_blog(
            client, blog, learning_cfg["translation"], revision_instructions=revision_instructions
        )
        suggestion["summary_vi"] = summarize_blog(
            client,
            blog,
            suggestion["translation_vi"],
            learning_cfg["summary"],
            revision_instructions=revision_instructions,
        )

        verdict = judge_suggestion(
            client,
            suggestion=suggestion,
            context=context,
            rubric=rubric,
            retries_used=attempt,
        )
        logger.info(
            "Judge attempt %d for '%s': decision=%s, weighted_total=%.2f",
            attempt + 1,
            algo["name"],
            verdict["decision"],
            verdict["weighted_total"],
        )
        if verdict["decision"] in {"accept", "drop"}:
            return suggestion, verdict
        revision_instructions = verdict.get("revision_instructions") or [
            f"{i['criterion']}: {i['note']}" for i in verdict.get("issues", [])
        ]

    return suggestion, verdict
