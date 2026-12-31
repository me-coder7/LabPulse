"""Offline unit tests for NSF/NIH grant fuzzy matching and DB validation."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
from typing import Any

import pytest

from src.db.schema import get_connection, init_db
from src.etl.fetch_grants import (
    normalize_institution,
    normalize_person_name,
    run_grant_etl,
    score_pi_institution_match,
)
from src.etl.validate_db import validate_and_export_report


def test_fuzzy_pi_and_institution_matching_guards_collisions() -> None:
    """Verify >=0.88 matching handles variants while rejecting wrong campuses."""
    assert normalize_institution("Georgia Tech Research Corporation") == "georgia institute of technology"
    assert normalize_person_name("ZOU, JAMES Y.") == "james zou"

    ok_gt, conf_gt = score_pi_institution_match("Dhruv Batra", "Dhruv Batra", "Georgia Institute of Technology", "Georgia Tech Research Corporation")
    assert ok_gt and conf_gt >= 0.88

    ok_uc, _ = score_pi_institution_match("Pieter Abbeel", "Pieter Abbeel", "University of California, Berkeley", "University of California, Los Angeles")
    assert not ok_uc

    ok_mayo, _ = score_pi_institution_match("James Y. Zou", "JAMES ZOU", "Stanford University", "MAYO CLINIC ARIZONA")
    assert not ok_mayo


class _FakeGrantClient:
    def fetch_nsf_awards(self, pi_name: str, exp_start_mmddyyyy: str) -> list[dict[str, Any]]:
        if "Zou" in pi_name:
            return [
                {
                    "id": "2500001", "title": "Active NSF ML", "awardeeName": "Leland Stanford Junior University",
                    "pdPIName": "James Zou", "fundsObligatedAmt": "450000", "expDate": "12/31/2028",
                },
                {
                    "id": "1900001", "title": "Expired NSF", "awardeeName": "Stanford University",
                    "pdPIName": "James Zou", "fundsObligatedAmt": "200000", "expDate": "01/01/2020",
                },
                {
                    "id": "2500002", "title": "Wrong Campus NSF", "awardeeName": "University of California, Los Angeles",
                    "pdPIName": "James Zou", "fundsObligatedAmt": "300000", "expDate": "12/31/2028",
                },
            ]
        return []

    def fetch_nih_projects(self, pi_names: list[dict[str, str]]) -> list[dict[str, Any]]:
        return [
            {
                "project_num": "1R01AI999999-01",
                "project_title": "Stanford Clinical AI",
                "award_amount": 600000,
                "project_end_date": "2029-06-30T00:00:00",
                "organization": {"org_name": "STANFORD UNIVERSITY"},
                "principal_investigators": [{"full_name": "JAMES ZOU"}],
            },
            {
                "project_num": "5U01CA000001-01",
                "project_title": "Mayo Subcontract",
                "award_amount": 400000,
                "project_end_date": "2029-06-30T00:00:00",
                "organization": {"org_name": "MAYO CLINIC ARIZONA"},
                "principal_investigators": [{"full_name": "JAMES ZOU"}],
            },
        ]


def test_run_grant_etl_and_validate_db(tmp_path: Path) -> None:
    """Verify active grant filtering, US runway calculation, OUT_OF_SCOPE protection, and report export."""
    db_path = tmp_path / "grants_test.db"
    ckpt_path = tmp_path / "grants_ckpt.json"
    report_path = tmp_path / "etl_report.json"
    init_db(db_path)

    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO professors VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);",
                ("A1", "James Y. Zou", "Stanford University", "US", "https://openalex.org/A1", 5, "US_FEDERAL_CHECKED", None, "2026-12-30T00:00:00Z"),
            )
            conn.execute(
                "INSERT INTO professors VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);",
                ("A2", "Andrew Zisserman", "University of Oxford", "GB", "https://openalex.org/A2", 4, "OUT_OF_SCOPE", None, "2026-12-30T00:00:00Z"),
            )
            conn.execute(
                "INSERT INTO papers VALUES (?, ?, ?, ?, ?, ?, ?, ?);",
                ("W1", "A1", "https://doi.org/10.1000/w1", "Paper 1", "Valid abstract", 2026, 1, None),
            )
    finally:
        conn.close()

    stats = run_grant_etl(
        db_path=db_path, checkpoint_path=ckpt_path, workers=1, reset_checkpoint=True,
        client=_FakeGrantClient(),  # type: ignore[arg-type]
    )
    assert stats["us_profs_processed"] == 1
    assert stats["nsf_grants_upserted"] == 1
    assert stats["nih_grants_upserted"] == 1

    report = validate_and_export_report(db_path=db_path, report_path=report_path)
    assert report["total_professors"] == 2
    assert report["total_active_grants"] == 2
    assert report["active_grants_by_agency"] == {"NIH": 1, "NSF": 1}
    assert report["max_us_grant_runway_months"] > 0.0
    assert report["phase_1_gate_met"] is False  # < 3000 PIs in fixture
    assert json.loads(report_path.read_text(encoding="utf-8"))["valid_doi_pct"] == 100.0

    # Pre-existing grant that has since expired must be pruned on re-run.
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO grants VALUES (?, ?, ?, ?, ?, ?, ?);",
                ("EXPIRED-PREV", "A1", "NSF", "Old Grant", 1000.0, "2020-01-01", 0.99),
            )
    finally:
        conn.close()
    run_grant_etl(
        db_path=db_path, checkpoint_path=ckpt_path, workers=1, reset_checkpoint=False,
        client=_FakeGrantClient(),  # type: ignore[arg-type]
    )
    assert validate_and_export_report(db_path=db_path, report_path=report_path)["total_active_grants"] == 2

    # Injecting an invalid DOI must fail strict validation.
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO papers VALUES (?, ?, ?, ?, ?, ?, ?, ?);",
                ("W_BAD", "A1", "not-a-doi", "Bad DOI", "Abstract", 2026, 0, None),
            )
    finally:
        conn.close()

    with pytest.raises(AssertionError):
        validate_and_export_report(db_path=db_path, report_path=report_path, strict=True)
