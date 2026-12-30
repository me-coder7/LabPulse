"""Fetch CS/AI faculty and 36-month works from OpenAlex into SQLite."""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
import logging
from pathlib import Path
import sqlite3
from typing import Any

from src.db.schema import DEFAULT_DB_PATH, get_connection, init_db
from src.etl.openalex_client import OpenAlexClient, reconstruct_abstract

logger = logging.getLogger(__name__)

CS_FIELD_ID = "17"
DEFAULT_SEED_PATH = Path("data") / "seed_universities.json"
DEFAULT_CHECKPOINT_PATH = Path("data") / "raw" / "openalex_checkpoint.json"
DEFAULT_MAX_PROFS_PER_UNI = 100
MAX_PAPERS_PER_PROF = 15
MIN_RECENT_WORKS = 2
LOOKBACK_DAYS = 365 * 3
MAX_AUTHOR_PAGES = 10

_UPSERT_PROF_SQL = (
    "INSERT INTO professors (professor_id, name, institution, country_code, openalex_url, "
    "new_first_authors_24m, grant_coverage_scope, active_grant_runway_months, updated_at) "
    "VALUES (:professor_id, :name, :institution, :country_code, :openalex_url, "
    ":new_first_authors_24m, :grant_coverage_scope, :active_grant_runway_months, :updated_at) "
    "ON CONFLICT(professor_id) DO UPDATE SET name=excluded.name, institution=excluded.institution, "
    "country_code=excluded.country_code, openalex_url=excluded.openalex_url, "
    "grant_coverage_scope=excluded.grant_coverage_scope, updated_at=excluded.updated_at;"
)
_UPSERT_PAPER_SQL = (
    "INSERT INTO papers (paper_id, professor_id, doi_url, title, abstract, pub_year, "
    "is_pi_last_author, embedding_row_idx) VALUES (:paper_id, :professor_id, :doi_url, :title, "
    ":abstract, :pub_year, :is_pi_last_author, :embedding_row_idx) "
    "ON CONFLICT(paper_id) DO UPDATE SET professor_id=excluded.professor_id, doi_url=excluded.doi_url, "
    "title=excluded.title, abstract=excluded.abstract, pub_year=excluded.pub_year, "
    "is_pi_last_author=excluded.is_pi_last_author, "
    "embedding_row_idx=COALESCE(excluded.embedding_row_idx, papers.embedding_row_idx);"
)


def _short_id(uri: str | None) -> str:
    return uri.rstrip("/").rsplit("/", 1)[-1] if uri else ""


def _is_valid_doi_url(doi: str | None) -> bool:
    return isinstance(doi, str) and doi.strip().lower().startswith(("https://doi.org/", "http://doi.org/"))


def _is_eligible_author(author: dict[str, Any], target_inst_id: str, cutoff_year: int) -> bool:
    topics = author.get("topics") or []
    if not topics or _short_id(topics[0].get("field", {}).get("id")) != CS_FIELD_ID:
        return False
    recent = sum(
        int(item.get("works_count", 0))
        for item in (author.get("counts_by_year") or [])
        if isinstance(item.get("year"), int) and item["year"] >= cutoff_year
    )
    if recent < MIN_RECENT_WORKS:
        return False
    target_url = f"https://openalex.org/{target_inst_id}"
    for inst in author.get("last_known_institutions") or []:
        inst_id, lineage = _short_id(inst.get("id")), inst.get("lineage") or []
        if inst_id == target_inst_id or target_url in lineage or inst_id in lineage:
            return True
        if inst.get("type") == "education":
            return False
    return False


def resolve_institution(client: OpenAlexClient, name: str, country_code: str) -> dict[str, str] | None:
    """Resolve a university name and country_code to its OpenAlex Institution ID."""
    payload = client.get(
        "institutions", params={"search": name, "filter": f"country_code:{country_code}", "per-page": 5}
    )
    candidates = [
        inst for inst in payload.get("results", [])
        if (inst.get("country_code") or "").upper() == country_code.upper()
    ]
    if not candidates:
        return None
    name_lower = name.strip().lower()
    chosen = next(
        (i for i in candidates if (i.get("display_name") or "").strip().lower() == name_lower),
        next((i for i in candidates if i.get("type") == "education"), candidates[0]),
    )
    return {"id": _short_id(chosen["id"]), "name": chosen["display_name"], "country_code": country_code}


def upsert_professor(conn: sqlite3.Connection, row: dict[str, Any]) -> None:
    """Insert or update a professor row without triggering cascade deletes."""
    conn.execute(_UPSERT_PROF_SQL, row)


def upsert_paper(conn: sqlite3.Connection, row: dict[str, Any]) -> None:
    """Insert or update a paper row while preserving any computed embedding_row_idx."""
    conn.execute(_UPSERT_PAPER_SQL, row)


def _fetch_valid_papers(client: OpenAlexClient, professor_id: str, cutoff_date: str, stats: dict[str, int]) -> list[dict[str, Any]]:
    payload = client.get("works", params={
        "filter": f"author.id:{professor_id},from_publication_date:{cutoff_date},has_doi:true,has_abstract:true",
        "sort": "publication_date:desc", "per-page": 25,
    })
    papers: list[dict[str, Any]] = []
    for work in payload.get("results", []):
        if len(papers) >= MAX_PAPERS_PER_PROF:
            break
        doi = (work.get("doi") or "").strip()
        if not _is_valid_doi_url(doi):
            stats["skipped_missing_doi"] += 1
            continue
        abstract = reconstruct_abstract(work.get("abstract_inverted_index"))
        if not abstract:
            stats["skipped_missing_abstract"] += 1
            continue
        title = (work.get("title") or work.get("display_name") or "").strip()
        pub_year, paper_id = work.get("publication_year"), _short_id(work.get("id"))
        if not paper_id or not title or not isinstance(pub_year, int):
            stats["skipped_incomplete_work"] += 1
            continue
        authorships = work.get("authorships") or []
        last_id = _short_id(authorships[-1].get("author", {}).get("id")) if authorships else ""
        papers.append({
            "paper_id": paper_id, "professor_id": professor_id, "doi_url": doi, "title": title,
            "abstract": abstract, "pub_year": pub_year,
            "is_pi_last_author": 1 if last_id == professor_id else 0, "embedding_row_idx": None,
        })
    return papers


def _ingest_university(
    conn: sqlite3.Connection, client: OpenAlexClient, uni: dict[str, str],
    cutoff_date: str, cutoff_year: int, max_profs: int, stats: dict[str, int],
) -> tuple[str, int] | None:
    resolved = resolve_institution(client, uni["name"], uni["country_code"])
    if not resolved:
        logger.warning("Could not resolve OpenAlex institution: %s (%s)", uni["name"], uni["country_code"])
        return None
    inst_id = resolved["id"]
    scope = "US_FEDERAL_CHECKED" if uni["country_code"] == "US" else "OUT_OF_SCOPE"
    uni_profs, page = 0, 1
    while uni_profs < max_profs and page <= MAX_AUTHOR_PAGES:
        resp = client.get("authors", params={
            "filter": f"last_known_institutions.id:{inst_id},topics.field.id:{CS_FIELD_ID}",
            "sort": "cited_by_count:desc", "per-page": 50, "page": page,
        })
        candidates = resp.get("results", [])
        if not candidates:
            break
        for author in candidates:
            if uni_profs >= max_profs:
                break
            prof_id = _short_id(author.get("id"))
            if not prof_id or not _is_eligible_author(author, inst_id, cutoff_year):
                continue
            papers = _fetch_valid_papers(client, prof_id, cutoff_date, stats)
            if len(papers) < MIN_RECENT_WORKS:
                stats["skipped_insufficient_works"] += 1
                continue
            prof_row = {
                "professor_id": prof_id, "name": (author.get("display_name") or "").strip(),
                "institution": resolved["name"], "country_code": uni["country_code"],
                "openalex_url": f"https://openalex.org/{prof_id}", "new_first_authors_24m": 0,
                "grant_coverage_scope": scope, "active_grant_runway_months": None,
                "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
            with conn:
                upsert_professor(conn, prof_row)
                conn.executemany(_UPSERT_PAPER_SQL, papers)
            uni_profs += 1
            stats["professors_upserted"] += 1
            stats["papers_upserted"] += len(papers)
        if len(candidates) < 50:
            break
        page += 1
    logger.info("Completed %s (%s): %d professors", resolved["name"], inst_id, uni_profs)
    return inst_id, uni_profs


def run_etl(
    seed_path: Path = DEFAULT_SEED_PATH, db_path: Path = DEFAULT_DB_PATH,
    checkpoint_path: Path = DEFAULT_CHECKPOINT_PATH, limit_unis: int | None = None,
    max_profs_per_uni: int = DEFAULT_MAX_PROFS_PER_UNI, reset_checkpoint: bool = False,
    client: OpenAlexClient | None = None,
) -> dict[str, int]:
    """Run OpenAlex university, faculty, and 36-month works ingestion."""
    init_db(db_path)
    universities: list[dict[str, str]] = json.loads(seed_path.read_text(encoding="utf-8"))[:limit_unis]
    checkpoint = json.loads(checkpoint_path.read_text(encoding="utf-8")) if (not reset_checkpoint and checkpoint_path.is_file()) else {"completed": {}}
    cutoff_dt = datetime.now(timezone.utc) - timedelta(days=LOOKBACK_DAYS)
    cutoff_date, cutoff_year = cutoff_dt.strftime("%Y-%m-%d"), cutoff_dt.year
    stats = dict.fromkeys((
        "universities_processed", "universities_skipped_checkpoint", "professors_upserted",
        "papers_upserted", "skipped_missing_doi", "skipped_missing_abstract",
        "skipped_incomplete_work", "skipped_insufficient_works",
    ), 0)
    active_client = client or OpenAlexClient()
    conn = get_connection(db_path)
    try:
        for uni in universities:
            uni_key = f"{uni['name']}|{uni['country_code']}"
            done = checkpoint["completed"].get(uni_key)
            if done and done.get("max_profs_per_uni", 0) >= max_profs_per_uni:
                stats["universities_skipped_checkpoint"] += 1
                continue
            outcome = _ingest_university(conn, active_client, uni, cutoff_date, cutoff_year, max_profs_per_uni, stats)
            if outcome is None:
                continue
            inst_id, uni_profs = outcome
            stats["universities_processed"] += 1
            checkpoint["completed"][uni_key] = {"openalex_id": inst_id, "max_profs_per_uni": max_profs_per_uni, "professors_upserted": uni_profs}
            checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
            checkpoint_path.write_text(json.dumps(checkpoint, indent=2), encoding="utf-8")
    finally:
        conn.close()
        if client is None:
            active_client.close()
    return stats


def main() -> None:
    """CLI entrypoint for OpenAlex faculty and works ETL."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    p = argparse.ArgumentParser(description="Fetch CS/AI faculty and 36-month works from OpenAlex.")
    for flag, kw in [
        ("--seed", dict(type=Path, default=DEFAULT_SEED_PATH)),
        ("--db", dict(type=Path, default=DEFAULT_DB_PATH)),
        ("--checkpoint", dict(type=Path, default=DEFAULT_CHECKPOINT_PATH)),
        ("--limit-unis", dict(type=int, default=None)),
        ("--max-profs-per-uni", dict(type=int, default=DEFAULT_MAX_PROFS_PER_UNI)),
        ("--reset-checkpoint", dict(action="store_true")),
    ]:
        p.add_argument(flag, **kw)
    a = p.parse_args()
    print(json.dumps(run_etl(a.seed, a.db, a.checkpoint, a.limit_unis, a.max_profs_per_uni, a.reset_checkpoint), indent=2))


if __name__ == "__main__":
    main()
