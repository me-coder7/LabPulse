"""Compute 24-month new first-author velocity and flag authorship edge cases."""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import json
import logging
from pathlib import Path
import statistics
from typing import Any

from src.db.schema import DEFAULT_DB_PATH, get_connection
from src.etl.openalex_client import OpenAlexClient, OpenAlexRateLimitError

logger = logging.getLogger(__name__)
DEFAULT_AUTHORSHIPS_PATH = Path("data") / "raw" / "works_authorships.jsonl"
DEFAULT_FLAGS_PATH = Path("data") / "raw" / "velocity_flags.json"
VELOCITY_LOOKBACK_DAYS = 730
BATCH_SIZE = 50


def _short_id(uri: str | None) -> str:
    return uri.rstrip("/").rsplit("/", 1)[-1] if uri else ""


def _extract_surname(name: str) -> str:
    parts = [p.strip(".,") for p in name.strip().split() if p.strip(".,")]
    return parts[-1].lower() if parts else ""


def is_alphabetical_authorship(authorships: list[dict[str, str]]) -> bool:
    """Return True when >= 3 authors are ordered alphabetically by surname."""
    if len(authorships) < 3:
        return False
    surnames = [_extract_surname(a.get("name", "")) for a in authorships]
    if any(not s for s in surnames) or len(set(surnames)) < 2:
        return False
    return surnames == sorted(surnames)


def _load_authorships_cache(path: Path) -> dict[str, dict[str, Any]]:
    cache: dict[str, dict[str, Any]] = {}
    if not path.is_file():
        return cache
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        rec = json.loads(line)
        if rec.get("paper_id"):
            cache[rec["paper_id"]] = rec
    return cache


def _backfill_missing_authorships(
    missing_ids: list[str], cache: dict[str, dict[str, Any]], cache_path: Path, client: OpenAlexClient
) -> int:
    if not missing_ids:
        return 0
    fetched_records: list[dict[str, Any]] = []
    for idx in range(0, len(missing_ids), BATCH_SIZE):
        batch = missing_ids[idx : idx + BATCH_SIZE]
        resp = client.get("works", params={
            "filter": f"ids.openalex:{'|'.join(batch)}",
            "select": "id,publication_date,publication_year,authorships",
            "per-page": BATCH_SIZE,
        })
        for work in resp.get("results", []):
            paper_id = _short_id(work.get("id"))
            if not paper_id:
                continue
            rec = {
                "paper_id": paper_id,
                "pub_year": work.get("publication_year") or 0,
                "publication_date": work.get("publication_date") or "",
                "authorships": [
                    {
                        "author_id": _short_id(a.get("author", {}).get("id")),
                        "name": (a.get("author", {}).get("display_name") or "").strip(),
                    }
                    for a in (work.get("authorships") or [])
                ],
            }
            cache[paper_id] = rec
            fetched_records.append(rec)
    if fetched_records:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        with cache_path.open("a", encoding="utf-8") as fh:
            fh.write("\n".join(json.dumps(r) for r in fetched_records) + "\n")
    return len(fetched_records)


def compute_velocity(
    db_path: Path = DEFAULT_DB_PATH,
    authorships_path: Path = DEFAULT_AUTHORSHIPS_PATH,
    flags_path: Path = DEFAULT_FLAGS_PATH,
    backfill: bool = True,
    client: OpenAlexClient | None = None,
) -> dict[str, Any]:
    """Compute new_first_authors_24m per professor and flag authorship edge cases."""
    cutoff_dt = datetime.now(timezone.utc) - timedelta(days=VELOCITY_LOOKBACK_DAYS)
    cutoff_24m, cutoff_year = cutoff_dt.strftime("%Y-%m-%d"), cutoff_dt.year

    conn = get_connection(db_path)
    try:
        profs = {
            row["professor_id"]: {"name": row["name"], "institution": row["institution"]}
            for row in conn.execute("SELECT professor_id, name, institution FROM professors;").fetchall()
        }
        paper_rows = conn.execute(
            "SELECT paper_id, professor_id, pub_year FROM papers;"
        ).fetchall()
    finally:
        conn.close()

    cache = _load_authorships_cache(authorships_path)
    db_paper_ids = {row["paper_id"] for row in paper_rows}
    missing_ids = sorted({row["paper_id"] for row in paper_rows if row["pub_year"] >= cutoff_year and row["paper_id"] not in cache})

    backfilled = 0
    if missing_ids and backfill:
        active_client = client or OpenAlexClient()
        try:
            backfilled = _backfill_missing_authorships(missing_ids, cache, authorships_path, active_client)
        except OpenAlexRateLimitError as exc:
            logger.warning("Skipping remaining API backfill due to OpenAlex daily limit: %s", exc)
        finally:
            if client is None:
                active_client.close()

    unique_first_authors: dict[str, set[str]] = defaultdict(set)
    alpha_stats: dict[str, dict[str, int]] = defaultdict(lambda: {"multi3": 0, "alpha": 0})
    single_author_skipped = 0
    alpha_papers = 0
    checked_24m = 0

    for paper_id in db_paper_ids:
        rec = cache.get(paper_id)
        if not rec:
            continue
        pub_date = rec.get("publication_date") or ""
        if pub_date:
            if pub_date < cutoff_24m:
                continue
        elif int(rec.get("pub_year") or 0) <= cutoff_year:
            continue
        checked_24m += 1

        authorships = rec.get("authorships") or []
        if len(authorships) == 0:
            continue
        if len(authorships) == 1:
            if authorships[0].get("author_id") in profs:
                single_author_skipped += 1
            continue

        first_id = authorships[0].get("author_id") or ""
        last_id = authorships[-1].get("author_id") or ""
        if last_id not in profs:
            continue

        if len(authorships) >= 3:
            alpha_stats[last_id]["multi3"] += 1
            if is_alphabetical_authorship(authorships):
                alpha_stats[last_id]["alpha"] += 1
                alpha_papers += 1

        if first_id and first_id != last_id:
            unique_first_authors[last_id].add(first_id)

    flagged_alpha = [
        {
            "professor_id": pid, "name": profs[pid]["name"],
            "institution": profs[pid]["institution"],
            "multi_3plus_papers_24m": st["multi3"], "alphabetical_papers_24m": st["alpha"],
        }
        for pid, st in alpha_stats.items()
        if (st["multi3"] >= 2 and st["alpha"] == st["multi3"])
        or (st["multi3"] >= 3 and st["alpha"] / st["multi3"] >= 0.8)
    ]

    updates = [(len(unique_first_authors.get(pid, set())), pid) for pid in profs]
    conn = get_connection(db_path)
    try:
        with conn:
            conn.executemany("UPDATE professors SET new_first_authors_24m = ? WHERE professor_id = ?;", updates)
    finally:
        conn.close()

    velocities = [cnt for cnt, _ in updates]
    top_5 = sorted(
        (
            {"professor_id": pid, "name": profs[pid]["name"], "institution": profs[pid]["institution"], "new_first_authors_24m": cnt}
            for cnt, pid in updates
        ),
        key=lambda x: x["new_first_authors_24m"],
        reverse=True,
    )[:5]

    flags_payload = {
        "cutoff_24m": cutoff_24m,
        "single_author_papers_skipped": single_author_skipped,
        "alphabetical_papers_detected": alpha_papers,
        "alphabetical_order_flagged_profs": flagged_alpha,
    }
    flags_path.parent.mkdir(parents=True, exist_ok=True)
    flags_path.write_text(json.dumps(flags_payload, indent=2), encoding="utf-8")

    return {
        "professors_updated": len(updates),
        "papers_checked_24m": checked_24m,
        "backfilled_from_api": backfilled,
        "single_author_papers_skipped": single_author_skipped,
        "alphabetical_papers_detected": alpha_papers,
        "alphabetical_order_flagged_profs": len(flagged_alpha),
        "nonzero_velocity_profs": sum(1 for v in velocities if v > 0),
        "max_velocity": max(velocities, default=0),
        "mean_velocity": round(statistics.mean(velocities), 2) if velocities else 0.0,
        "top_5_professors": top_5,
    }


def main() -> None:
    """CLI entrypoint for computing 24-month new first-author velocity."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    parser = argparse.ArgumentParser(description="Compute new_first_authors_24m velocity per professor.")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--authorships", type=Path, default=DEFAULT_AUTHORSHIPS_PATH)
    parser.add_argument("--flags", type=Path, default=DEFAULT_FLAGS_PATH)
    parser.add_argument("--no-backfill", action="store_true")
    args = parser.parse_args()
    print(json.dumps(compute_velocity(args.db, args.authorships, args.flags, backfill=not args.no_backfill), indent=2))


if __name__ == "__main__":
    main()
