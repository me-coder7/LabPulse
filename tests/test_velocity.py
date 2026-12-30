"""Offline unit tests for 24-month new first-author velocity calculation."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from typing import Any

from src.db.schema import get_connection, init_db
from src.etl.compute_velocity import compute_velocity, is_alphabetical_authorship


def _seed_prof_and_papers(db_path: Path) -> tuple[str, str]:
    init_db(db_path)
    now = datetime.now(timezone.utc)
    recent_date = (now - timedelta(days=90)).strftime("%Y-%m-%d")
    old_date = (now - timedelta(days=900)).strftime("%Y-%m-%d")
    recent_year = int(recent_date[:4])
    old_year = int(old_date[:4])

    conn = get_connection(db_path)
    try:
        with conn:
            for pid, name in [("A1", "Zoe Senior"), ("A2", "Alice Theory")]:
                conn.execute(
                    """
                    INSERT INTO professors (
                        professor_id, name, institution, country_code, openalex_url,
                        new_first_authors_24m, grant_coverage_scope, active_grant_runway_months, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (pid, name, "MIT", "US", f"https://openalex.org/{pid}", 0, "US_FEDERAL_CHECKED", None, "2026-12-30T00:00:00Z"),
                )
            for wid, pid, yr, last_flag in [
                ("W1", "A1", recent_year, 1),  # Student S1 first, PI A1 last
                ("W2", "A1", recent_year, 1),  # Same student S1 first, PI A1 last (deduped!)
                ("W3", "A1", recent_year, 1),  # Student S2 first, PI A1 last
                ("W4", "A1", recent_year, 1),  # Single-author PI A1 (excluded!)
                ("W5", "A1", old_year, 1),     # >24m old paper (excluded!)
                ("W6", "A1", recent_year, 0),  # PI A1 is first author, not last (excluded!)
                ("W7", "A2", recent_year, 1),  # Alphabetical 3-author paper
                ("W8", "A2", recent_year, 1),  # Alphabetical 3-author paper
            ]:
                conn.execute(
                    """
                    INSERT INTO papers (
                        paper_id, professor_id, doi_url, title, abstract,
                        pub_year, is_pi_last_author, embedding_row_idx
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (wid, pid, f"https://doi.org/10.1000/{wid}", f"Paper {wid}", "Abstract", yr, last_flag, None),
                )
    finally:
        conn.close()
    return recent_date, old_date


def test_is_alphabetical_authorship() -> None:
    """Verify alphabetical detection triggers for >=3 sorted surnames only."""
    assert is_alphabetical_authorship([
        {"author_id": "1", "name": "Bob Adams"},
        {"author_id": "2", "name": "Eve Brown"},
        {"author_id": "3", "name": "Alice Clark"},
    ])
    assert not is_alphabetical_authorship([
        {"author_id": "1", "name": "Bob Clark"},
        {"author_id": "2", "name": "Eve Brown"},
        {"author_id": "3", "name": "Alice Adams"},
    ])
    assert not is_alphabetical_authorship([
        {"author_id": "1", "name": "Bob Adams"},
        {"author_id": "2", "name": "Alice Clark"},
    ])


def test_compute_velocity_counts_edge_cases_and_backfills(tmp_path: Path) -> None:
    """Verify unique 24m first-author counts, single-author/alpha flags, and API backfill."""
    db_path = tmp_path / "vel.db"
    auth_path = tmp_path / "authorships.jsonl"
    flags_path = tmp_path / "flags.json"
    recent_date, old_date = _seed_prof_and_papers(db_path)

    # Put W1..W7 in local cache; leave W8 missing to verify batch OpenAlex backfill.
    cached_rows = [
        {"paper_id": "W1", "pub_year": int(recent_date[:4]), "publication_date": recent_date,
         "authorships": [{"author_id": "S1", "name": "Sam Junior"}, {"author_id": "A1", "name": "Zoe Senior"}]},
        {"paper_id": "W2", "pub_year": int(recent_date[:4]), "publication_date": recent_date,
         "authorships": [{"author_id": "S1", "name": "Sam Junior"}, {"author_id": "A1", "name": "Zoe Senior"}]},
        {"paper_id": "W3", "pub_year": int(recent_date[:4]), "publication_date": recent_date,
         "authorships": [{"author_id": "S2", "name": "Nora Lin"}, {"author_id": "A1", "name": "Zoe Senior"}]},
        {"paper_id": "W4", "pub_year": int(recent_date[:4]), "publication_date": recent_date,
         "authorships": [{"author_id": "A1", "name": "Zoe Senior"}]},
        {"paper_id": "W5", "pub_year": int(old_date[:4]), "publication_date": old_date,
         "authorships": [{"author_id": "S3", "name": "Old Student"}, {"author_id": "A1", "name": "Zoe Senior"}]},
        {"paper_id": "W6", "pub_year": int(recent_date[:4]), "publication_date": recent_date,
         "authorships": [{"author_id": "A1", "name": "Zoe Senior"}, {"author_id": "S4", "name": "Other Prof"}]},
        {"paper_id": "W7", "pub_year": int(recent_date[:4]), "publication_date": recent_date,
         "authorships": [
             {"author_id": "S5", "name": "Carl Baker"},
             {"author_id": "S6", "name": "Dan Miller"},
             {"author_id": "A2", "name": "Alice Theory"},
         ]},
    ]
    auth_path.write_text("\n".join(json.dumps(r) for r in cached_rows) + "\n", encoding="utf-8")

    class _FakeBackfillClient:
        def get(self, endpoint: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
            assert endpoint == "works"
            assert "W8" in (params or {}).get("filter", "")
            return {
                "results": [{
                    "id": "https://openalex.org/W8",
                    "publication_date": recent_date,
                    "publication_year": int(recent_date[:4]),
                    "authorships": [
                        {"author": {"id": "https://openalex.org/S7", "display_name": "Amy Chen"}},
                        {"author": {"id": "https://openalex.org/S8", "display_name": "Ben Davis"}},
                        {"author": {"id": "https://openalex.org/A2", "display_name": "Alice Theory"}},
                    ],
                }]
            }

    stats = compute_velocity(db_path=db_path, authorships_path=auth_path, flags_path=flags_path, client=_FakeBackfillClient())  # type: ignore[arg-type]

    assert stats["professors_updated"] == 2
    assert stats["backfilled_from_api"] == 1
    assert stats["single_author_papers_skipped"] == 1
    assert stats["alphabetical_papers_detected"] == 2
    assert stats["alphabetical_order_flagged_profs"] == 1

    conn = get_connection(db_path)
    try:
        rows = {r["professor_id"]: r["new_first_authors_24m"] for r in conn.execute("SELECT professor_id, new_first_authors_24m FROM professors;").fetchall()}
    finally:
        conn.close()

    assert rows["A1"] == 2  # S1 and S2 only
    assert rows["A2"] == 2  # S5 and S7, flagged as alphabetical-order suspect
    flags = json.loads(flags_path.read_text(encoding="utf-8"))
    assert flags["alphabetical_order_flagged_profs"][0]["professor_id"] == "A2"
