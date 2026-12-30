"""Unit tests for SQLite database schema and Phase 0 seed metadata."""

from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
import sqlite3

import pytest

from src.db.schema import EXPECTED_TABLES, get_connection, init_db

REPO_ROOT = Path(__file__).resolve().parent.parent
SEED_FILE = REPO_ROOT / "data" / "seed_universities.json"

EXPECTED_COLUMNS: dict[str, list[str]] = {
    "professors": [
        "professor_id",
        "name",
        "institution",
        "country_code",
        "openalex_url",
        "new_first_authors_24m",
        "grant_coverage_scope",
        "active_grant_runway_months",
        "updated_at",
    ],
    "papers": [
        "paper_id",
        "professor_id",
        "doi_url",
        "title",
        "abstract",
        "pub_year",
        "is_pi_last_author",
        "embedding_row_idx",
    ],
    "grants": [
        "grant_id",
        "professor_id",
        "agency",
        "title",
        "award_amount_usd",
        "end_date",
        "match_confidence",
    ],
    "query_logs": [
        "query_id",
        "session_id",
        "query_text_len",
        "region_filter",
        "latency_ms",
        "top5_professor_ids",
        "created_at",
    ],
    "feedback_events": [
        "event_id",
        "query_id",
        "professor_id",
        "rank_position",
        "action",
        "reject_reason",
        "created_at",
    ],
}


def _insert_sample_professor(
    conn: sqlite3.Connection, professor_id: str = "A0000000001"
) -> None:
    conn.execute(
        """
        INSERT INTO professors (
            professor_id, name, institution, country_code, openalex_url,
            new_first_authors_24m, grant_coverage_scope,
            active_grant_runway_months, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            professor_id,
            "Sample Faculty",
            "Sample University",
            "US",
            f"https://openalex.org/{professor_id}",
            3,
            "US_FEDERAL_CHECKED",
            18.5,
            "2026-12-30T00:00:00Z",
        ),
    )


def _insert_sample_query_log(
    conn: sqlite3.Connection, query_id: str = "q-001"
) -> None:
    conn.execute(
        """
        INSERT INTO query_logs (
            query_id, session_id, query_text_len, region_filter,
            latency_ms, top5_professor_ids, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            query_id,
            "sess-001",
            120,
            "ALL",
            245.0,
            '["A0000000001"]',
            "2026-12-30T00:00:00Z",
        ),
    )


def test_init_db_creates_all_srs_tables(tmp_path: Path) -> None:
    """Verify init_db creates the exact five SRS tables."""
    db_path = tmp_path / "labpulse_test.db"
    init_db(db_path)

    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name;"
        ).fetchall()
        table_names = {row["name"] for row in rows}
    finally:
        conn.close()

    assert set(EXPECTED_TABLES).issubset(table_names)
    assert len(table_names.intersection(EXPECTED_TABLES)) == 5


def test_table_columns_match_srs(tmp_path: Path) -> None:
    """Verify every table's columns match the Master SRS schema."""
    db_path = tmp_path / "labpulse_test.db"
    init_db(db_path)

    conn = get_connection(db_path)
    try:
        for table_name, expected_cols in EXPECTED_COLUMNS.items():
            pragma_rows = conn.execute(f"PRAGMA table_info({table_name});").fetchall()
            actual_cols = [row["name"] for row in pragma_rows]
            assert actual_cols == expected_cols, (
                f"Column mismatch for table {table_name}: {actual_cols} != {expected_cols}"
            )
            pk_cols = [row["name"] for row in pragma_rows if row["pk"] > 0]
            assert len(pk_cols) == 1
    finally:
        conn.close()


def test_foreign_keys_and_constraints_enforced(tmp_path: Path) -> None:
    """Verify PRAGMA foreign_keys = ON and relational/check constraints enforce integrity."""
    db_path = tmp_path / "labpulse_fk.db"
    init_db(db_path)

    conn = get_connection(db_path)
    try:
        fk_status = conn.execute("PRAGMA foreign_keys;").fetchone()[0]
        assert fk_status == 1

        # Missing professor FK in papers must fail.
        with pytest.raises(sqlite3.IntegrityError):
            with conn:
                conn.execute(
                    """
                    INSERT INTO papers (
                        paper_id, professor_id, doi_url, title, abstract,
                        pub_year, is_pi_last_author, embedding_row_idx
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        "W0000000001",
                        "MISSING_PROF",
                        "https://doi.org/10.0000/test",
                        "Orphan Paper",
                        "Test abstract",
                        2025,
                        1,
                        0,
                    ),
                )

        # Missing professor FK in grants must fail.
        with pytest.raises(sqlite3.IntegrityError):
            with conn:
                conn.execute(
                    """
                    INSERT INTO grants (
                        grant_id, professor_id, agency, title,
                        award_amount_usd, end_date, match_confidence
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        "NSF-0000001",
                        "MISSING_PROF",
                        "NSF",
                        "Orphan Grant",
                        100000.0,
                        "2027-12-31",
                        0.95,
                    ),
                )

        # Insert valid parent records and verify feedback_events FK + valid full insert.
        with conn:
            _insert_sample_professor(conn, "A0000000001")
            _insert_sample_query_log(conn, "q-001")

        # Missing query_id FK in feedback_events must fail.
        with pytest.raises(sqlite3.IntegrityError):
            with conn:
                conn.execute(
                    """
                    INSERT INTO feedback_events (
                        event_id, query_id, professor_id, rank_position,
                        action, reject_reason, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        "ev-bad-query",
                        "missing-query",
                        "A0000000001",
                        1,
                        "shortlist",
                        None,
                        "2026-12-30T00:00:00Z",
                    ),
                )

        # Missing professor_id FK in feedback_events must fail.
        with pytest.raises(sqlite3.IntegrityError):
            with conn:
                conn.execute(
                    """
                    INSERT INTO feedback_events (
                        event_id, query_id, professor_id, rank_position,
                        action, reject_reason, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        "ev-bad-prof",
                        "q-001",
                        "MISSING_PROF",
                        1,
                        "not_relevant",
                        "Wrong Subfield",
                        "2026-12-30T00:00:00Z",
                    ),
                )

        # Valid children insert cleanly.
        with conn:
            conn.execute(
                """
                INSERT INTO papers (
                    paper_id, professor_id, doi_url, title, abstract,
                    pub_year, is_pi_last_author, embedding_row_idx
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "W0000000001",
                    "A0000000001",
                    "https://doi.org/10.0000/valid",
                    "Valid Paper",
                    "Reconstructed abstract.",
                    2026,
                    1,
                    None,
                ),
            )
            conn.execute(
                """
                INSERT INTO grants (
                    grant_id, professor_id, agency, title,
                    award_amount_usd, end_date, match_confidence
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "NSF-2500001",
                    "A0000000001",
                    "NSF",
                    "Valid Grant",
                    450000.0,
                    "2028-06-30",
                    0.94,
                ),
            )
            conn.execute(
                """
                INSERT INTO feedback_events (
                    event_id, query_id, professor_id, rank_position,
                    action, reject_reason, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    "ev-001",
                    "q-001",
                    "A0000000001",
                    1,
                    "shortlist",
                    None,
                    "2026-12-30T00:00:00Z",
                ),
            )
    finally:
        conn.close()


def test_init_db_is_idempotent(tmp_path: Path) -> None:
    """Verify running init_db twice succeeds without error and preserves existing rows."""
    db_path = tmp_path / "nested" / "labpulse_idem.db"
    init_db(db_path)

    conn = get_connection(db_path)
    try:
        with conn:
            _insert_sample_professor(conn, "A0000000002")
    finally:
        conn.close()

    # Run init_db a second time on the already-populated database.
    init_db(db_path)

    conn = get_connection(db_path)
    try:
        row = conn.execute(
            "SELECT professor_id, name FROM professors WHERE professor_id = ?;",
            ("A0000000002",),
        ).fetchone()
        assert row is not None
        assert row["name"] == "Sample Faculty"
    finally:
        conn.close()


def test_seed_universities_schema_and_regional_counts() -> None:
    """Verify seed_universities.json has 50 unique institutions (30 US, 12 EU, 8 IN)."""
    assert SEED_FILE.exists(), "data/seed_universities.json must exist"
    records = json.loads(SEED_FILE.read_text(encoding="utf-8"))

    assert isinstance(records, list)
    assert len(records) == 50

    names = [entry["name"] for entry in records]
    assert len(set(names)) == 50

    for entry in records:
        assert set(entry.keys()) == {"name", "country_code", "region"}
        assert isinstance(entry["name"], str) and entry["name"].strip()
        assert len(entry["country_code"]) == 2 and entry["country_code"].isupper()
        assert entry["region"] in {"US", "EU", "IN"}

    region_counts = Counter(entry["region"] for entry in records)
    assert region_counts == {"US": 30, "EU": 12, "IN": 8}
