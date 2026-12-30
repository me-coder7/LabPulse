"""Fetch CS/AI faculty and 36-month works from OpenAlex into SQLite."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import logging
from pathlib import Path
import sqlite3
import threading
from typing import Any

from src.db.schema import DEFAULT_DB_PATH, UPSERT_PAPER_SQL, get_connection, init_db, upsert_professor
from src.etl.openalex_client import OpenAlexClient, reconstruct_abstract

logger = logging.getLogger(__name__)
CS_FIELD_ID, DEFAULT_MAX_PROFS_PER_UNI, MAX_PAPERS_PER_PROF = "17", 100, 15
MIN_RECENT_WORKS, LOOKBACK_DAYS, MAX_AUTHOR_PAGES = 2, 365 * 3, 10
DEFAULT_WORKERS, WORK_BATCH_SIZE = 4, 10
DEFAULT_SEED_PATH = Path("data") / "seed_universities.json"
DEFAULT_CHECKPOINT_PATH = Path("data") / "raw" / "openalex_checkpoint.json"
DEFAULT_AUTHORSHIPS_PATH = Path("data") / "raw" / "works_authorships.jsonl"
_AUTHOR_SELECT = "id,display_name,topics,last_known_institutions,counts_by_year"
_WORK_SELECT = "id,doi,title,display_name,publication_year,publication_date,abstract_inverted_index,authorships"


def _short_id(uri: str | None) -> str:
    return uri.rstrip("/").rsplit("/", 1)[-1] if uri else ""


def _is_valid_doi_url(doi: str | None) -> bool:
    return isinstance(doi, str) and doi.strip().lower().startswith(("https://doi.org/", "http://doi.org/"))


def _is_eligible_author(author: dict[str, Any], target_inst_id: str, cutoff_year: int) -> bool:
    topics = author.get("topics") or []
    if not topics or _short_id(topics[0].get("field", {}).get("id")) != CS_FIELD_ID:
        return False
    recent = sum(
        int(c.get("works_count", 0)) for c in (author.get("counts_by_year") or [])
        if isinstance(c.get("year"), int) and c["year"] >= cutoff_year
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
    payload = client.get("institutions", params={"search": name, "filter": f"country_code:{country_code}", "per-page": 5})
    candidates = [i for i in payload.get("results", []) if (i.get("country_code") or "").upper() == country_code.upper()]
    if not candidates:
        return None
    nl = name.strip().lower()
    chosen = next(
        (i for i in candidates if (i.get("display_name") or "").strip().lower() == nl),
        next((i for i in candidates if i.get("type") == "education"), candidates[0]),
    )
    return {"id": _short_id(chosen["id"]), "name": chosen["display_name"], "country_code": country_code}


def _extract_work(work: dict[str, Any], skips: dict[str, int]) -> dict[str, Any] | None:
    doi = (work.get("doi") or "").strip()
    if not _is_valid_doi_url(doi):
        skips["skipped_missing_doi"] += 1
        return None
    abstract = reconstruct_abstract(work.get("abstract_inverted_index"))
    if not abstract:
        skips["skipped_missing_abstract"] += 1
        return None
    title = (work.get("title") or work.get("display_name") or "").strip()
    pub_year, paper_id = work.get("publication_year"), _short_id(work.get("id"))
    if not paper_id or not title or not isinstance(pub_year, int):
        skips["skipped_incomplete_work"] += 1
        return None
    auths = [{"author_id": _short_id(a.get("author", {}).get("id")), "name": (a.get("author", {}).get("display_name") or "").strip()} for a in (work.get("authorships") or [])]
    return {
        "paper_id": paper_id, "doi_url": doi, "title": title, "abstract": abstract, "pub_year": pub_year,
        "publication_date": work.get("publication_date") or "", "authorships": auths,
        "author_ids": {a["author_id"] for a in auths if a["author_id"]}, "last_id": auths[-1]["author_id"] if auths else "",
    }


def _fetch_works_batch(
    client: OpenAlexClient, author_ids: list[str], cutoff_date: str, stats: dict[str, int], lock: threading.Lock
) -> dict[str, tuple[list[dict[str, Any]], list[dict[str, Any]]]]:
    per_page = 25 if len(author_ids) == 1 else 200
    results = client.get("works", params={
        "filter": f"author.id:{'|'.join(author_ids)},from_publication_date:{cutoff_date},has_doi:true,has_abstract:true",
        "sort": "publication_date:desc", "select": _WORK_SELECT, "per-page": per_page,
    }).get("results", [])
    skips = {"skipped_missing_doi": 0, "skipped_missing_abstract": 0, "skipped_incomplete_work": 0}
    grouped: dict[str, tuple[list[dict[str, Any]], list[dict[str, Any]]]] = {aid: ([], []) for aid in author_ids}
    for work in results:
        p = _extract_work(work, skips)
        if p is None:
            continue
        for aid in p["author_ids"]:
            if aid not in grouped or len(grouped[aid][0]) >= MAX_PAPERS_PER_PROF:
                continue
            grouped[aid][0].append({
                "paper_id": p["paper_id"], "professor_id": aid, "doi_url": p["doi_url"], "title": p["title"],
                "abstract": p["abstract"], "pub_year": p["pub_year"],
                "is_pi_last_author": 1 if p["last_id"] == aid else 0, "embedding_row_idx": None,
            })
            grouped[aid][1].append({"paper_id": p["paper_id"], "pub_year": p["pub_year"], "publication_date": p["publication_date"], "authorships": p["authorships"]})
    with lock:
        for k, v in skips.items():
            stats[k] += v
    if len(author_ids) > 1 and len(results) >= per_page:
        for aid in author_ids:
            if len(grouped[aid][0]) < MIN_RECENT_WORKS:
                grouped[aid] = _fetch_works_batch(client, [aid], cutoff_date, stats, lock)[aid]
    return grouped


def _ingest_university(
    conn: sqlite3.Connection, client: OpenAlexClient, uni: dict[str, str], cutoff_date: str,
    cutoff_year: int, max_profs: int, workers: int, authorships_path: Path | None, stats: dict[str, int],
) -> tuple[str, int] | None:
    resolved = resolve_institution(client, uni["name"], uni["country_code"])
    if not resolved:
        logger.warning("Could not resolve OpenAlex institution: %s (%s)", uni["name"], uni["country_code"])
        return None
    inst_id, stats_lock = resolved["id"], threading.Lock()
    scope = "US_FEDERAL_CHECKED" if uni["country_code"] == "US" else "OUT_OF_SCOPE"
    uni_profs, page = 0, 1
    while uni_profs < max_profs and page <= MAX_AUTHOR_PAGES:
        resp = client.get("authors", params={
            "filter": f"last_known_institutions.id:{inst_id},topics.field.id:{CS_FIELD_ID}",
            "sort": "cited_by_count:desc", "select": _AUTHOR_SELECT, "per-page": 50, "page": page,
        })
        candidates = resp.get("results", [])
        if not candidates:
            break
        eligible = [a for a in candidates if _short_id(a.get("id")) and _is_eligible_author(a, inst_id, cutoff_year)][: (max_profs - uni_profs) + 5]
        if eligible:
            batches = [[_short_id(a["id"]) for a in eligible[i : i + WORK_BATCH_SIZE]] for i in range(0, len(eligible), WORK_BATCH_SIZE)]
            with ThreadPoolExecutor(max_workers=max(1, min(workers, len(batches)))) as pool:
                batch_maps = list(pool.map(lambda b: _fetch_works_batch(client, b, cutoff_date, stats, stats_lock), batches)) if (workers > 1 and len(batches) > 1) else [_fetch_works_batch(client, b, cutoff_date, stats, stats_lock) for b in batches]
            works_by_prof = {aid: val for m in batch_maps for aid, val in m.items()}
            page_auth_lines: list[str] = []
            for author in eligible:
                if uni_profs >= max_profs:
                    break
                prof_id = _short_id(author["id"])
                papers, auth_records = works_by_prof.get(prof_id, ([], []))
                if len(papers) < MIN_RECENT_WORKS:
                    stats["skipped_insufficient_works"] += 1
                    continue
                with conn:
                    upsert_professor(conn, {
                        "professor_id": prof_id, "name": (author.get("display_name") or "").strip(),
                        "institution": resolved["name"], "country_code": uni["country_code"],
                        "openalex_url": f"https://openalex.org/{prof_id}", "new_first_authors_24m": 0,
                        "grant_coverage_scope": scope, "active_grant_runway_months": None,
                        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    })
                    conn.executemany(UPSERT_PAPER_SQL, papers)
                page_auth_lines.extend(json.dumps(rec) for rec in auth_records)
                uni_profs += 1
                stats["professors_upserted"] += 1
                stats["papers_upserted"] += len(papers)
            if authorships_path is not None and page_auth_lines:
                authorships_path.parent.mkdir(parents=True, exist_ok=True)
                with authorships_path.open("a", encoding="utf-8") as fh:
                    fh.write("\n".join(page_auth_lines) + "\n")
        if len(candidates) < 50:
            break
        page += 1
    logger.info("Completed %s (%s): %d professors", resolved["name"], inst_id, uni_profs)
    return inst_id, uni_profs


def run_etl(
    seed_path: Path = DEFAULT_SEED_PATH, db_path: Path = DEFAULT_DB_PATH,
    checkpoint_path: Path = DEFAULT_CHECKPOINT_PATH, limit_unis: int | None = None,
    max_profs_per_uni: int = DEFAULT_MAX_PROFS_PER_UNI, reset_checkpoint: bool = False,
    workers: int = DEFAULT_WORKERS, authorships_path: Path | None = DEFAULT_AUTHORSHIPS_PATH,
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
            outcome = _ingest_university(conn, active_client, uni, cutoff_date, cutoff_year, max_profs_per_uni, workers, authorships_path, stats)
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
    for flag, dflt in [("--seed", DEFAULT_SEED_PATH), ("--db", DEFAULT_DB_PATH), ("--checkpoint", DEFAULT_CHECKPOINT_PATH)]:
        p.add_argument(flag, type=Path, default=dflt)
    p.add_argument("--limit-unis", type=int, default=None)
    p.add_argument("--max-profs-per-uni", type=int, default=DEFAULT_MAX_PROFS_PER_UNI)
    p.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    p.add_argument("--reset-checkpoint", action="store_true")
    a = p.parse_args()
    print(json.dumps(run_etl(a.seed, a.db, a.checkpoint, a.limit_unis, a.max_profs_per_uni, a.reset_checkpoint, a.workers), indent=2))


if __name__ == "__main__":
    main()
