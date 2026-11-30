"""Markdown report rendering, Vietnamese blog translation export, and atomic state updates."""

from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_") or "doc"


def save_blog_translation(
    blog: dict[str, Any],
    algorithm_name: str,
    translation_md: str,
    translation_cfg: dict[str, Any],
) -> Path:
    """Save full Vietnamese blog translation to `reports/codeforces/blogs/{blog_id}_vi.md`."""
    out_dir = Path(translation_cfg.get("save_to", "reports/codeforces/blogs/"))
    out_dir.mkdir(parents=True, exist_ok=True)
    template = translation_cfg.get("filename_template", "{blog_id}_vi.md")

    blog_id = blog.get("id")
    identifier = str(blog_id) if blog_id is not None else _slugify(algorithm_name)
    filename = template.format(blog_id=identifier)
    out_path = out_dir / filename
    out_path.write_text(translation_md, encoding="utf-8")
    return out_path


def render_daily_report(
    *,
    handle: str,
    date_str: str,
    rating: int,
    band_name: str,
    window: tuple[int, int],
    stagnant: bool,
    metrics: dict[str, Any],
    focus_tags: list[dict[str, Any]],
    accepted: list[dict[str, Any]],
    dropped: list[dict[str, Any]],
    topic_cfg: dict[str, Any],
) -> Path:
    """Render and write the daily Markdown report to `reports/codeforces/{date}_{handle}.md`."""
    out_cfg = topic_cfg.get("output", {})
    out_dir = Path(out_cfg.get("save_to", "reports/codeforces/"))
    out_dir.mkdir(parents=True, exist_ok=True)
    template = out_cfg.get("filename_template", "{date}_{handle}.md")
    report_path = out_dir / template.format(date=date_str, handle=handle)

    lines: list[str] = [
        f"# Báo cáo tiến độ & Đề xuất thuật toán Codeforces — `{handle}` ({date_str})",
        "",
        "## Tổng quan tiến độ",
        f"- **Tài khoản:** [{handle}](https://codeforces.com/profile/{handle})",
        f"- **Rating hiện tại:** {rating} (nhóm trình độ: `{band_name}`)",
        f"- **Cửa sổ độ khó:** {window[0]} – {window[1]}" + (" *(đã hạ do chững tiến độ)*" if stagnant else ""),
        f"- **Số lần nộp bài ({metrics.get('lookback_hours', 48)}h qua):** {metrics.get('new_submissions', 0)}",
        f"- **Số bài AC:** {metrics.get('accepted_count', 0)}",
        f"- **Tỷ lệ WA:** {metrics.get('wrong_answer_rate', 0.0) * 100:.1f}%",
        f"- **Rating bài AC trung bình:** {metrics.get('avg_problem_rating') or 'Chưa có'}",
        f"- **Thay đổi rating:** {metrics.get('rating_change', 0):+d}",
        "",
    ]

    if focus_tags:
        lines.append("## Tag ưu tiên cần cải thiện")
        for ft in focus_tags[:8]:
            m = ft["metrics"]
            detail = (
                f"số lần thử={m.get('attempts', 0)}, sai={m.get('wrong', 0)}, "
                f"tỷ lệ WA={m.get('wa_rate', 0.0) * 100:.1f}%"
            )
            if "days_since_last" in m:
                detail += f", chưa luyện={m['days_since_last']} ngày"
            lines.append(f"- **`{ft['tag']}`** ({ft['label']}): {detail}")
        lines.append("")

    lines.append("## Đề xuất thuật toán mới")
    if not accepted:
        lines.append("_Không có đề xuất nào vượt qua bộ kiểm duyệt trong lần chạy này._")
        lines.append("")
    else:
        for idx, item in enumerate(accepted, start=1):
            sug = item["suggestion"]
            verdict = item.get("verdict", {})
            blog = sug.get("blog") or {}
            translation_rel = item.get("translation_rel_path")

            title_suffix = f" — `{sug['zh_name']}`" if sug.get("zh_name") else ""
            lines.append(f"### {idx}. {sug['algorithm']}{title_suffix}")
            if verdict.get("weighted_total") is not None:
                decision_vi = "Chấp nhận" if verdict.get("decision", "accept") == "accept" else "Loại"
                lines.append(f"> Điểm giám khảo: **{verdict['weighted_total']:.2f} / 5.00** ({decision_vi})")
                lines.append("")

            paper_ref = sug.get("paper_ref")
            if isinstance(paper_ref, dict) and paper_ref:
                lines.append("#### Nguồn gốc & Tài liệu tham khảo")
                lines.append(f"- **Bài báo / Tài liệu gốc:** {paper_ref.get('title', 'Không rõ')}")
                lines.append(f"- **Tác giả:** {paper_ref.get('author', 'Không rõ')} ({paper_ref.get('year', 'Không rõ')})")
                lines.append(f"- **Nguồn / Hội nghị:** {paper_ref.get('venue', 'Không rõ')}")
                if paper_ref.get("url"):
                    lines.append(f"- **Liên kết tham khảo:** {paper_ref['url']}")
                lines.append("")

            lines.append("#### Vì sao hợp với bạn")
            lines.append(sug.get("reason_vi", "_Chưa có giải thích._"))
            lines.append("")

            lines.append("#### Bài luyện tập chưa làm")
            for prob in sug.get("problems", []):
                pid = f"{prob['contestId']}{prob['index']}"
                tags_str = ", ".join(prob.get("tags", []))
                lines.append(
                    f"- [{pid} — {prob.get('name', pid)}]({prob['url']}) "
                    f"(Độ khó: **{prob.get('rating', 'N/A')}**, Thẻ: `{tags_str}`)"
                )
            lines.append("")

            if blog.get("is_fallback_doc"):
                lines.append("#### Tài liệu bổ sung (không có blog phù hợp)")
                lines.append(f"- **Tiêu đề:** {blog.get('title', 'Tài liệu tham khảo')}")
                lines.append(f"- **Liên kết:** {blog.get('url', '')}")
            elif blog.get("source") == "chinese_blog":
                lines.append("#### Blog thuật toán gốc (Trung Quốc)")
                lines.append(f"- **Tiêu đề:** {blog.get('title', 'Không tiêu đề')}")
                lines.append(f"- **Nguồn:** {blog.get('author', 'Blog thuật toán Trung Quốc')}")
                lines.append(f"- **Liên kết:** {blog.get('url', '')}")
            else:
                lines.append("#### Blog Codeforces gốc")
                lines.append(f"- **Tiêu đề:** {blog.get('title', 'Không tiêu đề')}")
                lines.append(f"- **Tác giả:** {blog.get('author', 'Không rõ')}")
                lines.append(f"- **Liên kết:** {blog.get('url', '')}")
            lines.append("")

            lines.append("#### Tóm tắt tiếng Việt")
            lines.append(sug.get("summary_vi", "_Chưa có tóm tắt._"))
            lines.append("")

            if translation_rel:
                lines.append("#### Bản dịch tiếng Việt đầy đủ")
                lines.append(f"- [Đọc bản dịch đầy đủ]({translation_rel})")
                lines.append("")

    if dropped:
        lines.append("## Đề xuất bị loại (log kiểm duyệt)")
        for d in dropped:
            algo_name = d.get("algorithm", "Unknown")
            verdict = d.get("verdict", {})
            reasons = "; ".join(
                f"{i.get('criterion', 'check')}: {i.get('note', '')}"
                for i in verdict.get("issues", [])
            )
            lines.append(f"- **{algo_name}** (`drop`, score={verdict.get('weighted_total', 0.0):.2f}): {reasons or 'Failed rubric'}")
        lines.append("")

    report_path.write_text("\n".join(lines), encoding="utf-8")
    return report_path


def update_state_atomic(
    state_path: str | Path,
    state: dict[str, Any],
    band_name: str,
    accepted: list[dict[str, Any]],
    now: datetime | None = None,
) -> dict[str, Any]:
    """Atomically update `state/suggested_algorithms.json` via temp file + os.replace."""
    now = now or datetime.now(timezone.utc)
    iso_now = now.isoformat()
    date_str = now.date().isoformat()

    updated = {
        "handle": state.get("handle"),
        "updated_at": iso_now,
        "last_band": band_name,
        "suggested": list(state.get("suggested", [])),
    }

    for item in accepted:
        sug = item["suggestion"]
        blog = sug.get("blog") or {}
        blog_ids: list[int] = []
        if blog.get("id") is not None:
            try:
                blog_ids.append(int(blog["id"]))
            except (TypeError, ValueError):
                pass
        blog_urls: list[str] = []
        if blog.get("url"):
            blog_urls.append(str(blog["url"]).strip())
        updated["suggested"].append(
            {
                "canonical_name": sug["algorithm"],
                "aliases": list(sug.get("aliases", [])),
                "blog_ids": blog_ids,
                "blog_urls": blog_urls,
                "date": date_str,
                "status": "suggested",
            }
        )

    target = Path(state_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=target.parent, prefix=".state_", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(updated, f, ensure_ascii=False, indent=2)
            f.write("\n")
        os.replace(tmp_name, target)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise

    return updated
