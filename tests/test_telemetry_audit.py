"""Offline unit tests for WF-04 telemetry audit script (scripts/audit_telemetry.py)."""

from __future__ import annotations

import json
from pathlib import Path
import sys

from scripts.audit_telemetry import (
    compute_telemetry_audit,
    format_audit_markdown,
    load_telemetry_records,
    main as audit_main,
)
from src.db.schema import get_connection, init_db


def _seed_sample_db(db_path: Path) -> None:
    init_db(db_path)
    conn = get_connection(db_path)
    try:
        with conn:
            for pid, name in [("P1", "Prof One"), ("P2", "Prof Two"), ("P3", "Prof Three")]:
                conn.execute(
                    "INSERT INTO professors VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);",
                    (pid, name, "Test U", "US", f"https://openalex.org/{pid}", 5, "US_FEDERAL_CHECKED", 18.0, "2027-01-01T00:00:00Z"),
                )
            queries = [
                ("Q1", "S1", 50, "ALL", 100.0, '["P1","P2"]', "2027-01-01T10:00:00Z"),
                ("Q2", "S1", 40, "US", 200.0, '["P1","P3"]', "2027-01-01T10:05:00Z"),
                ("Q3", "S2", 60, "EU", 300.0, '["P2"]', "2027-01-01T10:10:00Z"),
            ]
            conn.executemany("INSERT INTO query_logs VALUES (?, ?, ?, ?, ?, ?, ?);", queries)
            feedback = [
                # Duplicate positive clicks on same top-5 card (Q1, P1) collapse to 1 positive card.
                ("E1", "Q1", "P1", 1, "shortlist", None, "2027-01-01T10:00:10Z"),
                ("E2", "Q1", "P1", 1, "copy_hook", None, "2027-01-01T10:00:20Z"),
                ("E3", "Q1", "P2", 2, "not_relevant", "Wrong Subfield", "2027-01-01T10:00:30Z"),
                ("E4", "Q2", "P1", 3, "copy_hook", None, "2027-01-01T10:05:10Z"),
                # Rank > 5 rejection must not enter P@5 proxy but counts toward reject_reason breakdown.
                ("E5", "Q2", "P3", 7, "not_relevant", "Wrong Affiliation", "2027-01-01T10:05:20Z"),
            ]
            conn.executemany("INSERT INTO feedback_events VALUES (?, ?, ?, ?, ?, ?, ?);", feedback)
    finally:
        conn.close()


def test_audit_telemetry_from_sqlite_and_empty_case(tmp_path: Path) -> None:
    """Verify sessions, latency quantiles, deduplicated P@5 proxy, and reject percentages."""
    empty = compute_telemetry_audit([], [], source="empty")
    assert empty["total_sessions"] == 0
    assert empty["total_queries"] == 0
    assert empty["precision_at_5"] == 0.0
    assert len(empty["reject_reasons"]) == 5

    db_path = tmp_path / "telemetry_audit.db"
    _seed_sample_db(db_path)
    src, queries, feedback = load_telemetry_records(db_path=db_path)
    assert src == f"sqlite:{db_path}"

    report = compute_telemetry_audit(queries, feedback, source=src)
    assert report["total_sessions"] == 2
    assert report["total_queries"] == 3
    assert report["latency_p50_ms"] == 200.0
    assert report["latency_p95_ms"] == 290.0
    assert report["rated_top5_cards"] == 3
    assert report["positive_top5_cards"] == 2
    assert report["precision_at_5_pct"] == 66.67

    reasons = {r["reason"]: r for r in report["reject_reasons"]}
    assert reasons["Wrong Subfield"]["count"] == 1
    assert reasons["Wrong Subfield"]["pct"] == 50.0
    assert reasons["Wrong Affiliation"]["count"] == 1
    assert reasons["Wrong Affiliation"]["pct"] == 50.0
    assert reasons["Outdated Focus"]["count"] == 0

    md = format_audit_markdown(report)
    assert "Precision@5 Proxy | 66.67%" in md
    assert "Wrong Affiliation | 1 | 50.00%" in md


def test_audit_telemetry_jsonl_cli_and_markdown_export(tmp_path: Path, monkeypatch, capsys) -> None:
    """Verify JSONL input parsing and --export flag output via CLI."""
    jsonl_path = tmp_path / "telemetry_events.jsonl"
    out_md = tmp_path / "TELEMETRY_AUDIT.md"
    events = [
        {"event_type": "query", "query_id": "Q1", "session_id": "S1", "query_text_len": 30, "region_filter": "IN", "latency_ms": 150.0, "top5_professor_ids": ["P1"], "created_at": "2027-01-01T10:00:00Z"},
        {"event_type": "feedback", "event_id": "E1", "query_id": "Q1", "professor_id": "P1", "rank_position": 2, "action": "shortlist", "reject_reason": None, "created_at": "2027-01-01T10:00:10Z"},
        {"event_type": "feedback", "event_id": "E2", "query_id": "Q1", "professor_id": "P2", "rank_position": 4, "action": "not_relevant", "reject_reason": "Not Taking Students", "created_at": "2027-01-01T10:00:20Z"},
    ]
    jsonl_path.write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")

    monkeypatch.setattr(sys, "argv", ["audit_telemetry.py", "--jsonl", str(jsonl_path), "--export", "--out", str(out_md)])
    audit_main()
    captured = capsys.readouterr().out
    assert "Precision@5 Proxy | 50.00%" in captured
    assert out_md.is_file()
    md_text = out_md.read_text(encoding="utf-8")
    assert "| Not Taking Students | 1 | 100.00% |" in md_text
