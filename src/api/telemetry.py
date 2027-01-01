"""Anonymized query/feedback telemetry, HF Dataset JSONL sync, and outreach hooks."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import threading
import time
from typing import Any
import uuid

from src.db.schema import DEFAULT_DB_PATH, get_connection, init_db
from src.retrieval.hybrid import tokenize

TELEMETRY_FILENAME = "telemetry_events.jsonl"
SYNC_INTERVAL_SEC = 30.0
VALID_ACTIONS: tuple[str, ...] = ("shortlist", "copy_hook", "not_relevant")
VALID_REJECT_REASONS: tuple[str, ...] = (
    "Wrong Subfield", "Outdated Focus", "Not Taking Students", "Wrong Affiliation", "Other",
)

_JSONL_LOCK, _UPLOAD_LOCK = threading.Lock(), threading.Lock()
_LAST_SYNC_TS = -SYNC_INTERVAL_SEC
_LAST_UPLOAD_THREAD: threading.Thread | None = None


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _hf_telemetry_config() -> tuple[str, str] | None:
    repo = os.environ.get("HF_TELEMETRY_REPO", "").strip()
    token = os.environ.get("HF_TOKEN", "").strip()
    return (repo, token) if repo and token else None


def resolve_jsonl_path(db_path: Path = DEFAULT_DB_PATH, jsonl_path: Path | None = None) -> Path:
    """Return telemetry JSONL path co-located with db_path unless explicitly specified."""
    return jsonl_path if jsonl_path is not None else db_path.parent / TELEMETRY_FILENAME


def _upload_jsonl_to_hf(jsonl_path: Path, repo_id: str, token: str) -> None:
    try:
        from huggingface_hub import HfApi

        with _UPLOAD_LOCK, _JSONL_LOCK:
            if not jsonl_path.is_file():
                return
            payload = jsonl_path.read_bytes()
        HfApi(token=token).upload_file(
            path_or_fileobj=payload, path_in_repo=TELEMETRY_FILENAME, repo_id=repo_id,
            repo_type="dataset", token=token, commit_message="chore(telemetry): sync telemetry_events.jsonl",
        )
    except Exception:
        return


def _append_and_sync(record: dict[str, Any], jsonl_path: Path, immediate: bool = False) -> None:
    global _LAST_SYNC_TS, _LAST_UPLOAD_THREAD
    cfg = _hf_telemetry_config()
    if cfg is None:
        return
    repo_id, token = cfg
    try:
        line = json.dumps(record, ensure_ascii=False) + "\n"
        with _JSONL_LOCK:
            jsonl_path.parent.mkdir(parents=True, exist_ok=True)
            with jsonl_path.open("a", encoding="utf-8") as fh:
                fh.write(line)
        now = time.monotonic()
        if not immediate and (now - _LAST_SYNC_TS) < SYNC_INTERVAL_SEC:
            return
        _LAST_SYNC_TS = now
        _LAST_UPLOAD_THREAD = threading.Thread(target=_upload_jsonl_to_hf, args=(jsonl_path, repo_id, token), daemon=True)
        _LAST_UPLOAD_THREAD.start()
    except Exception:
        return


def read_jsonl_telemetry(jsonl_path: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Read and deduplicate query and feedback events from a JSONL telemetry file."""
    queries_by_id: dict[str, dict[str, Any]] = {}
    feedback_by_id: dict[str, dict[str, Any]] = {}
    if not jsonl_path.is_file():
        return [], []
    with jsonl_path.open(encoding="utf-8") as fh:
        for raw in fh:
            text = raw.strip()
            if not text:
                continue
            try:
                rec = json.loads(text)
            except json.JSONDecodeError:
                continue
            if not isinstance(rec, dict):
                continue
            etype = rec.get("event_type")
            if (etype == "query" or "query_text_len" in rec) and rec.get("query_id"):
                queries_by_id[str(rec["query_id"])] = {"event_type": "query", **rec}
            elif (etype == "feedback" or "action" in rec) and rec.get("event_id"):
                feedback_by_id[str(rec["event_id"])] = {"event_type": "feedback", **rec}
    return list(queries_by_id.values()), list(feedback_by_id.values())


def _hydrate_sqlite(db_path: Path, queries: list[dict[str, Any]], feedback: list[dict[str, Any]]) -> tuple[int, int]:
    init_db(db_path)
    conn = get_connection(db_path)
    restored_q, restored_f = 0, 0
    try:
        with conn:
            for q in queries:
                top5 = q.get("top5_professor_ids") or []
                top5_str = top5 if isinstance(top5, str) else json.dumps(list(top5)[:5])
                cur = conn.execute(
                    "INSERT OR IGNORE INTO query_logs VALUES (?, ?, ?, ?, ?, ?, ?);",
                    (q["query_id"], str(q.get("session_id") or ""), int(q.get("query_text_len") or 0),
                     str(q.get("region_filter") or "ALL"), float(q.get("latency_ms") or 0.0),
                     top5_str, str(q.get("created_at") or _utc_now())),
                )
                restored_q += int(cur.rowcount > 0)
            for f in feedback:
                try:
                    cur = conn.execute(
                        "INSERT OR IGNORE INTO feedback_events VALUES (?, ?, ?, ?, ?, ?, ?);",
                        (f["event_id"], f["query_id"], f["professor_id"], int(f.get("rank_position") or 1),
                         str(f.get("action") or "shortlist"), f.get("reject_reason"), str(f.get("created_at") or _utc_now())),
                    )
                    restored_f += int(cur.rowcount > 0)
                except sqlite3.IntegrityError:
                    continue
    finally:
        conn.close()
    return restored_q, restored_f


def restore_telemetry_backup(db_path: Path = DEFAULT_DB_PATH, jsonl_path: Path | None = None) -> dict[str, int]:
    """Pull remote telemetry_events.jsonl from HF Dataset repo on startup and hydrate SQLite."""
    global _LAST_SYNC_TS
    _LAST_SYNC_TS = -SYNC_INTERVAL_SEC
    cfg = _hf_telemetry_config()
    if cfg is None:
        return {"restored_queries": 0, "restored_feedback": 0}
    repo_id, token = cfg
    target_jsonl = resolve_jsonl_path(db_path, jsonl_path)
    try:
        from huggingface_hub import hf_hub_download

        cached = Path(hf_hub_download(
            repo_id=repo_id, filename=TELEMETRY_FILENAME, repo_type="dataset", token=token, force_download=True,
        ))
        remote_q, remote_f = read_jsonl_telemetry(cached)
        local_q, local_f = read_jsonl_telemetry(target_jsonl)
        merged_q = {r["query_id"]: r for r in [*remote_q, *local_q]}
        merged_f = {r["event_id"]: r for r in [*remote_f, *local_f]}
        merged = sorted([*merged_q.values(), *merged_f.values()], key=lambda r: str(r.get("created_at") or ""))
        with _JSONL_LOCK:
            target_jsonl.parent.mkdir(parents=True, exist_ok=True)
            lines = [json.dumps(r, ensure_ascii=False) for r in merged]
            target_jsonl.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
        rq, rf = _hydrate_sqlite(db_path, list(merged_q.values()), list(merged_f.values()))
        return {"restored_queries": rq, "restored_feedback": rf}
    except Exception:
        return {"restored_queries": 0, "restored_feedback": 0}


def log_query(
    db_path: Path = DEFAULT_DB_PATH, session_id: str = "", query_text_len: int = 0,
    region_filter: str = "ALL", latency_ms: float = 0.0,
    top5_professor_ids: list[str] | None = None, jsonl_path: Path | None = None,
) -> str:
    """Persist an anonymized query log to SQLite and optionally append/sync HF JSONL."""
    query_id, sid = str(uuid.uuid4()), (session_id or "").strip() or str(uuid.uuid4())
    region, qlen, lat = (region_filter or "ALL").upper(), max(0, int(query_text_len)), round(float(latency_ms), 2)
    top5, created_at = (top5_professor_ids or [])[:5], _utc_now()
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute("INSERT INTO query_logs VALUES (?, ?, ?, ?, ?, ?, ?);",
                         (query_id, sid, qlen, region, lat, json.dumps(top5), created_at))
    finally:
        conn.close()
    _append_and_sync(
        {"event_type": "query", "query_id": query_id, "session_id": sid, "query_text_len": qlen,
         "region_filter": region, "latency_ms": lat, "top5_professor_ids": top5, "created_at": created_at},
        resolve_jsonl_path(db_path, jsonl_path), immediate=False,
    )
    return query_id


def log_feedback(
    db_path: Path = DEFAULT_DB_PATH, query_id: str = "", professor_id: str = "",
    rank_position: int = 1, action: str = "", reject_reason: str | None = None,
    jsonl_path: Path | None = None,
) -> str:
    """Validate and persist a Fit Card feedback event to SQLite and optionally sync HF JSONL."""
    act = (action or "").strip().lower()
    if act not in VALID_ACTIONS:
        raise ValueError(f"Unsupported feedback action: {action}")
    reason = reject_reason.strip() if isinstance(reject_reason, str) and reject_reason.strip() else None
    if act == "not_relevant" and reason is not None and reason not in VALID_REJECT_REASONS:
        raise ValueError(f"Unsupported reject_reason: {reason}")
    if act != "not_relevant":
        reason = None
    event_id, rank, created_at = str(uuid.uuid4()), int(rank_position), _utc_now()
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute("INSERT INTO feedback_events VALUES (?, ?, ?, ?, ?, ?, ?);",
                         (event_id, query_id, professor_id, rank, act, reason, created_at))
    finally:
        conn.close()
    _append_and_sync(
        {"event_type": "feedback", "event_id": event_id, "query_id": query_id, "professor_id": professor_id,
         "rank_position": rank, "action": act, "reject_reason": reason, "created_at": created_at},
        resolve_jsonl_path(db_path, jsonl_path), immediate=True,
    )
    return event_id


def build_outreach_hook(prof_name: str, top_papers: list[dict[str, Any]], query_text: str = "") -> str:
    """Generate a deterministic, citation-grounded 2-sentence outreach hook (zero LLM cost)."""
    parts = (prof_name or "").strip().split()
    last_name = parts[-1] if parts else "Professor"
    if top_papers:
        p0 = top_papers[0]
        title, year = (p0.get("title") or "your recent work").strip(), p0.get("pub_year") or "recent"
        focus = ", ".join((p0.get("matched_keywords") or tokenize(query_text)[:3])[:3]) or "this research direction"
        return (f'Dear Prof. {last_name}, I read your {year} paper "{title}" and noticed strong '
                f"methodological overlap with my current work on {focus}. Are you considering MS/PhD "
                f"or research intern applicants for the upcoming cycle?")
    focus = ", ".join(tokenize(query_text)[:3]) or "your group's research focus"
    return (f"Dear Prof. {last_name}, your lab's recent publications align closely with my work on "
            f"{focus}. Are you accepting MS/PhD or research intern applicants for the upcoming cycle?")


def summarize_telemetry(conn: sqlite3.Connection) -> dict[str, int]:
    """Return lightweight aggregate counts of logged queries and feedback events."""
    q_cnt = conn.execute("SELECT COUNT(*) FROM query_logs;").fetchone()[0]
    f_cnt = conn.execute("SELECT COUNT(*) FROM feedback_events;").fetchone()[0]
    return {"query_logs": q_cnt, "feedback_events": f_cnt}
