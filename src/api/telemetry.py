"""Anonymized query and feedback telemetry plus grounded outreach hook builder."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any
import uuid

from src.db.schema import DEFAULT_DB_PATH, get_connection
from src.retrieval.hybrid import tokenize

VALID_ACTIONS: tuple[str, ...] = ("shortlist", "copy_hook", "not_relevant")
VALID_REJECT_REASONS: tuple[str, ...] = (
    "Wrong Subfield",
    "Outdated Focus",
    "Not Taking Students",
    "Wrong Affiliation",
    "Other",
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def log_query(
    db_path: Path = DEFAULT_DB_PATH,
    session_id: str = "",
    query_text_len: int = 0,
    region_filter: str = "ALL",
    latency_ms: float = 0.0,
    top5_professor_ids: list[str] | None = None,
) -> str:
    """Persist an anonymized query session log and return its query_id."""
    query_id = str(uuid.uuid4())
    sid = (session_id or "").strip() or str(uuid.uuid4())
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute(
                """
                INSERT INTO query_logs (
                    query_id, session_id, query_text_len, region_filter,
                    latency_ms, top5_professor_ids, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    query_id,
                    sid,
                    max(0, int(query_text_len)),
                    (region_filter or "ALL").upper(),
                    round(float(latency_ms), 2),
                    json.dumps((top5_professor_ids or [])[:5]),
                    _utc_now(),
                ),
            )
    finally:
        conn.close()
    return query_id


def log_feedback(
    db_path: Path = DEFAULT_DB_PATH,
    query_id: str = "",
    professor_id: str = "",
    rank_position: int = 1,
    action: str = "",
    reject_reason: str | None = None,
) -> str:
    """Validate and persist a Fit Card user feedback event, returning event_id."""
    act = (action or "").strip().lower()
    if act not in VALID_ACTIONS:
        raise ValueError(f"Unsupported feedback action: {action}")
    reason = reject_reason.strip() if isinstance(reject_reason, str) and reject_reason.strip() else None
    if act == "not_relevant" and reason is not None and reason not in VALID_REJECT_REASONS:
        raise ValueError(f"Unsupported reject_reason: {reason}")
    if act != "not_relevant":
        reason = None

    event_id = str(uuid.uuid4())
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute(
                """
                INSERT INTO feedback_events (
                    event_id, query_id, professor_id, rank_position,
                    action, reject_reason, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?);
                """,
                (event_id, query_id, professor_id, int(rank_position), act, reason, _utc_now()),
            )
    finally:
        conn.close()
    return event_id


def build_outreach_hook(
    prof_name: str,
    top_papers: list[dict[str, Any]],
    query_text: str = "",
) -> str:
    """Generate a deterministic, citation-grounded 2-sentence outreach hook (zero LLM cost)."""
    parts = (prof_name or "").strip().split()
    last_name = parts[-1] if parts else "Professor"
    if top_papers:
        p0 = top_papers[0]
        title = (p0.get("title") or "your recent work").strip()
        year = p0.get("pub_year") or "recent"
        kws = p0.get("matched_keywords") or tokenize(query_text)[:3]
        focus = ", ".join(kws[:3]) if kws else "this research direction"
        return (
            f'Dear Prof. {last_name}, I read your {year} paper "{title}" and noticed strong '
            f"methodological overlap with my current work on {focus}. Are you considering MS/PhD "
            f"or research intern applicants for the upcoming cycle?"
        )
    kws = tokenize(query_text)[:3]
    focus = ", ".join(kws) if kws else "your group's research focus"
    return (
        f"Dear Prof. {last_name}, your lab's recent publications align closely with my work on "
        f"{focus}. Are you accepting MS/PhD or research intern applicants for the upcoming cycle?"
    )


def summarize_telemetry(conn: sqlite3.Connection) -> dict[str, int]:
    """Return lightweight aggregate counts of logged queries and feedback events."""
    q_cnt = conn.execute("SELECT COUNT(*) FROM query_logs;").fetchone()[0]
    f_cnt = conn.execute("SELECT COUNT(*) FROM feedback_events;").fetchone()[0]
    return {"query_logs": q_cnt, "feedback_events": f_cnt}
