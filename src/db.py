"""PostgreSQL persistence layer for Codeforces tracker runs, suggestions, and audit logs."""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

import psycopg2
from psycopg2.extras import Json, RealDictCursor

logger = logging.getLogger(__name__)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS tracker_runs (
    id              SERIAL PRIMARY KEY,
    handle          TEXT NOT NULL,
    run_date        DATE NOT NULL,
    rating          INTEGER NOT NULL,
    band            TEXT NOT NULL,
    window_lo       INTEGER NOT NULL,
    window_hi       INTEGER NOT NULL,
    stagnant        BOOLEAN NOT NULL DEFAULT FALSE,
    metrics         JSONB NOT NULL DEFAULT '{}'::jsonb,
    report_path     TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_tracker_runs_handle_date
    ON tracker_runs (handle, run_date DESC);

CREATE TABLE IF NOT EXISTS suggested_algorithms (
    id                SERIAL PRIMARY KEY,
    run_id            INTEGER REFERENCES tracker_runs(id) ON DELETE SET NULL,
    handle            TEXT NOT NULL,
    canonical_name    TEXT NOT NULL,
    aliases           JSONB NOT NULL DEFAULT '[]'::jsonb,
    blog_ids          JSONB NOT NULL DEFAULT '[]'::jsonb,
    problems          JSONB NOT NULL DEFAULT '[]'::jsonb,
    blog_url          TEXT,
    blog_title        TEXT,
    blog_author       TEXT,
    reason_vi         TEXT,
    summary_vi        TEXT,
    translation_path  TEXT,
    weighted_total    DOUBLE PRECISION,
    scores            JSONB NOT NULL DEFAULT '{}'::jsonb,
    status            TEXT NOT NULL DEFAULT 'suggested',
    suggested_date    DATE NOT NULL,
    created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_suggested_algorithms_handle_date
    ON suggested_algorithms (handle, suggested_date DESC);

CREATE TABLE IF NOT EXISTS dropped_suggestions (
    id              SERIAL PRIMARY KEY,
    run_id          INTEGER REFERENCES tracker_runs(id) ON DELETE SET NULL,
    handle          TEXT NOT NULL,
    algorithm_name  TEXT NOT NULL,
    weighted_total  DOUBLE PRECISION,
    scores          JSONB NOT NULL DEFAULT '{}'::jsonb,
    issues          JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
"""


class TrackerDB:
    """Thin psycopg2 wrapper for storing tracker runs and algorithm suggestions."""

    def __init__(self, database_uri: str) -> None:
        self.database_uri = database_uri
        self.conn = psycopg2.connect(database_uri)

    def __enter__(self) -> "TrackerDB":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    def close(self) -> None:
        if self.conn and not self.conn.closed:
            self.conn.close()

    def init_schema(self) -> None:
        """Create required tables and indexes if they do not exist."""
        with self.conn:
            with self.conn.cursor() as cur:
                cur.execute(SCHEMA_SQL)

    def load_state(self, handle: str) -> dict[str, Any]:
        """Load suggestion history and last band from Postgres in state-file format."""
        state: dict[str, Any] = {
            "handle": handle,
            "updated_at": None,
            "last_band": None,
            "suggested": [],
        }
        with self.conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                """
                SELECT band, created_at
                FROM tracker_runs
                WHERE handle = %s
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (handle,),
            )
            last_run = cur.fetchone()
            if last_run:
                state["last_band"] = last_run["band"]
                state["updated_at"] = last_run["created_at"].isoformat()

            cur.execute(
                """
                SELECT canonical_name, aliases, blog_ids, suggested_date, status
                FROM suggested_algorithms
                WHERE handle = %s
                ORDER BY suggested_date ASC, id ASC
                """,
                (handle,),
            )
            for row in cur.fetchall():
                state["suggested"].append(
                    {
                        "canonical_name": row["canonical_name"],
                        "aliases": list(row["aliases"] or []),
                        "blog_ids": list(row["blog_ids"] or []),
                        "date": row["suggested_date"].isoformat(),
                        "status": row["status"],
                    }
                )
        return state

    def save_run(
        self,
        *,
        handle: str,
        date_str: str,
        rating: int,
        band_name: str,
        window: tuple[int, int],
        stagnant: bool,
        metrics: dict[str, Any],
        report_path: str | None,
        accepted: list[dict[str, Any]],
        dropped: list[dict[str, Any]],
    ) -> int:
        """Persist a tracker run, accepted suggestions, and dropped logs in one transaction."""
        with self.conn:
            with self.conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO tracker_runs
                        (handle, run_date, rating, band, window_lo, window_hi, stagnant, metrics, report_path)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING id
                    """,
                    (
                        handle,
                        date_str,
                        int(rating),
                        band_name,
                        int(window[0]),
                        int(window[1]),
                        bool(stagnant),
                        Json(metrics),
                        report_path,
                    ),
                )
                run_id = int(cur.fetchone()[0])

                for item in accepted:
                    sug = item["suggestion"]
                    verdict = item.get("verdict", {})
                    blog = sug.get("blog") or {}
                    blog_ids = [int(blog["id"])] if blog.get("id") is not None else []
                    cur.execute(
                        """
                        INSERT INTO suggested_algorithms (
                            run_id, handle, canonical_name, aliases, blog_ids, problems,
                            blog_url, blog_title, blog_author, reason_vi, summary_vi,
                            translation_path, weighted_total, scores, status, suggested_date
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            run_id,
                            handle,
                            sug["algorithm"],
                            Json(list(sug.get("aliases", []))),
                            Json(blog_ids),
                            Json(list(sug.get("problems", []))),
                            blog.get("url"),
                            blog.get("title"),
                            blog.get("author"),
                            sug.get("reason_vi"),
                            sug.get("summary_vi"),
                            item.get("translation_path"),
                            verdict.get("weighted_total"),
                            Json(verdict.get("scores", {})),
                            "suggested",
                            date_str,
                        ),
                    )

                for d in dropped:
                    verdict = d.get("verdict", {})
                    cur.execute(
                        """
                        INSERT INTO dropped_suggestions
                            (run_id, handle, algorithm_name, weighted_total, scores, issues)
                        VALUES (%s, %s, %s, %s, %s, %s)
                        """,
                        (
                            run_id,
                            handle,
                            d.get("algorithm", "Unknown"),
                            verdict.get("weighted_total"),
                            Json(verdict.get("scores", {})),
                            Json(verdict.get("issues", [])),
                        ),
                    )

        return run_id

    def update_algorithm_status(self, handle: str, canonical_name: str, status: str) -> int:
        """Update status ('suggested' | 'learned' | 'skipped') for an algorithm."""
        if status not in {"suggested", "learned", "skipped"}:
            raise ValueError(f"Invalid status: {status}")
        with self.conn:
            with self.conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE suggested_algorithms
                    SET status = %s
                    WHERE handle = %s AND LOWER(canonical_name) = LOWER(%s)
                    """,
                    (status, handle, canonical_name),
                )
                return cur.rowcount


def merge_states(file_state: dict[str, Any], db_state: dict[str, Any]) -> dict[str, Any]:
    """Merge JSON file state and Postgres state without losing records."""
    merged_suggested: list[dict[str, Any]] = []
    seen: dict[tuple[str, str], int] = {}

    for item in file_state.get("suggested", []):
        key = (item.get("canonical_name", "").lower().strip(), str(item.get("date") or ""))
        seen[key] = len(merged_suggested)
        merged_suggested.append(dict(item))

    # DB rows take precedence for status updates (e.g. learned/skipped)
    for item in db_state.get("suggested", []):
        key = (item.get("canonical_name", "").lower().strip(), str(item.get("date") or ""))
        if key in seen:
            merged_suggested[seen[key]] = dict(item)
        else:
            seen[key] = len(merged_suggested)
            merged_suggested.append(dict(item))

    return {
        "handle": db_state.get("handle") or file_state.get("handle"),
        "updated_at": db_state.get("updated_at") or file_state.get("updated_at"),
        "last_band": db_state.get("last_band") or file_state.get("last_band"),
        "suggested": merged_suggested,
    }
