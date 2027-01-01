"""Offline/post-launch telemetry audit script (WF-04) for SQLite or JSONL logs."""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import os
from pathlib import Path
import sys
from typing import Any

import numpy as np

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from src.api.telemetry import TELEMETRY_FILENAME, VALID_ACTIONS, VALID_REJECT_REASONS, read_jsonl_telemetry
from src.db.schema import DEFAULT_DB_PATH, get_connection

DEFAULT_JSONL_PATH = Path("data") / TELEMETRY_FILENAME
DEFAULT_EXPORT_PATH = Path("docs") / "TELEMETRY_AUDIT.md"


def _read_sqlite_telemetry(db_path: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    conn = get_connection(db_path)
    try:
        q_rows = [dict(r) for r in conn.execute("SELECT * FROM query_logs ORDER BY created_at;").fetchall()]
        f_rows = [dict(r) for r in conn.execute("SELECT * FROM feedback_events ORDER BY created_at;").fetchall()]
        return q_rows, f_rows
    finally:
        conn.close()


def _pull_hf_jsonl(dest_path: Path) -> Path:
    repo = os.environ.get("HF_TELEMETRY_REPO", "").strip()
    token = os.environ.get("HF_TOKEN", "").strip()
    if not repo or not token:
        raise RuntimeError("HF_TELEMETRY_REPO and HF_TOKEN must be set to pull remote telemetry.")
    from huggingface_hub import hf_hub_download

    cached = Path(hf_hub_download(
        repo_id=repo, filename=TELEMETRY_FILENAME, repo_type="dataset", token=token, force_download=True,
    ))
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    dest_path.write_bytes(cached.read_bytes())
    return dest_path


def load_telemetry_records(
    db_path: Path | None = None,
    jsonl_path: Path | None = None,
    pull_hf: bool = False,
) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]]]:
    """Load query and feedback logs from JSONL or SQLite with explicit flag priority."""
    if pull_hf:
        target = jsonl_path or DEFAULT_JSONL_PATH
        pulled = _pull_hf_jsonl(target)
        q, f = read_jsonl_telemetry(pulled)
        return f"jsonl:{pulled}", q, f
    if jsonl_path is not None:
        if not jsonl_path.is_file():
            raise FileNotFoundError(f"Telemetry JSONL not found: {jsonl_path}")
        q, f = read_jsonl_telemetry(jsonl_path)
        return f"jsonl:{jsonl_path}", q, f
    if db_path is not None:
        if not db_path.is_file():
            raise FileNotFoundError(f"SQLite telemetry DB not found: {db_path}")
        q, f = _read_sqlite_telemetry(db_path)
        return f"sqlite:{db_path}", q, f

    if DEFAULT_DB_PATH.is_file():
        q, f = _read_sqlite_telemetry(DEFAULT_DB_PATH)
        if q or f or not DEFAULT_JSONL_PATH.is_file():
            return f"sqlite:{DEFAULT_DB_PATH}", q, f
    if DEFAULT_JSONL_PATH.is_file():
        q, f = read_jsonl_telemetry(DEFAULT_JSONL_PATH)
        return f"jsonl:{DEFAULT_JSONL_PATH}", q, f
    raise FileNotFoundError("Neither data/labpulse.db nor data/telemetry_events.jsonl was found.")


def compute_telemetry_audit(
    queries: list[dict[str, Any]],
    feedback: list[dict[str, Any]],
    source: str = "sqlite",
) -> dict[str, Any]:
    """Compute sessions, latency quantiles, Precision@5 proxy, and reject reason rates."""
    uniq_q = list({str(q["query_id"]): q for q in queries if q.get("query_id")}.values())
    uniq_f = list({str(f["event_id"]): f for f in feedback if f.get("event_id")}.values())
    uniq_f.sort(key=lambda r: str(r.get("created_at") or ""))

    sessions = {str(q.get("session_id") or "").strip() for q in uniq_q if str(q.get("session_id") or "").strip()}
    latencies = [float(q["latency_ms"]) for q in uniq_q if q.get("latency_ms") is not None]
    p50_ms = round(float(np.percentile(latencies, 50)), 2) if latencies else 0.0
    p95_ms = round(float(np.percentile(latencies, 95)), 2) if latencies else 0.0

    # Group top-5 feedback by unique (query_id, professor_id) card, keeping latest action per card.
    top5_cards: dict[tuple[str, str], str] = {}
    action_counts = Counter({a: 0 for a in VALID_ACTIONS})
    reject_counts = Counter({r: 0 for r in VALID_REJECT_REASONS})
    total_not_relevant = 0

    for ev in uniq_f:
        act = str(ev.get("action") or "").strip().lower()
        if act:
            action_counts[act] += 1
        rank = int(ev.get("rank_position") or 0)
        if 1 <= rank <= 5 and ev.get("query_id") and ev.get("professor_id"):
            top5_cards[(str(ev["query_id"]), str(ev["professor_id"]))] = act
        if act == "not_relevant":
            total_not_relevant += 1
            reason = str(ev.get("reject_reason") or "").strip() or "Unspecified"
            reject_counts[reason] += 1

    rated_top5 = len(top5_cards)
    pos_top5 = sum(1 for act in top5_cards.values() if act in ("shortlist", "copy_hook"))
    precision_at_5 = round(pos_top5 / rated_top5, 4) if rated_top5 else 0.0

    extra_reasons = [r for r in sorted(reject_counts) if r not in VALID_REJECT_REASONS]
    reason_rows = [
        {
            "reason": reason,
            "count": int(reject_counts[reason]),
            "pct": round((reject_counts[reason] / total_not_relevant) * 100.0, 2) if total_not_relevant else 0.0,
        }
        for reason in [*VALID_REJECT_REASONS, *extra_reasons]
        if reason in VALID_REJECT_REASONS or reject_counts[reason] > 0
    ]

    return {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": source,
        "total_sessions": len(sessions),
        "total_queries": len(uniq_q),
        "total_feedback_events": len(uniq_f),
        "latency_p50_ms": p50_ms,
        "latency_p95_ms": p95_ms,
        "rated_top5_cards": rated_top5,
        "positive_top5_cards": pos_top5,
        "precision_at_5": precision_at_5,
        "precision_at_5_pct": round(precision_at_5 * 100.0, 2),
        "action_counts": dict(action_counts),
        "total_not_relevant": total_not_relevant,
        "reject_reasons": reason_rows,
        "region_counts": dict(Counter(str(q.get("region_filter") or "ALL").upper() for q in uniq_q)),
    }


def format_audit_markdown(report: dict[str, Any]) -> str:
    """Format telemetry audit metrics as a clean Markdown summary."""
    lines = [
        "# LabPulse Telemetry Audit (WF-04)",
        "",
        f"- **Generated (UTC):** `{report['generated_at']}`",
        f"- **Source:** `{report['source']}`",
        "",
        "## Usage, Latency & Precision@5 Proxy",
        "",
        "| Metric | Value |",
        "| :--- | ---: |",
        f"| Total Anonymized Sessions | {report['total_sessions']} |",
        f"| Total Queries | {report['total_queries']} |",
        f"| Latency p50 (ms) | {report['latency_p50_ms']:.2f} |",
        f"| Latency p95 (ms) | {report['latency_p95_ms']:.2f} |",
        f"| Rated Top-5 Cards | {report['rated_top5_cards']} |",
        f"| Positive Top-5 Cards (`shortlist` + `copy_hook`) | {report['positive_top5_cards']} |",
        f"| Precision@5 Proxy | {report['precision_at_5_pct']:.2f}% |",
        f"| Total Feedback Events | {report['total_feedback_events']} |",
        "",
        "## Feedback Action & Reject Reason Breakdown",
        "",
        f"- **Actions:** `shortlist` = {report['action_counts'].get('shortlist', 0)}, "
        f"`copy_hook` = {report['action_counts'].get('copy_hook', 0)}, "
        f"`not_relevant` = {report['action_counts'].get('not_relevant', 0)}",
        "",
        "| Reject Reason | Count | Share of Rejections |",
        "| :--- | ---: | ---: |",
    ]
    for row in report["reject_reasons"]:
        lines.append(f"| {row['reason']} | {row['count']} | {row['pct']:.2f}% |")
    if report["region_counts"]:
        reg_summary = ", ".join(f"`{k}` = {v}" for k, v in sorted(report["region_counts"].items()))
        lines.extend(["", f"- **Region Filters:** {reg_summary}"])
    return "\n".join(lines) + "\n"


def main() -> None:
    """CLI entrypoint for WF-04 telemetry auditing and Markdown export."""
    parser = argparse.ArgumentParser(description="Audit LabPulse query/feedback telemetry.")
    parser.add_argument("--db", type=Path, default=None, help="Path to SQLite DB (default: data/labpulse.db).")
    parser.add_argument("--jsonl", type=Path, default=None, help="Path to downloaded telemetry_events.jsonl.")
    parser.add_argument("--pull-hf", action="store_true", help="Pull telemetry_events.jsonl from HF_TELEMETRY_REPO first.")
    parser.add_argument("--export", action="store_true", help="Write Markdown audit summary to docs/TELEMETRY_AUDIT.md.")
    parser.add_argument("--out", type=Path, default=DEFAULT_EXPORT_PATH, help="Export destination path when --export is set.")
    args = parser.parse_args()

    source, queries, feedback = load_telemetry_records(db_path=args.db, jsonl_path=args.jsonl, pull_hf=args.pull_hf)
    report = compute_telemetry_audit(queries=queries, feedback=feedback, source=source)
    md = format_audit_markdown(report)
    print(md, end="")
    if args.export:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(md, encoding="utf-8")
        print(f"Exported audit report to {args.out}")


if __name__ == "__main__":
    main()
