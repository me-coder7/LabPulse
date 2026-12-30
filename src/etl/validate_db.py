"""Validate SQLite ETL integrity and export summary metrics to data/etl_report.json."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any

from src.db.schema import DEFAULT_DB_PATH, get_connection

DEFAULT_REPORT_PATH = Path("data") / "etl_report.json"


def validate_and_export_report(
    db_path: Path = DEFAULT_DB_PATH,
    report_path: Path = DEFAULT_REPORT_PATH,
    strict: bool = True,
) -> dict[str, Any]:
    """Run integrity assertions on LabPulse SQLite DB and export etl_report.json."""
    today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    conn = get_connection(db_path)
    try:
        fk_violations = conn.execute("PRAGMA foreign_key_check;").fetchall()
        assert len(fk_violations) == 0, f"Foreign key violations found: {len(fk_violations)}"

        total_profs = conn.execute("SELECT COUNT(*) FROM professors;").fetchone()[0]
        distinct_profs = conn.execute("SELECT COUNT(DISTINCT professor_id) FROM professors;").fetchone()[0]
        assert total_profs == distinct_profs, "Duplicate professor_ids detected"

        total_papers = conn.execute("SELECT COUNT(*) FROM papers;").fetchone()[0]
        distinct_papers = conn.execute("SELECT COUNT(DISTINCT paper_id) FROM papers;").fetchone()[0]
        assert total_papers == distinct_papers, "Duplicate paper_ids detected"

        invalid_doi_count = conn.execute(
            "SELECT COUNT(*) FROM papers WHERE doi_url IS NULL OR (LOWER(doi_url) NOT LIKE 'https://doi.org/%' AND LOWER(doi_url) NOT LIKE 'http://doi.org/%');"
        ).fetchone()[0]
        empty_abstract_count = conn.execute(
            "SELECT COUNT(*) FROM papers WHERE abstract IS NULL OR TRIM(abstract) = '';"
        ).fetchone()[0]

        if strict:
            assert invalid_doi_count == 0, f"Papers with invalid DOI URL: {invalid_doi_count}"
            assert empty_abstract_count == 0, f"Papers with empty abstract: {empty_abstract_count}"

        expired_grants = conn.execute("SELECT COUNT(*) FROM grants WHERE end_date <= ?;", (today_iso,)).fetchone()[0]
        low_conf_grants = conn.execute("SELECT COUNT(*) FROM grants WHERE match_confidence < 0.88;").fetchone()[0]
        out_of_scope_grants = conn.execute(
            "SELECT COUNT(*) FROM grants g JOIN professors p ON p.professor_id = g.professor_id WHERE p.grant_coverage_scope = 'OUT_OF_SCOPE';"
        ).fetchone()[0]
        bad_non_us = conn.execute(
            "SELECT COUNT(*) FROM professors WHERE country_code != 'US' AND (grant_coverage_scope != 'OUT_OF_SCOPE' OR active_grant_runway_months IS NOT NULL);"
        ).fetchone()[0]

        if strict:
            assert expired_grants == 0, f"Expired grants stored: {expired_grants}"
            assert low_conf_grants == 0, f"Grants below 0.88 confidence: {low_conf_grants}"
            assert out_of_scope_grants == 0, f"Grants linked to OUT_OF_SCOPE profs: {out_of_scope_grants}"
            assert bad_non_us == 0, f"Non-US professors with invalid grant scope/runway: {bad_non_us}"

        by_country = {
            r["country_code"]: r["cnt"]
            for r in conn.execute("SELECT country_code, COUNT(*) AS cnt FROM professors GROUP BY country_code ORDER BY cnt DESC;").fetchall()
        }
        by_scope = {
            r["grant_coverage_scope"]: r["cnt"]
            for r in conn.execute("SELECT grant_coverage_scope, COUNT(*) AS cnt FROM professors GROUP BY grant_coverage_scope;").fetchall()
        }
        grants_by_agency = {
            r["agency"]: r["cnt"]
            for r in conn.execute("SELECT agency, COUNT(*) AS cnt FROM grants GROUP BY agency;").fetchall()
        }
        profs_with_grants = conn.execute("SELECT COUNT(DISTINCT professor_id) FROM grants;").fetchone()[0]
        vel_row = conn.execute("SELECT AVG(new_first_authors_24m) AS avg_v, MAX(new_first_authors_24m) AS max_v FROM professors;").fetchone()
        runway_row = conn.execute(
            "SELECT AVG(active_grant_runway_months) AS avg_r, MAX(active_grant_runway_months) AS max_r FROM professors WHERE grant_coverage_scope = 'US_FEDERAL_CHECKED';"
        ).fetchone()
    finally:
        conn.close()

    valid_doi_pct = round(100.0 * (total_papers - invalid_doi_count) / total_papers, 2) if total_papers else 100.0
    report: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "total_professors": total_profs,
        "total_papers": total_papers,
        "valid_doi_pct": valid_doi_pct,
        "empty_abstract_count": empty_abstract_count,
        "professors_by_country": by_country,
        "professors_by_grant_scope": by_scope,
        "total_active_grants": sum(grants_by_agency.values()),
        "active_grants_by_agency": grants_by_agency,
        "professors_with_active_grants": profs_with_grants,
        "mean_new_first_authors_24m": round(float(vel_row["avg_v"] or 0.0), 2),
        "max_new_first_authors_24m": int(vel_row["max_v"] or 0),
        "mean_us_grant_runway_months": round(float(runway_row["avg_r"] or 0.0), 2),
        "max_us_grant_runway_months": round(float(runway_row["max_r"] or 0.0), 2),
        "phase_1_gate_met": total_profs >= 3000 and total_papers >= 20000,
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> None:
    """CLI entrypoint for validating SQLite ETL integrity and generating data/etl_report.json."""
    parser = argparse.ArgumentParser(description="Validate LabPulse DB and export etl_report.json.")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--report", type=Path, default=DEFAULT_REPORT_PATH)
    args = parser.parse_args()
    print(json.dumps(validate_and_export_report(args.db, args.report), indent=2))


if __name__ == "__main__":
    main()
