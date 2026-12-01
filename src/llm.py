"""LLM client (Groq Qwen primary -> OpenRouter free tier -> DeepSeek Platform fallback), Vietnamese writer, and rubric judge."""

from __future__ import annotations

import hashlib
import inspect
import json
import logging
import os
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import jsonschema
from dotenv import load_dotenv

logger = logging.getLogger(__name__)

DEFAULT_PRIMARY_BASE_URL = "https://api.groq.com/openai/v1"
DEFAULT_PRIMARY_MODELS = [
    "qwen/qwen3.8-27b",
]
DEFAULT_OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_OPENROUTER_MODELS = [
    "nvidia/nemotron-3-ultra-550b-a55b:free",
    "nvidia/nemotron-3.5-lightning:free",
    "baidu/ernie-5.5-flash-preview:free",
    "google/gemma-4-31b-it:free",
    "openrouter/free",
]
DEFAULT_DEEPSEEK_BASE_URL = "https://api.deepseek.com"
DEFAULT_DEEPSEEK_MODELS = [
    "deepseek-flash",
    "deepseek-chat",
]
# Backwards-compatible aliases
DEFAULT_FALLBACK_BASE_URL = DEFAULT_OPENROUTER_BASE_URL
DEFAULT_FALLBACK_MODELS = DEFAULT_OPENROUTER_MODELS

NON_RETRYABLE_STATUS_CODES = {400, 401, 402, 403, 404, 413}
RATE_LIMIT_STATUS_CODES = {429}
THINK_BLOCK_RE = re.compile(r"<think>.*?</think>\s*", re.DOTALL)
RETRY_AFTER_RE = re.compile(r"try again in\s+(\d+(?:\.\d+)?)\s*(ms|s|m)?", re.IGNORECASE)

FENCED_CODE_RE = re.compile(r"```.*?```", re.DOTALL)
INLINE_CODE_RE = re.compile(r"`[^`]+`")
LATEX_BLOCK_RE = re.compile(r"\$\$.*?\$\$", re.DOTALL)
LATEX_INLINE_RE = re.compile(r"\$[^$\n]+\$")
URL_RE = re.compile(r"https?://\S+")
CJK_RE = re.compile(r"[\u4e00-\u9fff]")
VI_DIACRITIC_RE = re.compile(
    r"[ăâđêôơưáàảãạấầẩẫậắằẳẵặéèẻẽẹếềểễệíìỉĩịóòỏõọốồổỗộớờởỡợúùủũụứừửữựýỳỷỹỵ]",
    re.IGNORECASE,
)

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
    otpm_limit: int | None = None
    itpm_limit: int | None = None
    min_interval_seconds: float = 0.0


def _estimate_tokens(text: str) -> int:
    """Conservative token estimate (~3 chars/token to cover Vietnamese/Chinese text)."""
    return max(1, (len(text) + 2) // 3)


def _accepts_kwarg(fn: Any, kwarg: str) -> bool:
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return False
    for param in sig.parameters.values():
        if param.kind == inspect.Parameter.VAR_KEYWORD or param.name == kwarg:
            return True
    return False


def _call_chat(
    client: Any,
    system_prompt: str,
    user_prompt: str,
    *,
    temperature: float = 0.2,
    json_mode: bool = False,
    max_tokens: int | None = None,
) -> str:
    kwargs: dict[str, Any] = {"temperature": temperature, "json_mode": json_mode}
    if max_tokens is not None and _accepts_kwarg(client.chat, "max_tokens"):
        kwargs["max_tokens"] = max_tokens
    return client.chat(system_prompt, user_prompt, **kwargs)


def _call_chat_json(
    client: Any,
    system_prompt: str,
    user_prompt: str,
    *,
    schema: dict[str, Any] | None = None,
    temperature: float = 0.1,
    max_tokens: int | None = None,
) -> dict[str, Any]:
    kwargs: dict[str, Any] = {"schema": schema, "temperature": temperature}
    if max_tokens is not None and _accepts_kwarg(client.chat_json, "max_tokens"):
        kwargs["max_tokens"] = max_tokens
    return client.chat_json(system_prompt, user_prompt, **kwargs)


class LLMClient:
    """OpenAI-compatible client with automatic Groq (Qwen) -> OpenRouter (free) -> DeepSeek failover,
    proactive token-budget routing, and sliding-window pacing."""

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
                "No LLM provider configured. Set LLM_API_KEY (Groq), OPENROUTER_API_KEY / "
                "LLM_FALLBACK_API_KEY (OpenRouter), and/or DEEPSEEK_API_KEY in .env."
            )
        self.timeout = timeout
        self.max_retries = max_retries
        self.retry_base_delay = retry_base_delay
        self._clients: dict[str, Any] = {}
        self._cooldowns: dict[str, float] = {}
        # Sliding 60s token usage per provider: list of (monotonic_ts, input_tokens, output_tokens)
        self._usage_log: dict[str, list[tuple[float, int, int]]] = {}
        self._last_call_ts: dict[str, float] = {}

    @staticmethod
    def _load_providers_from_env() -> list[ProviderConfig]:
        providers: list[ProviderConfig] = []

        # Primary: Groq Free Tier (Qwen only)
        primary_key = os.getenv("LLM_API_KEY", "").strip()
        if primary_key:
            primary_base = os.getenv("LLM_BASE_URL", DEFAULT_PRIMARY_BASE_URL).strip()
            primary_models = _parse_model_list("LLM_MODELS", "LLM_MODEL", DEFAULT_PRIMARY_MODELS)
            is_groq = "groq.com" in primary_base.lower()
            groq_otpm = int(os.getenv("GROQ_OTPM_LIMIT", "1000")) if is_groq else None
            groq_itpm = int(os.getenv("GROQ_ITPM_LIMIT", "7000")) if is_groq else None
            groq_interval = float(os.getenv("GROQ_MIN_INTERVAL", "2.0")) if is_groq else 0.0
            for idx, model in enumerate(primary_models, start=1):
                providers.append(
                    ProviderConfig(
                        name=f"primary-{idx}",
                        api_key=primary_key,
                        base_url=primary_base,
                        model=model,
                        otpm_limit=groq_otpm,
                        itpm_limit=groq_itpm,
                        min_interval_seconds=groq_interval,
                    )
                )

        # Fallback 1: OpenRouter Free Tier (supports OPENROUTER_API_KEY or legacy LLM_FALLBACK_API_KEY)
        openrouter_key = (
            os.getenv("OPENROUTER_API_KEY", "").strip()
            or os.getenv("LLM_FALLBACK_API_KEY", "").strip()
        )
        if openrouter_key:
            openrouter_base = (
                os.getenv("OPENROUTER_BASE_URL", "").strip()
                or os.getenv("LLM_FALLBACK_BASE_URL", DEFAULT_OPENROUTER_BASE_URL).strip()
            )
            openrouter_models = _parse_model_list(
                "OPENROUTER_MODELS",
                "OPENROUTER_MODEL",
                _parse_model_list("LLM_FALLBACK_MODELS", "LLM_FALLBACK_MODEL", DEFAULT_OPENROUTER_MODELS),
            )
            headers = None
            is_openrouter = "openrouter.ai" in openrouter_base.lower()
            if is_openrouter:
                headers = {"X-Title": "AutoLoopAndJudging-CodeforcesTracker"}
            or_interval = float(os.getenv("OPENROUTER_MIN_INTERVAL", "1.5")) if is_openrouter else 0.0
            for idx, model in enumerate(openrouter_models, start=1):
                providers.append(
                    ProviderConfig(
                        name=f"openrouter-{idx}",
                        api_key=openrouter_key,
                        base_url=openrouter_base,
                        model=model,
                        extra_headers=headers,
                        min_interval_seconds=or_interval,
                    )
                )

        # Fallback 2: DeepSeek Platform
        deepseek_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
        if deepseek_key:
            deepseek_base = os.getenv("DEEPSEEK_BASE_URL", DEFAULT_DEEPSEEK_BASE_URL).strip()
            deepseek_models = _parse_model_list(
                "DEEPSEEK_MODELS", "DEEPSEEK_MODEL", DEFAULT_DEEPSEEK_MODELS
            )
            for idx, model in enumerate(deepseek_models, start=1):
                providers.append(
                    ProviderConfig(
                        name=f"deepseek-{idx}",
                        api_key=deepseek_key,
                        base_url=deepseek_base,
                        model=model,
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
                # Disable SDK internal retries so 429/errors immediately fail over to the next model
                "max_retries": 0,
            }
            if provider.extra_headers:
                kwargs["default_headers"] = provider.extra_headers
            self._clients[client_key] = OpenAI(**kwargs)
        return self._clients[client_key]

    @staticmethod
    def _status_code(exc: Exception) -> int | None:
        code = getattr(exc, "status_code", None)
        if isinstance(code, int):
            return code
        msg = str(exc)
        match = re.search(r"Error code:\s*(\d{3})\b", msg)
        if match:
            return int(match.group(1))
        return None

    @classmethod
    def _is_rate_limit(cls, exc: Exception) -> bool:
        code = cls._status_code(exc)
        if code in RATE_LIMIT_STATUS_CODES:
            return True
        msg = str(exc).lower()
        return "429" in msg or "rate limit" in msg or "too many requests" in msg

    @staticmethod
    def _is_request_too_large(exc: Exception) -> bool:
        msg = str(exc).lower()
        return "request too large" in msg or "expected output tokens exceed" in msg

    @classmethod
    def _is_non_retryable(cls, exc: Exception) -> bool:
        code = cls._status_code(exc)
        return code in NON_RETRYABLE_STATUS_CODES

    @staticmethod
    def _extract_cooldown_seconds(exc: Exception, default: float = 30.0) -> float:
        response = getattr(exc, "response", None)
        headers = getattr(response, "headers", None)
        if headers:
            retry_after = headers.get("retry-after") or headers.get("Retry-After")
            if retry_after:
                try:
                    return max(2.0, min(120.0, float(retry_after) + 1.0))
                except ValueError:
                    pass

        match = RETRY_AFTER_RE.search(str(exc))
        if match:
            val = float(match.group(1))
            unit = (match.group(2) or "s").lower()
            if unit == "ms":
                val /= 1000.0
            elif unit == "m":
                val *= 60.0
            return max(2.0, min(120.0, val + 1.0))

        return default

    def _prune_usage(self, provider_name: str, now: float) -> list[tuple[float, int, int]]:
        window = [e for e in self._usage_log.get(provider_name, []) if now - e[0] < 60.0]
        self._usage_log[provider_name] = window
        return window

    def _record_usage(self, provider_name: str, input_tokens: int, output_tokens: int) -> None:
        now = time.monotonic()
        window = self._prune_usage(provider_name, now)
        window.append((now, max(0, input_tokens), max(0, output_tokens)))
        self._last_call_ts[provider_name] = now

    @staticmethod
    def _fits_single_request_limit(provider: ProviderConfig, est_in: int, est_out: int) -> bool:
        if provider.otpm_limit is not None and est_out > int(provider.otpm_limit * 0.92):
            return False
        if provider.itpm_limit is not None and est_in > int(provider.itpm_limit * 0.92):
            return False
        return True

    def _window_wait_seconds(self, provider: ProviderConfig, est_in: int, est_out: int, now: float) -> float:
        if provider.otpm_limit is None and provider.itpm_limit is None:
            return 0.0
        window = self._prune_usage(provider.name, now)
        if not window:
            return 0.0

        used_in = sum(e[1] for e in window)
        used_out = sum(e[2] for e in window)
        wait_sec = 0.0

        if provider.otpm_limit is not None and used_out + est_out > int(provider.otpm_limit * 0.95):
            # Find earliest timestamp whose expiry frees enough OTPM
            running = used_out
            for ts, _i, o in sorted(window, key=lambda e: e[0]):
                running -= o
                if running + est_out <= int(provider.otpm_limit * 0.95):
                    wait_sec = max(wait_sec, (ts + 60.5) - now)
                    break
            else:
                wait_sec = max(wait_sec, (window[-1][0] + 60.5) - now)

        if provider.itpm_limit is not None and used_in + est_in > int(provider.itpm_limit * 0.95):
            running = used_in
            for ts, i, _o in sorted(window, key=lambda e: e[0]):
                running -= i
                if running + est_in <= int(provider.itpm_limit * 0.95):
                    wait_sec = max(wait_sec, (ts + 60.5) - now)
                    break
            else:
                wait_sec = max(wait_sec, (window[-1][0] + 60.5) - now)

        return max(0.0, wait_sec)

    def _ordered_providers(self, est_in: int = 0, est_out: int = 0) -> list[ProviderConfig]:
        """Return providers that fit the request and are not on cooldown/budget-exhausted first."""
        now = time.monotonic()

        # Skip providers whose per-minute ceiling is smaller than this single request
        eligible = [p for p in self.providers if self._fits_single_request_limit(p, est_in, est_out)]
        if eligible and len(eligible) < len(self.providers):
            skipped = [p.name for p in self.providers if p not in eligible]
            logger.info(
                "Routing request (~%d in / ~%d out tokens) past %s to avoid guaranteed 429.",
                est_in,
                est_out,
                ", ".join(skipped),
            )
        pool = eligible or list(self.providers)

        ready: list[ProviderConfig] = []
        delayed: list[tuple[float, ProviderConfig]] = []
        for p in pool:
            cd_wait = max(0.0, self._cooldowns.get(p.name, 0.0) - now)
            win_wait = self._window_wait_seconds(p, est_in, est_out, now)
            total_wait = max(cd_wait, win_wait)
            if total_wait <= 0.0:
                ready.append(p)
            else:
                delayed.append((total_wait, p))

        if ready:
            return ready

        # All eligible providers are cooling down or at budget: wait for the soonest one
        delayed.sort(key=lambda pair: pair[0])
        wait_sec, soonest = delayed[0]
        if wait_sec > 0:
            logger.info(
                "All eligible LLM providers are at rate/token limit; waiting %.1fs for %s (%s).",
                wait_sec,
                soonest.name,
                soonest.model,
            )
            time.sleep(wait_sec)
        self._cooldowns.pop(soonest.name, None)
        return [p for _, p in delayed]

    def _pace_provider(self, provider: ProviderConfig) -> None:
        if provider.min_interval_seconds <= 0:
            return
        last_ts = self._last_call_ts.get(provider.name)
        if last_ts is None:
            return
        elapsed = time.monotonic() - last_ts
        remaining = provider.min_interval_seconds - elapsed
        if remaining > 0:
            time.sleep(remaining)

    def chat(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        temperature: float = 0.2,
        json_mode: bool = False,
        max_tokens: int | None = None,
    ) -> str:
        """Send a chat completion request, routing by token budget and failing over across providers."""
        last_error: Exception | None = None
        est_in = _estimate_tokens(system_prompt) + _estimate_tokens(user_prompt) + 32
        est_out = max_tokens if max_tokens is not None else min(900, max(256, est_in // 2))
        candidates = self._ordered_providers(est_in=est_in, est_out=est_out)
        had_failure = False

        for provider in candidates:
            client = self._get_client(provider)
            use_json_mode = json_mode
            for attempt in range(self.max_retries + 1):
                try:
                    self._pace_provider(provider)
                    req: dict[str, Any] = {
                        "model": provider.model,
                        "temperature": temperature,
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                    }
                    if use_json_mode:
                        req["response_format"] = {"type": "json_object"}
                    # Only enforce max_tokens on OTPM-constrained providers (e.g. Groq).
                    # Reasoning models on OpenRouter/DeepSeek consume max_tokens for internal
                    # thinking and return empty `message.content` if capped tightly.
                    if max_tokens is not None and provider.otpm_limit is not None:
                        req["max_tokens"] = max_tokens

                    resp = client.chat.completions.create(**req)
                    raw_content = (resp.choices[0].message.content or "").strip()
                    content = THINK_BLOCK_RE.sub("", raw_content).strip()

                    usage = getattr(resp, "usage", None)
                    actual_in = getattr(usage, "prompt_tokens", None) or est_in
                    actual_out = getattr(usage, "completion_tokens", None) or _estimate_tokens(raw_content)
                    self._record_usage(provider.name, int(actual_in), int(actual_out))

                    if not content:
                        raise RuntimeError(f"Empty response from {provider.name} ({provider.model})")
                    if had_failure or provider != self.providers[0]:
                        logger.info("LLM call succeeded on %s (%s).", provider.name, provider.model)
                    return content
                except Exception as exc:
                    last_error = exc
                    had_failure = True
                    logger.warning(
                        "LLM call failed on %s (%s), attempt %d/%d: %s",
                        provider.name,
                        provider.model,
                        attempt + 1,
                        self.max_retries + 1,
                        exc,
                    )
                    if use_json_mode and "response_format" in str(exc).lower():
                        logger.info(
                            "Retrying %s (%s) without response_format constraint.",
                            provider.name,
                            provider.model,
                        )
                        use_json_mode = False
                        continue
                    if self._is_request_too_large(exc):
                        logger.info(
                            "Request too large for %s (%s); switching immediately to next model.",
                            provider.name,
                            provider.model,
                        )
                        break
                    if self._is_rate_limit(exc):
                        cooldown = self._extract_cooldown_seconds(exc)
                        self._cooldowns[provider.name] = time.monotonic() + cooldown
                        logger.info(
                            "Rate limited on %s (%s); cooling down %.1fs and switching to next model.",
                            provider.name,
                            provider.model,
                            cooldown,
                        )
                        break
                    if self._is_non_retryable(exc):
                        break
                    if attempt < self.max_retries:
                        time.sleep(self.retry_base_delay * (2**attempt))

            logger.info("Switching from %s (%s) to next configured LLM provider.", provider.name, provider.model)

        raise RuntimeError(f"All LLM providers failed. Last error: {last_error}") from last_error

    def chat_json(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        schema: dict[str, Any] | None = None,
        temperature: float = 0.1,
        max_tokens: int | None = None,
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
                max_tokens=max_tokens,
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


def _strip_non_prose(text: str) -> str:
    cleaned = FENCED_CODE_RE.sub(" ", text)
    cleaned = LATEX_BLOCK_RE.sub(" ", cleaned)
    cleaned = LATEX_INLINE_RE.sub(" ", cleaned)
    cleaned = INLINE_CODE_RE.sub(" ", cleaned)
    cleaned = URL_RE.sub(" ", cleaned)
    return cleaned


def is_vietnamese_text(text: str) -> bool:
    """Heuristically verify that prose (excluding code/LaTeX/URLs) is written in Vietnamese."""
    prose = _strip_non_prose(text)
    letters = [ch for ch in prose if ch.isalpha()]
    if len(letters) < 20:
        return True

    cjk_count = len(CJK_RE.findall(prose))
    # Allow brief parenthetical Chinese titles/names, but reject untranslated Chinese prose
    if cjk_count > 20 and (cjk_count / len(letters)) > 0.08:
        return False

    vi_count = len(VI_DIACRITIC_RE.findall(prose))
    if len(letters) >= 40 and vi_count == 0:
        return False

    return True


def ensure_vietnamese(
    client: LLMClient,
    text: str,
    *,
    context_label: str = "nội dung",
) -> str:
    """Guarantee LLM prose output is in Vietnamese; perform one translation/rewrite pass if not."""
    if not text or is_vietnamese_text(text):
        return text

    logger.warning(
        "Detected non-Vietnamese prose in %s; running mandatory Vietnamese rewrite pass.",
        context_label,
    )
    system_prompt = (
        "Bạn là biên tập viên chuyên ngành lập trình thi đấu tiếng Việt. "
        "Chuyển đổi TOÀN BỘ văn bản sau sang 100% tiếng Việt có dấu tự nhiên, chính xác. "
        "KHÔNG để sót đoạn tiếng Trung hay tiếng Anh trong phần giải thích. "
        "TUYỆT ĐỐI GIỮ NGUYÊN: các khối code (```...```), công thức LaTeX ($...$, $$...$$), URL, "
        "số liệu thống kê, tên thuật toán tiếng Anh chuyên ngành và tên bài báo/tác giả gốc (nếu có). "
        "Chỉ trả về nội dung tiếng Việt đã chỉnh sửa, không thêm lời bình luận."
    )
    budget = min(3000, max(500, _estimate_tokens(text) + 200))
    rewritten = _call_chat(client, system_prompt, text, temperature=0.1, max_tokens=budget)
    return rewritten or text


def generate_reason(
    client: LLMClient,
    algo: dict[str, Any],
    focus_rule: dict[str, Any],
    tag_metrics: dict[str, Any],
    revision_instructions: list[str] | None = None,
) -> str:
    """Generate the data-backed Vietnamese explanation ('vì sao hợp với bạn')."""
    system_prompt = (
        "Bạn là huấn luyện viên lập trình thi đấu Codeforces chuyên sâu về các thuật toán từ luận văn "
        "đội tuyển quốc gia Trung Quốc (IOI 国家集训队论文) và tài liệu nghiên cứu thuật toán. "
        "Viết đoạn giải thích ngắn gọn (3-5 câu) giải thích vì sao thuật toán này phù hợp với người dùng. "
        "BẮT BUỘC: TOÀN BỘ đoạn văn PHẢI viết 100% bằng tiếng Việt có dấu tự nhiên (không viết bằng tiếng Anh hay tiếng Trung). "
        "BẮT BUỘC: trích dẫn chính xác số liệu được cung cấp, nêu rõ quy tắc ưu tiên (focus rule) đã kích hoạt. "
        "Nếu dữ liệu có `paper_ref` (bài báo / 国家集训队论文 gốc), BẮT BUỘC trích dẫn rõ tên paper, tác giả, năm "
        "và nêu giá trị thực chiến của kỹ thuật này trong lập trình thi đấu. "
        "KHÔNG được bịa thêm bất kỳ con số hay tên paper nào không có trong dữ liệu."
    )
    payload = {
        "algorithm": algo["name"],
        "zh_name": algo.get("zh_name"),
        "origin": algo.get("origin"),
        "paper_ref": algo.get("paper_ref"),
        "algorithm_tags": algo.get("tags", []),
        "level_range": [algo.get("level_min"), algo.get("level_max")],
        "triggered_focus_rule": focus_rule,
        "tag_metrics": tag_metrics,
    }
    user_prompt = f"Dữ liệu đầu vào:\n```json\n{json.dumps(payload, ensure_ascii=False, indent=2)}\n```"
    if revision_instructions:
        user_prompt += "\n\nYêu cầu chỉnh sửa từ giám khảo:\n- " + "\n- ".join(revision_instructions)

    out = _call_chat(client, system_prompt, user_prompt, temperature=0.2, max_tokens=450)
    return ensure_vietnamese(client, out, context_label=f"reason_vi ({algo['name']})")


def _translation_cache_path(blog: dict[str, Any], cache_dir: str | Path) -> Path:
    key_raw = f"{blog.get('url', '')}||{blog.get('content', '')}"
    digest = hashlib.sha256(key_raw.encode("utf-8")).hexdigest()[:16]
    return Path(cache_dir) / f"{digest}.md"


def translate_blog(
    client: LLMClient,
    blog: dict[str, Any],
    translation_cfg: dict[str, Any],
    revision_instructions: list[str] | None = None,
    *,
    cache_dir: str | Path | None = None,
) -> str:
    """Translate a Codeforces or Chinese blog to Vietnamese in chunks while preserving code, LaTeX, and URLs."""
    # Use local cache on initial pass (when no revision is requested)
    effective_cache_dir: Path | None = None
    if revision_instructions is None:
        if cache_dir is not None:
            effective_cache_dir = Path(cache_dir)
        elif type(client) is LLMClient and translation_cfg.get("use_cache", True):
            effective_cache_dir = Path(translation_cfg.get("cache_dir", ".cache/translations"))

    if effective_cache_dir is not None:
        cpath = _translation_cache_path(blog, effective_cache_dir)
        if cpath.exists():
            try:
                cached_md = cpath.read_text(encoding="utf-8").strip()
                if cached_md and is_vietnamese_text(cached_md):
                    logger.info("Loaded blog translation from cache (%s).", cpath)
                    return cached_md
            except Exception as exc:
                logger.warning("Failed reading translation cache %s: %s", cpath, exc)

    chunk_chars = int(translation_cfg.get("chunk_chars", 8000))
    keep_list = ", ".join(translation_cfg.get("keep_untranslated", ["code_blocks", "latex", "urls", "algorithm_names"]))

    system_prompt = (
        "Bạn là dịch giả chuyên ngành lập trình thi đấu (competitive programming). "
        "Bài viết gốc có thể bằng tiếng Trung hoặc tiếng Anh. "
        "BẮT BUỘC dịch TOÀN BỘ nội dung sang 100% tiếng Việt có dấu tự nhiên, chính xác; KHÔNG để sót đoạn tiếng Trung hay tiếng Anh. "
        "Giữ nguyên thuật ngữ lập trình thi đấu tiếng Anh chuyên ngành phổ biến. "
        f"TUYỆT ĐỐI GIỮ NGUYÊN KHÔNG DỊCH VÀ KHÔNG SỬA: {keep_list}. "
        "Không bịa thêm nội dung, không thay đổi độ phức tạp hay điều kiện biên."
    )

    chunks = chunk_text(blog.get("content", ""), max_chars=chunk_chars)
    translated_parts: list[str] = []
    for idx, chunk in enumerate(chunks, start=1):
        user_prompt = f"Phần {idx}/{len(chunks)} của bài viết:\n\n{chunk}"
        if revision_instructions:
            user_prompt += "\n\nLưu ý chỉnh sửa từ giám khảo:\n- " + "\n- ".join(revision_instructions)
        # Estimate output tokens from chunk size; large chunks auto-route past Groq's 1000 OTPM cap
        chunk_max_tokens = min(4000, max(1200, _estimate_tokens(chunk) + 400))
        part = _call_chat(client, system_prompt, user_prompt, temperature=0.1, max_tokens=chunk_max_tokens)
        part = ensure_vietnamese(client, part, context_label=f"translation_vi chunk {idx}/{len(chunks)}")
        translated_parts.append(part)

    header_lines: list[str] = [f"# {blog.get('title', 'Untitled Blog')}"]
    if translation_cfg.get("include_author", True):
        header_lines.append(f"- **Tác giả / Nguồn:** {blog.get('author', 'Không rõ')}")
    if translation_cfg.get("include_original_link", True):
        header_lines.append(f"- **Bài gốc:** {blog.get('url', '')}")
    header_lines.append("")

    result = "\n".join(header_lines) + "\n" + "\n\n".join(translated_parts)

    if effective_cache_dir is not None and is_vietnamese_text(result):
        try:
            effective_cache_dir.mkdir(parents=True, exist_ok=True)
            _translation_cache_path(blog, effective_cache_dir).write_text(result, encoding="utf-8")
        except Exception as exc:
            logger.warning("Failed writing translation cache: %s", exc)

    return result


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
        "BẮT BUỘC viết 100% bằng tiếng Việt có dấu tự nhiên (không viết tiếng Anh hay tiếng Trung). "
        f"Tóm tắt KHÔNG ĐƯỢC vượt quá {max_words} từ. "
        "Bắt buộc có đầy đủ tất cả các mục sau:\n"
        f"{sections_md}\n"
        "Nếu bài viết gốc không đề cập đến mục nào, ghi rõ: 'Bài viết gốc không đề cập' — KHÔNG được bịa thêm. "
        "Giữ nguyên công thức LaTeX, độ phức tạp và tên thuật toán."
    )

    source_excerpt = translated_text[:9000]
    user_prompt = (
        f"Tiêu đề bài viết: {blog.get('title', '')}\n"
        f"Tác giả: {blog.get('author', '')}\n\n"
        f"Nội dung:\n{source_excerpt}"
    )
    if revision_instructions:
        user_prompt += "\n\nYêu cầu chỉnh sửa từ giám khảo:\n- " + "\n- ".join(revision_instructions)

    out = _call_chat(client, system_prompt, user_prompt, temperature=0.2, max_tokens=650)
    return ensure_vietnamese(client, out, context_label=f"summary_vi ({blog.get('title', 'blog')})")


def generate_reason_and_summary(
    client: LLMClient,
    algo: dict[str, Any],
    focus_rule: dict[str, Any],
    tag_metrics: dict[str, Any],
    blog: dict[str, Any],
    translated_text: str,
    summary_cfg: dict[str, Any],
    revision_instructions: list[str] | None = None,
) -> tuple[str, str]:
    """Generate both `reason_vi` and `summary_vi` in a single LLM call to save API requests."""
    max_words = int(summary_cfg.get("max_words", 300))
    sections = summary_cfg.get(
        "sections",
        ["Ý tưởng chính", "Khi nào dùng", "Độ phức tạp", "Cách cài đặt (tóm tắt)", "Lỗi thường gặp"],
    )
    sections_md = "\n".join(f"- **{sec}**" for sec in sections)

    system_prompt = (
        "Bạn là huấn luyện viên lập trình thi đấu Codeforces tiếng Việt. "
        "Thực hiện ĐỒNG THỜI 2 phần sau, BẮT BUỘC viết 100% bằng tiếng Việt có dấu tự nhiên, "
        "KHÔNG bịa số liệu hay nội dung không có trong dữ liệu, giữ nguyên LaTeX/độ phức tạp/tên thuật toán.\n\n"
        "Định dạng đầu ra BẮT BUỘC dùng đúng 2 thẻ đánh dấu:\n"
        "<<<REASON_VI>>>\n"
        "(3-5 câu giải thích vì sao thuật toán phù hợp với người dùng; trích dẫn chính xác số liệu, "
        "nêu rõ focus rule đã kích hoạt; nếu có `paper_ref` thì nêu tên paper, tác giả, năm và giá trị thực chiến)\n"
        "<<<SUMMARY_VI>>>\n"
        f"(Tóm tắt bài viết KHÔNG QUÁ {max_words} từ, bắt buộc có đủ các mục:\n{sections_md}\n"
        "Nếu bài gốc không đề cập mục nào, ghi rõ: 'Bài viết gốc không đề cập')"
    )
    payload = {
        "algorithm": algo["name"],
        "zh_name": algo.get("zh_name"),
        "origin": algo.get("origin"),
        "paper_ref": algo.get("paper_ref"),
        "algorithm_tags": algo.get("tags", []),
        "level_range": [algo.get("level_min"), algo.get("level_max")],
        "triggered_focus_rule": focus_rule,
        "tag_metrics": tag_metrics,
    }
    user_prompt = (
        f"Dữ liệu thuật toán:\n```json\n{json.dumps(payload, ensure_ascii=False)}\n```\n\n"
        f"Tiêu đề bài viết: {blog.get('title', '')}\n"
        f"Tác giả: {blog.get('author', '')}\n\n"
        f"Nội dung bài viết (trích):\n{translated_text[:8000]}"
    )
    if revision_instructions:
        user_prompt += "\n\nYêu cầu chỉnh sửa từ giám khảo:\n- " + "\n- ".join(revision_instructions)

    raw = _call_chat(client, system_prompt, user_prompt, temperature=0.2, max_tokens=900)
    match = re.search(
        r"<<<REASON_VI>>>\s*(.*?)\s*<<<SUMMARY_VI>>>\s*(.*)",
        raw,
        flags=re.DOTALL,
    )
    if match:
        reason_vi = ensure_vietnamese(client, match.group(1).strip(), context_label=f"reason_vi ({algo['name']})")
        summary_vi = ensure_vietnamese(
            client, match.group(2).strip(), context_label=f"summary_vi ({blog.get('title', 'blog')})"
        )
        if reason_vi and summary_vi:
            return reason_vi, summary_vi

    # Fallback if markers were omitted (e.g. simple mock or model formatting drift)
    reason_vi = generate_reason(client, algo, focus_rule, tag_metrics, revision_instructions=revision_instructions)
    summary_vi = summarize_blog(client, blog, translated_text, summary_cfg, revision_instructions=revision_instructions)
    return reason_vi, summary_vi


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
    used_blog_urls: set[str] = set()

    for item in state.get("suggested", []):
        for bid in item.get("blog_ids", []):
            try:
                used_blog_ids.add(int(bid))
            except (TypeError, ValueError):
                pass
        for u in item.get("blog_urls", []):
            if isinstance(u, str) and u.strip():
                used_blog_urls.add(u.strip().rstrip("/"))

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
    blog_source = (blog.get("source") or "").strip().lower()
    blog_cfg = sug_cfg["learning_material"]["blog"]
    chinese_domains = blog_cfg.get("chinese_domains", [])
    skip_used_blogs = bool(blog_cfg.get("skip_used_blogs", True))

    if is_fallback_doc:
        trusted = sug_cfg.get("trusted_doc_domains", [])
        if not any(domain in blog_url for domain in trusted):
            failed.append(
                {"id": "blog_url_valid", "reason": f"Fallback URL '{blog_url}' is not in trusted_doc_domains."}
            )
    elif blog_source == "chinese_blog" or any(domain in blog_url for domain in chinese_domains):
        if not any(domain in blog_url for domain in chinese_domains):
            failed.append(
                {"id": "blog_url_valid", "reason": f"Chinese blog URL '{blog_url}' is not in chinese_domains."}
            )
        elif skip_used_blogs and blog_url.rstrip("/") in used_blog_urls:
            failed.append({"id": "blog_url_valid", "reason": f"Chinese blog URL '{blog_url}' was already used."})
    else:
        match = BLOG_URL_RE.match(blog_url)
        if not match:
            failed.append({"id": "blog_url_valid", "reason": f"Invalid Codeforces blog URL: '{blog_url}'."})
        else:
            blog_id = int(match.group(1))
            if skip_used_blogs and blog_id in used_blog_ids:
                failed.append({"id": "blog_url_valid", "reason": f"Blog ID {blog_id} was already used."})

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


def _compact_rubric_summary(rubric: dict[str, Any]) -> str:
    """Build a concise text summary of rubric criteria to avoid sending thousands of redundant JSON tokens."""
    lines = ["Criteria (score 0-5 each):"]
    for c in rubric.get("criteria", []):
        cid = c["id"]
        w = c["weight"]
        ev = c.get("evaluates", "")
        anchors = c.get("anchors", {})
        a5 = anchors.get("5", "")
        a2 = anchors.get("2", "")
        a0 = anchors.get("0", "")
        lines.append(f"- {cid} (weight {w}): {ev} | 5={a5}; 2={a2}; 0={a0}")
    return "\n".join(lines)


TRANSLATION_ISSUE_KEYWORDS = (
    "translat",
    "dịch",
    "bản dịch",
    "chinese",
    "tiếng trung",
    "english",
    "tiếng anh",
    "untranslated",
    "code block",
    "latex",
    "attribution",
    "tác giả",
    "bài gốc",
)


def _issues_mention_translation(verdict: dict[str, Any]) -> bool:
    texts: list[str] = []
    for issue in verdict.get("issues", []):
        if isinstance(issue, dict):
            texts.append(str(issue.get("note", "")))
    for instr in verdict.get("revision_instructions", []):
        texts.append(str(instr))
    blob = " ".join(texts).lower()
    return any(kw in blob for kw in TRANSLATION_ISSUE_KEYWORDS)


def judge_suggestion(
    client: LLMClient,
    suggestion: dict[str, Any],
    context: dict[str, Any],
    rubric: dict[str, Any],
    retries_used: int = 0,
) -> dict[str, Any]:
    """Score a suggestion against config/rubric.json and compute weighted_total/decision in code."""
    rubric_text = _compact_rubric_summary(rubric)
    system_prompt = (
        "You are a strict, evidence-based judge for a Codeforces algorithm recommendation pipeline.\n"
        f"{rubric_text}\n"
        "Rules:\n"
        "- Judge only the provided content; quote concrete evidence for any score < 4; never fix content yourself.\n"
        "- MANDATORY LANGUAGE CHECK: `reason_vi`, `translation_vi_excerpt`, and `summary_vi` MUST be in natural Vietnamese "
        "(only code blocks, LaTeX, URLs, standard CP terms, and original paper titles may stay untranslated). "
        "If untranslated Chinese/English prose remains, score `translation_summary_accuracy` and/or `presentation` <= 2.\n"
        "- Return ONLY valid JSON with keys: algorithm (str), scores ({fit_with_weaknesses, difficulty_fit, blog_quality, "
        "translation_summary_accuracy, presentation}: int 0-5), weighted_total (float 0-5), decision (accept|revise|drop), "
        "issues ([{criterion, note}]), revision_instructions ([str])."
    )
    user_prompt = json.dumps(
        {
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
                "blog_source_excerpt": ((suggestion.get("blog") or {}).get("content") or "")[:2500],
                "translation_vi_excerpt": (suggestion.get("translation_vi") or "")[:2500],
                "summary_vi": suggestion.get("summary_vi", ""),
            },
        },
        ensure_ascii=False,
    )

    result = _call_chat_json(
        client,
        system_prompt,
        user_prompt,
        schema=rubric["judge_output_schema"],
        temperature=0.1,
        max_tokens=700,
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
    """Run deterministic pre-checks, then execute a targeted Writer -> Judge -> Revise loop."""
    suggestion: dict[str, Any] = {
        "algorithm": algo["name"],
        "zh_name": algo.get("zh_name"),
        "origin": algo.get("origin"),
        "paper_ref": algo.get("paper_ref"),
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
    min_score = int(rubric["decision"]["min_score_per_criterion"])
    learning_cfg = topic_cfg["suggestion"]["learning_material"]
    translation_cfg = dict(learning_cfg["translation"])
    runtime_cache = topic_cfg.get("runtime", {}).get("cache", {})
    if "translation_cache_dir" in runtime_cache and "cache_dir" not in translation_cfg:
        translation_cfg["cache_dir"] = runtime_cache["translation_cache_dir"]

    revision_instructions: list[str] | None = None
    verdict: dict[str, Any] = {}

    for attempt in range(max_retries + 1):
        if attempt == 0:
            suggestion["translation_vi"] = translate_blog(client, blog, translation_cfg)
            reason_vi, summary_vi = generate_reason_and_summary(
                client,
                algo,
                focus_rule,
                tag_metrics,
                blog,
                suggestion["translation_vi"],
                learning_cfg["summary"],
            )
            suggestion["reason_vi"] = reason_vi
            suggestion["summary_vi"] = summary_vi
        else:
            scores = verdict.get("scores", {})
            need_reason = int(scores.get("fit_with_weaknesses", 5)) < 4
            need_translation = (
                int(scores.get("translation_summary_accuracy", 5)) < 4
                and _issues_mention_translation(verdict)
            )
            need_summary = (
                int(scores.get("translation_summary_accuracy", 5)) < 4
                or int(scores.get("presentation", 5)) < 4
            )
            if not (need_reason or need_translation or need_summary):
                need_reason = True
                need_summary = True

            logger.info(
                "Targeted revision %d for '%s' (reason=%s, translation=%s, summary=%s).",
                attempt,
                algo["name"],
                need_reason,
                need_translation,
                need_summary,
            )
            if need_translation:
                suggestion["translation_vi"] = translate_blog(
                    client, blog, translation_cfg, revision_instructions=revision_instructions
                )
            if need_reason and need_summary:
                reason_vi, summary_vi = generate_reason_and_summary(
                    client,
                    algo,
                    focus_rule,
                    tag_metrics,
                    blog,
                    suggestion["translation_vi"],
                    learning_cfg["summary"],
                    revision_instructions=revision_instructions,
                )
                suggestion["reason_vi"] = reason_vi
                suggestion["summary_vi"] = summary_vi
            else:
                if need_reason:
                    suggestion["reason_vi"] = generate_reason(
                        client, algo, focus_rule, tag_metrics, revision_instructions=revision_instructions
                    )
                if need_summary:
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

        # Fail fast if unfixable criteria (blog_quality or difficulty_fit) triggered the veto
        scores = verdict.get("scores", {})
        if (
            int(scores.get("blog_quality", min_score)) < min_score
            or int(scores.get("difficulty_fit", min_score)) < min_score
        ):
            logger.info(
                "Dropping '%s' early: unfixable criterion below %d (scores=%s).",
                algo["name"],
                min_score,
                scores,
            )
            verdict["decision"] = "drop"
            return suggestion, verdict

        revision_instructions = verdict.get("revision_instructions") or [
            f"{i['criterion']}: {i['note']}" for i in verdict.get("issues", [])
        ]

    return suggestion, verdict
