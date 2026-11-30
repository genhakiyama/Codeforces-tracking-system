"""CLI entrypoint and end-to-end orchestration for AutoLoopAndJudging."""

from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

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
from src.llm import LLMClient, run_pre_checks, write_and_judge_suggestion
from src.report import render_daily_report, save_blog_translation, update_state_atomic

logger = logging.getLogger("codeforces_tracker")


def setup_logging(log_file: str | Path) -> None:
    """Configure dual logging to stdout and `logs/codeforces_tracker.log`."""
    log_path = Path(log_file)
    log_path.parent.mkdir(parents=True, exist_ok=True)

    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers.clear()

    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    root.addHandler(sh)

    fh = logging.FileHandler(log_path, encoding="utf-8")
    fh.setFormatter(fmt)
    root.addHandler(fh)


def load_json(path: str | Path) -> Any:
    with Path(path).open("r", encoding="utf-8") as f:
        return json.load(f)


def load_or_init_state(state_path: str | Path, handle: str) -> dict[str, Any]:
    path = Path(state_path)
    if path.exists():
        return load_json(path)
    return {"handle": handle, "updated_at": None, "last_band": None, "suggested": []}


def match_focus_for_algo(
    algo: dict[str, Any],
    focus_tags: list[dict[str, Any]],
    stats: dict[str, dict[str, int]],
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Find the highest-priority triggered focus rule and tag metrics for an algorithm."""
    algo_tags = set(algo.get("tags", []))
    matched_focus = [ft for ft in focus_tags if ft["tag"] in algo_tags]

    if matched_focus:
        top = matched_focus[0]
        focus_rule = {"rule": top["rule"], "label": top["label"], "tag": top["tag"]}
        metrics = {ft["tag"]: ft["metrics"] for ft in matched_focus}
        return focus_rule, metrics

    fallback_metrics = {
        tag: stats.get(tag, {"attempts": 0, "wrong": 0, "last_ts": 0})
        for tag in algo.get("tags", [])
    }
    return (
        {"rule": "level_progression", "label": "phù hợp với mức độ mục tiêu hiện tại", "tag": None},
        fallback_metrics,
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Codeforces Progress & Algorithm Suggestions pipeline"
    )
    parser.add_argument(
        "--config",
        default="config/topic.json",
        help="Path to topic configuration JSON (default: config/topic.json)",
    )
    parser.add_argument(
        "--rubric",
        default="config/rubric.json",
        help="Path to rubric configuration JSON (default: config/rubric.json)",
    )
    parser.add_argument(
        "--handle",
        default=None,
        help="Override Codeforces handle (also supports CF_HANDLE env var)",
    )
    parser.add_argument(
        "--max-new",
        type=int,
        default=None,
        help="Override suggestion.max_new_per_run",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Run analysis, candidate selection, and code pre-checks without LLM calls or state writes",
    )
    parser.add_argument(
        "--skip-state-write",
        action="store_true",
        help="Skip writing updates to state/suggested_algorithms.json and PostgreSQL",
    )
    parser.add_argument(
        "--skip-db",
        action="store_true",
        help="Skip connecting to PostgreSQL even if DATABASE_URI is set",
    )
    return parser.parse_args(argv)


def run_pipeline(args: argparse.Namespace) -> int:
    load_dotenv()

    topic_cfg = load_json(args.config)
    rubric = load_json(args.rubric)
    setup_logging(topic_cfg.get("runtime", {}).get("log_file", "logs/codeforces_tracker.log"))

    handle = (args.handle or os.getenv("CF_HANDLE") or topic_cfg["handle"]).strip()
    sug_cfg = topic_cfg["suggestion"]
    adaptive_cfg = topic_cfg["adaptive"]
    tracking_cfg = topic_cfg["tracking"]

    max_new = args.max_new if args.max_new is not None else int(sug_cfg.get("max_new_per_run", 2))
    catalog = load_json(sug_cfg["catalog_file"])
    state_path = sug_cfg["dedupe"]["state_file"]
    state = load_or_init_state(state_path, handle)

    db: TrackerDB | None = None
    db_uri = os.getenv("DATABASE_URI", "").strip()
    if db_uri and not args.skip_db:
        try:
            db = TrackerDB(db_uri)
            db.init_schema()
            db_state = db.load_state(handle)
            state = merge_states(state, db_state)
            logger.info("Connected to PostgreSQL and merged %d historical suggestions.", len(db_state["suggested"]))
        except Exception as exc:
            logger.warning("PostgreSQL unavailable (%s); continuing with JSON state only.", exc)
            db = None

    now = datetime.now(timezone.utc)
    now_ts = now.timestamp()
    date_str = now.date().isoformat()

    logger.info("Starting Codeforces tracker for handle='%s' (dry_run=%s, max_new=%d)", handle, args.dry_run, max_new)

    try:
        return _execute_pipeline(
            args=args,
            topic_cfg=topic_cfg,
            rubric=rubric,
            handle=handle,
            max_new=max_new,
            catalog=catalog,
            state_path=state_path,
            state=state,
            db=db,
            now=now,
            now_ts=now_ts,
            date_str=date_str,
        )
    finally:
        if db is not None:
            db.close()


def _execute_pipeline(
    *,
    args: argparse.Namespace,
    topic_cfg: dict[str, Any],
    rubric: dict[str, Any],
    handle: str,
    max_new: int,
    catalog: list[dict[str, Any]],
    state_path: str,
    state: dict[str, Any],
    db: TrackerDB | None,
    now: datetime,
    now_ts: float,
    date_str: str,
) -> int:
    sug_cfg = topic_cfg["suggestion"]
    adaptive_cfg = topic_cfg["adaptive"]
    tracking_cfg = topic_cfg["tracking"]

    cf = CF.from_config(topic_cfg)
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

    band = resolve_band(rating, adaptive_cfg["bands"])
    band_name = band["name"]
    if adaptive_cfg.get("log_band_changes", True) and state.get("last_band") and state["last_band"] != band_name:
        logger.info("Band changed for '%s': %s -> %s (rating=%d)", handle, state["last_band"], band_name, rating)

    active_tier_key = sug_cfg.get("active_tier", "tier_3")
    tier = sug_cfg["difficulty_tiers"][active_tier_key]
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
            old_win = (lo, hi)
            lo, hi = apply_stagnation(lo, hi, bounds, stagnant=True, action=stag_cfg.get("action", "lower_window_by_100"))
            logger.info("Stagnation detected: adjusted window %s -> (%d, %d)", old_win, lo, hi)

    catalog_tags = {t for entry in catalog for t in entry.get("tags", [])}
    focus_tags = rank_focus_tags(stats, catalog_tags, sug_cfg["focus_priority"], now_ts=now_ts)
    cooldown_days = int(sug_cfg["dedupe"].get("cooldown_days", 90))

    prioritize_papers = bool(sug_cfg.get("candidate_filter", {}).get("prioritize_paper_algorithms", False))
    cand_list = candidates(
        catalog,
        state,
        lo,
        hi,
        cooldown_days=cooldown_days,
        focus_tags=focus_tags,
        prioritize_paper_algorithms=prioritize_papers,
        now=now,
    )
    logger.info(
        "Handle '%s': rating=%d (%s), window=[%d, %d], solved=%d, focus_tags=%d, candidates=%d",
        handle,
        rating,
        band_name,
        lo,
        hi,
        len(solved_keys),
        len(focus_tags),
        len(cand_list),
    )

    llm_client: LLMClient | None = None
    if not args.dry_run:
        llm_client = LLMClient()
        logger.info("LLM fallback chain: %s", llm_client.list_models())

    accepted: list[dict[str, Any]] = []
    dropped: list[dict[str, Any]] = []
    report_dir = Path(topic_cfg.get("output", {}).get("save_to", "reports/codeforces/"))
    translation_cfg = sug_cfg["learning_material"]["translation"]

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
        focus_rule, algo_tag_metrics = match_focus_for_algo(algo, focus_tags, stats)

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
                "[DRY-RUN] Candidate='%s' | focus=%s | problems=%d | blog=%s | pre_checks=%s",
                algo["name"],
                focus_rule["rule"],
                len(problems),
                (blog or {}).get("url", "NONE"),
                "PASS" if passed else f"FAIL ({failed})",
            )
            if passed:
                accepted.append({"suggestion": draft, "verdict": {"decision": "dry-run"}})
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
            "tag_metrics": algo_tag_metrics,
        }
        suggestion, verdict = write_and_judge_suggestion(
            client=llm_client,
            algo=algo,
            problems=problems,
            blog=blog or {},
            focus_rule=focus_rule,
            tag_metrics=algo_tag_metrics,
            context=context,
            catalog=catalog,
            state=state,
            problemset_index=problemset_index,
            solved_keys=solved_keys,
            topic_cfg=topic_cfg,
            rubric=rubric,
        )

        if verdict.get("decision") == "accept":
            trans_path = save_blog_translation(
                blog=suggestion.get("blog") or {},
                algorithm_name=algo["name"],
                translation_md=suggestion.get("translation_vi", ""),
                translation_cfg=translation_cfg,
            )
            try:
                rel_path = os.path.relpath(trans_path, start=report_dir)
            except ValueError:
                rel_path = str(trans_path)
            accepted.append(
                {
                    "suggestion": suggestion,
                    "verdict": verdict,
                    "translation_path": str(trans_path),
                    "translation_rel_path": rel_path.replace("\\", "/"),
                }
            )
            logger.info("Accepted '%s' (score=%.2f).", algo["name"], verdict.get("weighted_total", 0.0))
        else:
            dropped.append({"algorithm": algo["name"], "verdict": verdict})
            logger.warning("Dropped '%s' (score=%.2f).", algo["name"], verdict.get("weighted_total", 0.0))

    if args.dry_run:
        logger.info("[DRY-RUN] Finished: %d passed pre-checks, %d failed pre-checks.", len(accepted), len(dropped))
        return 0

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
        topic_cfg=topic_cfg,
    )
    logger.info("Daily report written to %s", report_path)

    if not args.skip_state_write:
        update_state_atomic(state_path, state, band_name, accepted, now=now)
        logger.info("State atomically updated at %s", state_path)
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
            logger.info("Persisted run_id=%d (%d accepted, %d dropped) to PostgreSQL.", run_id, len(accepted), len(dropped))
    else:
        logger.info("Skipped writing state (--skip-state-write).")

    return 0


def main() -> None:
    args = parse_args()
    sys.exit(run_pipeline(args))


if __name__ == "__main__":
    main()
