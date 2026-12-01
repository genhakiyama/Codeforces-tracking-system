"""Self-contained Codeforces research & suggestion loop (`scripts/research_loop.py`).

Run with the project's local `.venv`:
    .venv/bin/python scripts/research_loop.py
    .venv/bin/python scripts/research_loop.py --dry-run --max-new 1
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Ensure project root is on sys.path regardless of current working directory
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from dotenv import load_dotenv

from src.analysis import (
    apply_stagnation,
    attempted_set,
    compute_window,
    is_stagnant,
    lookback_metrics,
    rank_focus_tags,
    resolve_band,
    select_problems,
    solved_set,
    tag_stats,
)
from src.blogs import discover_blog_for_algorithm
from src.candidates import candidates
from src.cf_api import CF
from src.db import TrackerDB, merge_states
from src.llm import (
    DEFAULT_DEEPSEEK_BASE_URL,
    DEFAULT_DEEPSEEK_MODELS,
    DEFAULT_OPENROUTER_BASE_URL,
    DEFAULT_OPENROUTER_MODELS,
    DEFAULT_PRIMARY_BASE_URL,
    DEFAULT_PRIMARY_MODELS,
    LLMClient,
    ProviderConfig,
    run_pre_checks,
    write_and_judge_suggestion,
)
from src.report import render_daily_report, save_blog_translation, update_state_atomic

# =============================================================================
# CODE-CONTROLLED LLM CONFIGURATION (Edit models & parameters directly here)
# Do NOT store LLM settings in config/topic.json.
# =============================================================================
LLM_CONFIG: dict[str, Any] = {
    "timeout_seconds": 60.0,
    "max_retries_per_model": 2,
    "retry_base_delay_seconds": 2.0,
    "providers": [
        # Primary: Groq Free Tier (Qwen only)
        {
            "name": "groq",
            "api_key_envs": ["LLM_API_KEY"],
            "base_url_envs": ["LLM_BASE_URL"],
            "default_base_url": DEFAULT_PRIMARY_BASE_URL,
            "models_envs": ["LLM_MODELS"],
            "model_envs": ["LLM_MODEL"],
            "default_models": list(DEFAULT_PRIMARY_MODELS),
        },
        # Fallback 1: OpenRouter Free Tier (OpenAI-compatible)
        {
            "name": "openrouter",
            "api_key_envs": ["OPENROUTER_API_KEY", "LLM_FALLBACK_API_KEY"],
            "base_url_envs": ["OPENROUTER_BASE_URL", "LLM_FALLBACK_BASE_URL"],
            "default_base_url": DEFAULT_OPENROUTER_BASE_URL,
            "models_envs": ["OPENROUTER_MODELS", "LLM_FALLBACK_MODELS"],
            "model_envs": ["OPENROUTER_MODEL", "LLM_FALLBACK_MODEL"],
            "default_models": list(DEFAULT_OPENROUTER_MODELS),
            "extra_headers": {"X-Title": "AutoLoopAndJudging-CodeforcesTracker"},
        },
        # Fallback 2: DeepSeek Platform (OpenAI-compatible)
        {
            "name": "deepseek",
            "api_key_envs": ["DEEPSEEK_API_KEY"],
            "base_url_envs": ["DEEPSEEK_BASE_URL"],
            "default_base_url": DEFAULT_DEEPSEEK_BASE_URL,
            "models_envs": ["DEEPSEEK_MODELS"],
            "model_envs": ["DEEPSEEK_MODEL"],
            "default_models": list(DEFAULT_DEEPSEEK_MODELS),
        },
    ],
}

logger = logging.getLogger("research_loop")


# =============================================================================
# 1. Bootstrap & Config Loading
# =============================================================================


def resolve_path(rel_or_abs: str | Path) -> Path:
    """Resolve paths relative to PROJECT_ROOT so all artifacts stay zero-footprint inside the repo."""
    p = Path(rel_or_abs)
    return p if p.is_absolute() else PROJECT_ROOT / p


def load_json(path: Path) -> Any:
    if not path.exists():
        raise FileNotFoundError(f"Required config/data file not found: {path}")
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def setup_logging(log_file: Path) -> None:
    """Log to both stdout (CI-friendly) and logs/codeforces_tracker.log."""
    log_file.parent.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers.clear()

    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    root.addHandler(sh)

    fh = logging.FileHandler(log_file, encoding="utf-8")
    fh.setFormatter(fmt)
    root.addHandler(fh)


def _first_env(names: list[str], default: str = "") -> str:
    for name in names:
        val = os.getenv(name, "").strip()
        if val:
            return val
    return default


def build_llm_client(cfg: dict[str, Any]) -> LLMClient:
    """Construct LLMClient from the code-controlled LLM_CONFIG block above."""
    provider_configs: list[ProviderConfig] = []

    for spec in cfg["providers"]:
        api_key = _first_env(spec.get("api_key_envs") or [spec["api_key_env"]])
        if not api_key:
            continue
        base_url = _first_env(
            spec.get("base_url_envs") or [spec["base_url_env"]],
            spec["default_base_url"],
        )
        raw_models = _first_env(spec.get("models_envs") or [spec["models_env"]])
        single_model = _first_env(
            spec.get("model_envs") or ([spec["model_env"]] if spec.get("model_env") else [])
        )
        if raw_models:
            models = [m.strip() for m in raw_models.split(",") if m.strip()]
        elif single_model:
            models = [single_model, *spec["default_models"]]
        else:
            models = list(spec["default_models"])
        for idx, model in enumerate(dict.fromkeys(models), start=1):
            provider_configs.append(
                ProviderConfig(
                    name=f"{spec['name']}-{idx}",
                    api_key=api_key,
                    base_url=base_url,
                    model=model,
                    extra_headers=spec.get("extra_headers"),
                )
            )

    return LLMClient(
        providers=provider_configs,
        timeout=float(cfg["timeout_seconds"]),
        max_retries=int(cfg["max_retries_per_model"]),
        retry_base_delay=float(cfg["retry_base_delay_seconds"]),
    )


def load_or_init_state(state_path: Path, handle: str) -> dict[str, Any]:
    if state_path.exists():
        return load_json(state_path)
    return {"handle": handle, "updated_at": None, "last_band": None, "suggested": []}


def match_focus_for_algo(
    algo: dict[str, Any],
    focus_tags: list[dict[str, Any]],
    stats: dict[str, dict[str, int]],
) -> tuple[dict[str, Any], dict[str, Any]]:
    algo_tags = set(algo.get("tags", []))
    matched = [ft for ft in focus_tags if ft["tag"] in algo_tags]
    if matched:
        top = matched[0]
        return (
            {"rule": top["rule"], "label": top["label"], "tag": top["tag"]},
            {ft["tag"]: ft["metrics"] for ft in matched},
        )
    return (
        {"rule": "level_progression", "label": "phù hợp với mức độ mục tiêu hiện tại", "tag": None},
        {t: stats.get(t, {"attempts": 0, "wrong": 0, "last_ts": 0}) for t in algo.get("tags", [])},
    )


def rubric_status_label(verdict: dict[str, Any]) -> str:
    """Map config/rubric.json decision (0-5 scale) to VERIFIED / DISPUTED / REJECTED."""
    decision = verdict.get("decision", "drop")
    if decision == "accept":
        return "VERIFIED"
    if decision == "revise":
        return "DISPUTED"
    return "REJECTED"


# =============================================================================
# 2-6. End-to-End Research Loop
# =============================================================================


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Codeforces Research & Suggestion Loop")
    parser.add_argument("--config", default="config/topic.json", help="Path to topic.json")
    parser.add_argument("--rubric", default="config/rubric.json", help="Path to immutable rubric.json")
    parser.add_argument("--handle", default=None, help="Override Codeforces handle")
    parser.add_argument("--max-new", type=int, default=None, help="Override suggestion.max_new_per_run")
    parser.add_argument("--dry-run", action="store_true", help="Skip LLM calls and state/report writes")
    parser.add_argument("--skip-state-write", action="store_true", help="Do not mutate state or Postgres")
    parser.add_argument("--skip-db", action="store_true", help="Skip PostgreSQL even if DATABASE_URI is set")
    return parser.parse_args(argv)


def run_research_loop(args: argparse.Namespace) -> int:
    # Load .env inside project root (GitHub Actions env vars take precedence automatically)
    load_dotenv(dotenv_path=PROJECT_ROOT / ".env", override=False)

    topic_cfg = load_json(resolve_path(args.config))
    rubric = load_json(resolve_path(args.rubric))

    runtime_cfg = topic_cfg.get("runtime", {})
    cache_cfg = runtime_cfg.get("cache", {})
    out_cfg = topic_cfg.get("output", {})
    sug_cfg = topic_cfg["suggestion"]
    adaptive_cfg = topic_cfg["adaptive"]
    tracking_cfg = topic_cfg["tracking"]

    # Ensure zero-footprint local directories exist
    log_path = resolve_path(runtime_cfg.get("log_file", "logs/codeforces_tracker.log"))
    setup_logging(log_path)
    resolve_path(cache_cfg.get("blogs_cache_dir", ".cache/blogs")).mkdir(parents=True, exist_ok=True)
    resolve_path(out_cfg.get("save_to", "reports/codeforces")).mkdir(parents=True, exist_ok=True)
    resolve_path(sug_cfg["learning_material"]["translation"].get("save_to", "reports/codeforces/blogs")).mkdir(
        parents=True, exist_ok=True
    )

    handle = (args.handle or os.getenv("CF_HANDLE") or topic_cfg["handle"]).strip()
    max_new = args.max_new if args.max_new is not None else int(sug_cfg.get("max_new_per_run", 2))
    catalog = load_json(resolve_path(sug_cfg["catalog_file"]))
    state_path = resolve_path(sug_cfg["dedupe"]["state_file"])
    state = load_or_init_state(state_path, handle)

    # Optional PostgreSQL sync (if DATABASE_URI is configured)
    db: TrackerDB | None = None
    db_uri = os.getenv("DATABASE_URI", "").strip()
    if db_uri and not args.skip_db:
        try:
            db = TrackerDB(db_uri)
            db.init_schema()
            state = merge_states(state, db.load_state(handle))
            logger.info("Merged state from PostgreSQL (%d total records).", len(state["suggested"]))
        except Exception as exc:
            logger.warning("PostgreSQL unavailable (%s); using JSON state only.", exc)
            db = None

    now = datetime.now(timezone.utc)
    now_ts = now.timestamp()
    date_str = now.date().isoformat()

    try:
        # 2. Codeforces API Fetcher (with pagination, delay, retries, and .cache/)
        cf = CF(
            delay=runtime_cfg.get("request_delay_seconds", 2),
            timeout=runtime_cfg.get("timeout_seconds", 20),
            retries=runtime_cfg.get("max_retries", 3),
            problemset_cache_file=resolve_path(cache_cfg.get("problemset_cache_file", ".cache/problemset.json")),
            problemset_ttl_hours=cache_cfg.get("problemset_ttl_hours", 24),
            blogs_cache_dir=resolve_path(cache_cfg.get("blogs_cache_dir", ".cache/blogs")),
        )

        logger.info("Fetching Codeforces data for handle='%s'...", handle)
        user = cf.user_info(handle)
        rating = int(user.get("rating") or adaptive_cfg.get("fallback_rating", 800))
        rating_history = cf.user_rating(handle)

        status_src = next(
            (ds for ds in tracking_cfg["data_sources"] if "user.status" in ds["url"]),
            {"page_size": 500, "max_pages": 10},
        )
        subs = cf.all_submissions(
            handle,
            page=int(status_src.get("page_size", 500)),
            max_pages=int(status_src.get("max_pages", 10)),
        )
        problemset = cf.problemset(use_cache=True)
        problemset_index = {
            (p.get("contestId"), p.get("index", "")): p
            for p in problemset
            if p.get("contestId") is not None and p.get("index")
        }

        # 3. Deterministic Metrics & Rating Window
        solved_keys = solved_set(subs)
        attempted_keys = attempted_set(subs)
        ignore_verdicts = tracking_cfg.get("ignore_verdicts_for_wa_rate", [])
        stats = tag_stats(subs, ignore_verdicts)
        metrics = lookback_metrics(
            subs,
            rating_history,
            lookback_hours=float(tracking_cfg.get("lookback_hours", 48)),
            ignore_verdicts=ignore_verdicts,
            now_ts=now_ts,
        )

        band_name = resolve_band(rating, adaptive_cfg["bands"])["name"]
        tier = sug_cfg["difficulty_tiers"][sug_cfg.get("active_tier", "tier_3")]
        bounds = sug_cfg["problem_rating_bounds"]
        lo, hi = compute_window(rating, tier, bounds)

        stag_cfg = adaptive_cfg.get("stagnation", {})
        stagnant = False
        if stag_cfg.get("enabled", False):
            stagnant = is_stagnant(
                rating_history,
                subs,
                no_progress_days=int(stag_cfg.get("no_progress_days", 30)),
                now_ts=now_ts,
            )
            if stagnant:
                lo, hi = apply_stagnation(
                    lo, hi, bounds, stagnant=True, action=stag_cfg.get("action", "lower_window_by_100")
                )

        # 4. Candidate & Problem Filtering
        catalog_tags = {t for entry in catalog for t in entry.get("tags", [])}
        focus_tags = rank_focus_tags(stats, catalog_tags, sug_cfg["focus_priority"], now_ts=now_ts)
        prioritize_papers = bool(
            sug_cfg.get("candidate_filter", {}).get("prioritize_paper_algorithms", False)
        )
        cand_list = candidates(
            catalog,
            state,
            lo,
            hi,
            cooldown_days=int(sug_cfg["dedupe"].get("cooldown_days", 90)),
            focus_tags=focus_tags,
            prioritize_paper_algorithms=prioritize_papers,
            now=now,
        )
        logger.info(
            "Analysis complete: rating=%d (%s), window=[%d, %d], stagnant=%s, candidates=%d",
            rating,
            band_name,
            lo,
            hi,
            stagnant,
            len(cand_list),
        )

        # 5. LLM Selection & Rubric Verification
        llm_client: LLMClient | None = None
        if not args.dry_run:
            llm_client = build_llm_client(LLM_CONFIG)
            logger.info("Active LLM chain: %s", llm_client.list_models())

        accepted: list[dict[str, Any]] = []
        dropped: list[dict[str, Any]] = []
        report_dir = resolve_path(out_cfg.get("save_to", "reports/codeforces"))
        translation_cfg = dict(sug_cfg["learning_material"]["translation"])
        translation_cfg["save_to"] = str(resolve_path(translation_cfg.get("save_to", "reports/codeforces/blogs")))

        for algo in cand_list:
            if len(accepted) >= max_new:
                break

            problems, prob_meta = select_problems(
                algo=algo,
                problemset=problemset,
                solved_keys=solved_keys,
                lo=lo,
                hi=hi,
                tier=tier,
                bounds=bounds,
                problem_filter=sug_cfg["problem_filter"],
                target_count=int(sug_cfg.get("problems_per_suggestion", 3)),
                min_count=int(sug_cfg.get("min_problems_per_suggestion", 1)),
                attempted_keys=attempted_keys,
                url_template=sug_cfg.get(
                    "problem_url_template",
                    "https://codeforces.com/problemset/problem/{contestId}/{index}",
                ),
            )
            blog = discover_blog_for_algorithm(algo, cf, state, topic_cfg)
            focus_rule, algo_metrics = match_focus_for_algo(algo, focus_tags, stats)

            if args.dry_run:
                draft = {
                    "algorithm": algo["name"],
                    "aliases": algo.get("aliases", []),
                    "problems": problems,
                    "blog": blog or {},
                }
                passed, failed = run_pre_checks(
                    suggestion=draft,
                    catalog=catalog,
                    state=state,
                    problemset_index=problemset_index,
                    solved_keys=solved_keys,
                    topic_cfg=topic_cfg,
                    now=now,
                )
                logger.info(
                    "[DRY-RUN] '%s' | problems=%d | blog=%s | pre_checks=%s",
                    algo["name"],
                    len(problems),
                    (blog or {}).get("url", "NONE"),
                    "PASS" if passed else f"FAIL ({failed})",
                )
                if passed:
                    accepted.append({"suggestion": draft, "verdict": {"decision": "accept"}})
                else:
                    dropped.append({"algorithm": algo["name"], "verdict": {"issues": failed}})
                continue

            assert llm_client is not None
            context = {
                "handle": handle,
                "rating": rating,
                "band": band_name,
                "window": [lo, hi],
                "bounds": bounds,
                "problem_selection_meta": prob_meta,
                "focus_rule": focus_rule,
                "tag_metrics": algo_metrics,
            }
            suggestion, verdict = write_and_judge_suggestion(
                client=llm_client,
                algo=algo,
                problems=problems,
                blog=blog or {},
                focus_rule=focus_rule,
                tag_metrics=algo_metrics,
                context=context,
                catalog=catalog,
                state=state,
                problemset_index=problemset_index,
                solved_keys=solved_keys,
                topic_cfg=topic_cfg,
                rubric=rubric,
            )

            status_label = rubric_status_label(verdict)
            if status_label == "VERIFIED":
                trans_path = save_blog_translation(
                    blog=suggestion.get("blog") or {},
                    algorithm_name=algo["name"],
                    translation_md=suggestion.get("translation_vi", ""),
                    translation_cfg=translation_cfg,
                )
                rel_path = os.path.relpath(trans_path, start=report_dir).replace("\\", "/")
                accepted.append(
                    {
                        "suggestion": suggestion,
                        "verdict": verdict,
                        "translation_path": str(trans_path),
                        "translation_rel_path": rel_path,
                    }
                )
                logger.info("VERIFIED '%s' (score=%.2f/5.00).", algo["name"], verdict.get("weighted_total", 0.0))
            else:
                dropped.append({"algorithm": algo["name"], "verdict": verdict})
                logger.warning(
                    "%s '%s' (score=%.2f/5.00).",
                    status_label,
                    algo["name"],
                    verdict.get("weighted_total", 0.0),
                )

        if args.dry_run:
            logger.info("[DRY-RUN] Complete: %d passed, %d failed.", len(accepted), len(dropped))
            return 0

        # 6. Markdown Report & State/DB Persistence (only VERIFIED suggestions recorded)
        report_cfg = dict(topic_cfg)
        report_cfg["output"] = dict(out_cfg, save_to=str(report_dir))
        report_path = render_daily_report(
            handle=handle,
            date_str=date_str,
            rating=rating,
            band_name=band_name,
            window=(lo, hi),
            stagnant=stagnant,
            metrics=metrics,
            focus_tags=focus_tags,
            accepted=accepted,
            dropped=dropped,
            topic_cfg=report_cfg,
        )
        logger.info("Report written to %s", report_path)

        if not args.skip_state_write:
            update_state_atomic(state_path, state, band_name, accepted, now=now)
            logger.info("Updated %s with %d VERIFIED suggestions.", state_path, len(accepted))
            if db is not None:
                run_id = db.save_run(
                    handle=handle,
                    date_str=date_str,
                    rating=rating,
                    band_name=band_name,
                    window=(lo, hi),
                    stagnant=stagnant,
                    metrics=metrics,
                    report_path=str(report_path),
                    accepted=accepted,
                    dropped=dropped,
                )
                logger.info("Saved run_id=%d to PostgreSQL.", run_id)

        return 0
    finally:
        if db is not None:
            db.close()


def main() -> None:
    args = parse_args()
    sys.exit(run_research_loop(args))


if __name__ == "__main__":
    main()
