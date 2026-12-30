"""SQLite schema definition and idempotent initialization for LabPulse."""

from __future__ import annotations

import argparse
from pathlib import Path
import sqlite3

DEFAULT_DB_PATH = Path("data") / "labpulse.db"

EXPECTED_TABLES: tuple[str, ...] = (
    "professors",
    "papers",
    "grants",
    "query_logs",
    "feedback_events",
)

DDL_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS professors (
        professor_id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        institution TEXT NOT NULL,
        country_code TEXT NOT NULL,
        openalex_url TEXT NOT NULL,
        new_first_authors_24m INTEGER NOT NULL DEFAULT 0,
        grant_coverage_scope TEXT NOT NULL CHECK (
            grant_coverage_scope IN ('US_FEDERAL_CHECKED', 'OUT_OF_SCOPE')
        ),
        active_grant_runway_months REAL,
        updated_at TEXT NOT NULL
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS papers (
        paper_id TEXT PRIMARY KEY,
        professor_id TEXT NOT NULL,
        doi_url TEXT,
        title TEXT NOT NULL,
        abstract TEXT,
        pub_year INTEGER NOT NULL,
        is_pi_last_author INTEGER NOT NULL DEFAULT 0 CHECK (
            is_pi_last_author IN (0, 1)
        ),
        embedding_row_idx INTEGER,
        FOREIGN KEY (professor_id) REFERENCES professors(professor_id) ON DELETE CASCADE
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS grants (
        grant_id TEXT PRIMARY KEY,
        professor_id TEXT NOT NULL,
        agency TEXT NOT NULL CHECK (agency IN ('NSF', 'NIH')),
        title TEXT NOT NULL,
        award_amount_usd REAL,
        end_date TEXT NOT NULL,
        match_confidence REAL NOT NULL CHECK (
            match_confidence >= 0.0 AND match_confidence <= 1.0
        ),
        FOREIGN KEY (professor_id) REFERENCES professors(professor_id) ON DELETE CASCADE
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS query_logs (
        query_id TEXT PRIMARY KEY,
        session_id TEXT NOT NULL,
        query_text_len INTEGER NOT NULL,
        region_filter TEXT NOT NULL,
        latency_ms REAL NOT NULL,
        top5_professor_ids TEXT NOT NULL,
        created_at TEXT NOT NULL
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS feedback_events (
        event_id TEXT PRIMARY KEY,
        query_id TEXT NOT NULL,
        professor_id TEXT NOT NULL,
        rank_position INTEGER NOT NULL,
        action TEXT NOT NULL CHECK (
            action IN ('shortlist', 'copy_hook', 'not_relevant')
        ),
        reject_reason TEXT,
        created_at TEXT NOT NULL,
        FOREIGN KEY (query_id) REFERENCES query_logs(query_id) ON DELETE CASCADE,
        FOREIGN KEY (professor_id) REFERENCES professors(professor_id) ON DELETE CASCADE
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_professors_country_code ON professors(country_code);",
    "CREATE INDEX IF NOT EXISTS idx_papers_professor_id ON papers(professor_id);",
    "CREATE INDEX IF NOT EXISTS idx_papers_pub_year ON papers(pub_year);",
    "CREATE INDEX IF NOT EXISTS idx_grants_professor_id ON grants(professor_id);",
    "CREATE INDEX IF NOT EXISTS idx_grants_end_date ON grants(end_date);",
    "CREATE INDEX IF NOT EXISTS idx_query_logs_session_id ON query_logs(session_id);",
    "CREATE INDEX IF NOT EXISTS idx_feedback_events_query_id ON feedback_events(query_id);",
    "CREATE INDEX IF NOT EXISTS idx_feedback_events_professor_id ON feedback_events(professor_id);",
)


def get_connection(db_path: str | Path = DEFAULT_DB_PATH) -> sqlite3.Connection:
    """Open a SQLite connection with foreign key enforcement and Row factory."""
    db_str = str(db_path)
    if db_str != ":memory:":
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_str)
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.row_factory = sqlite3.Row
    return conn


def apply_schema(conn: sqlite3.Connection) -> None:
    """Apply all table and index DDL statements idempotently on an open connection."""
    conn.execute("PRAGMA foreign_keys = ON;")
    with conn:
        for statement in DDL_STATEMENTS:
            conn.execute(statement)


def init_db(db_path: str | Path = DEFAULT_DB_PATH) -> Path:
    """Initialize the LabPulse SQLite database schema idempotently."""
    resolved_path = Path(db_path)
    conn = get_connection(db_path)
    try:
        apply_schema(conn)
    finally:
        conn.close()
    return resolved_path


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Initialize or migrate the LabPulse SQLite database schema."
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=DEFAULT_DB_PATH,
        help="Path to the SQLite database file (default: data/labpulse.db).",
    )
    return parser.parse_args()


def main() -> None:
    """CLI entrypoint for idempotent schema initialization."""
    args = _parse_args()
    db_path = init_db(args.db)
    print(f"Initialized LabPulse schema at: {db_path}")


if __name__ == "__main__":
    main()
