"""Fetch active NSF and NIH grants for US-affiliated PIs using fuzzy matching."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import json
import logging
from pathlib import Path
import threading
import time
from typing import Any

import requests

from src.db.schema import DEFAULT_DB_PATH, UPSERT_GRANT_SQL, get_connection, init_db
from src.etl.fuzzy_match import (
    MATCH_THRESHOLD,
    normalize_institution,
    normalize_person_name,
    parse_iso_date,
    parse_usd,
    score_pi_institution_match,
)

logger = logging.getLogger(__name__)
NSF_API_URL = "https://api.nsf.gov/services/v1/awards.json"
NIH_API_URL = "https://api.reporter.nih.gov/v2/projects/search"
NIH_BATCH_SIZE = 20
DEFAULT_WORKERS = 6
DEFAULT_CHECKPOINT_PATH = Path("data") / "raw" / "grants_checkpoint.json"
_NSF_FIELDS = "id,title,awardeeName,pdPIName,piFirstName,piLastName,fundsObligatedAmt,estimatedTotalAmt,expDate"
_NIH_FIELDS = ["ProjectNum", "ProjectTitle", "Organization", "PrincipalInvestigators", "AwardAmount", "ProjectEndDate"]


class GrantAPIClient:
    """Thread-safe HTTP client for NSF Awards and NIH RePORTER v2 APIs."""

    def __init__(self, timeout: float = 20.0, max_retries: int = 3) -> None:
        self.timeout, self.max_retries = timeout, max_retries
        self._local = threading.local()
        self._sessions: list[requests.Session] = []
        self._lock = threading.Lock()

    def _session(self) -> requests.Session:
        sess = getattr(self._local, "session", None)
        if sess is None:
            sess = requests.Session()
            sess.headers.update({"Accept": "application/json", "User-Agent": "LabPulse/1.0"})
            self._local.session = sess
            with self._lock:
                self._sessions.append(sess)
        return sess

    def _request(self, method: str, url: str, **kwargs: Any) -> dict[str, Any]:
        sess = self._session()
        for attempt in range(self.max_retries + 1):
            try:
                resp = sess.request(method, url, timeout=self.timeout, **kwargs)
            except (requests.Timeout, requests.ConnectionError):
                if attempt >= self.max_retries:
                    raise
                time.sleep(1.0 * (2**attempt))
                continue
            if resp.status_code == 429 or 500 <= resp.status_code < 600:
                if attempt >= self.max_retries:
                    resp.raise_for_status()
                time.sleep(1.5 * (2**attempt))
                continue
            resp.raise_for_status()
            return resp.json()
        return {}

    def fetch_nsf_awards(self, pi_name: str, exp_start_mmddyyyy: str) -> list[dict[str, Any]]:
        """Query active NSF awards for a PI name."""
        data = self._request("GET", NSF_API_URL, params={
            "pdPIName": pi_name, "expDateStart": exp_start_mmddyyyy, "printFields": _NSF_FIELDS, "rpp": 50,
        })
        return data.get("response", {}).get("award", []) or []

    def fetch_nih_projects(self, pi_names: list[dict[str, str]]) -> list[dict[str, Any]]:
        """Query active NIH RePORTER v2 projects for a batch of PIs."""
        results: list[dict[str, Any]] = []
        offset, limit = 0, 500
        while True:
            data = self._request("POST", NIH_API_URL, json={
                "criteria": {"pi_names": pi_names, "include_active_projects": True},
                "include_fields": _NIH_FIELDS, "offset": offset, "limit": limit,
            })
            batch = data.get("results", []) or []
            results.extend(batch)
            total = int(data.get("meta", {}).get("total", len(results)))
            offset += limit
            if not batch or offset >= total:
                break
        return results

    def close(self) -> None:
        """Close all thread-local HTTP sessions."""
        with self._lock:
            for sess in self._sessions:
                sess.close()
            self._sessions.clear()


def _match_nsf_for_prof(client: GrantAPIClient, prof: dict[str, str], today_iso: str, tomorrow_mdy: str) -> list[dict[str, Any]]:
    matched: list[dict[str, Any]] = []
    for aw in client.fetch_nsf_awards(prof["name"], tomorrow_mdy):
        grant_id = str(aw.get("id") or "").strip()
        end_date = parse_iso_date(aw.get("expDate"))
        if not grant_id or not end_date or end_date <= today_iso:
            continue
        cand_pi = (aw.get("pdPIName") or f"{aw.get('piFirstName', '')} {aw.get('piLastName', '')}").strip()
        cand_inst = (aw.get("awardeeName") or "").strip()
        ok, conf = score_pi_institution_match(prof["name"], cand_pi, prof["institution"], cand_inst)
        if not ok:
            continue
        amount = parse_usd(aw.get("fundsObligatedAmt")) or parse_usd(aw.get("estimatedTotalAmt"))
        matched.append({
            "grant_id": grant_id, "professor_id": prof["professor_id"], "agency": "NSF",
            "title": (aw.get("title") or "NSF Award").strip(), "award_amount_usd": amount,
            "end_date": end_date, "match_confidence": conf,
        })
    return matched


def _match_nih_for_batch(client: GrantAPIClient, batch: list[dict[str, str]], today_iso: str) -> list[dict[str, Any]]:
    pi_criteria = []
    for prof in batch:
        parts = normalize_person_name(prof["name"]).split()
        if len(parts) >= 2:
            pi_criteria.append({"first_name": parts[0], "last_name": parts[-1]})
    if not pi_criteria:
        return []
    matched: list[dict[str, Any]] = []
    for proj in client.fetch_nih_projects(pi_criteria):
        grant_id = str(proj.get("project_num") or "").strip()
        end_date = parse_iso_date(proj.get("project_end_date"))
        if not grant_id or not end_date or end_date <= today_iso:
            continue
        org_name = (proj.get("organization") or {}).get("org_name") or ""
        pis = sorted(proj.get("principal_investigators") or [], key=lambda x: not bool(x.get("is_contact_pi")))
        pi_names = [p.get("full_name") or f"{p.get('first_name', '')} {p.get('last_name', '')}" for p in pis]
        for prof in batch:
            ok, conf = max((score_pi_institution_match(prof["name"], cand, prof["institution"], org_name) for cand in pi_names), default=(False, 0.0))
            if ok:
                matched.append({
                    "grant_id": grant_id, "professor_id": prof["professor_id"], "agency": "NIH",
                    "title": (proj.get("project_title") or "NIH Project").strip(),
                    "award_amount_usd": parse_usd(proj.get("award_amount")),
                    "end_date": end_date, "match_confidence": conf,
                })
                break
    return matched


def run_grant_etl(
    db_path: Path = DEFAULT_DB_PATH, checkpoint_path: Path = DEFAULT_CHECKPOINT_PATH,
    limit_profs: int | None = None, workers: int = DEFAULT_WORKERS,
    reset_checkpoint: bool = False, client: GrantAPIClient | None = None,
) -> dict[str, int]:
    """Fetch active NSF & NIH grants for US_FEDERAL_CHECKED PIs and update runway."""
    init_db(db_path)
    today_dt = datetime.now(timezone.utc).date()
    today_iso = today_dt.strftime("%Y-%m-%d")
    tomorrow_mdy = (today_dt + timedelta(days=1)).strftime("%m/%d/%Y")

    conn = get_connection(db_path)
    try:
        us_profs = [
            dict(r) for r in conn.execute(
                "SELECT professor_id, name, institution FROM professors WHERE grant_coverage_scope = 'US_FEDERAL_CHECKED' ORDER BY professor_id;"
            ).fetchall()
        ][:limit_profs]
    finally:
        conn.close()

    done_ids: set[str] = set()
    if not reset_checkpoint and checkpoint_path.is_file():
        done_ids = set(json.loads(checkpoint_path.read_text(encoding="utf-8")).get("completed_ids", []))
    pending = [p for p in us_profs if p["professor_id"] not in done_ids]

    active_client = client or GrantAPIClient()
    stats = {"us_profs_total": len(us_profs), "us_profs_processed": 0, "skipped_checkpoint": len(us_profs) - len(pending), "nsf_grants_upserted": 0, "nih_grants_upserted": 0}
    conn = get_connection(db_path)
    try:
        for idx in range(0, len(pending), NIH_BATCH_SIZE):
            batch = pending[idx : idx + NIH_BATCH_SIZE]
            if workers > 1 and len(batch) > 1:
                with ThreadPoolExecutor(max_workers=min(workers, len(batch))) as pool:
                    nsf_lists = list(pool.map(lambda p: _match_nsf_for_prof(active_client, p, today_iso, tomorrow_mdy), batch))
            else:
                nsf_lists = [_match_nsf_for_prof(active_client, p, today_iso, tomorrow_mdy) for p in batch]
            nsf_rows = [g for sub in nsf_lists for g in sub]
            nih_rows = _match_nih_for_batch(active_client, batch, today_iso)
            with conn:
                conn.executemany(UPSERT_GRANT_SQL, nsf_rows + nih_rows)
            stats["nsf_grants_upserted"] += len(nsf_rows)
            stats["nih_grants_upserted"] += len(nih_rows)
            stats["us_profs_processed"] += len(batch)
            done_ids.update(p["professor_id"] for p in batch)
            checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
            checkpoint_path.write_text(json.dumps({"completed_ids": sorted(done_ids)}, indent=2), encoding="utf-8")

        with conn:
            conn.execute("DELETE FROM grants WHERE end_date <= ?;", (today_iso,))
        grant_rows = conn.execute("SELECT professor_id, end_date FROM grants WHERE end_date > ?;", (today_iso,)).fetchall()
        max_runway: dict[str, float] = {}
        for g in grant_rows:
            months = round((date.fromisoformat(g["end_date"]) - today_dt).days / 30.4375, 2)
            pid = g["professor_id"]
            if months > max_runway.get(pid, 0.0):
                max_runway[pid] = months
        with conn:
            conn.executemany(
                "UPDATE professors SET active_grant_runway_months = ? WHERE professor_id = ?;",
                [(max_runway.get(p["professor_id"], 0.0), p["professor_id"]) for p in us_profs],
            )
    finally:
        conn.close()
        if client is None:
            active_client.close()
    return stats


def main() -> None:
    """CLI entrypoint for NSF and NIH active grant matching."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    p = argparse.ArgumentParser(description="Match active NSF & NIH grants for US faculty.")
    p.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    p.add_argument("--checkpoint", type=Path, default=DEFAULT_CHECKPOINT_PATH)
    p.add_argument("--limit-profs", type=int, default=None)
    p.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    p.add_argument("--reset-checkpoint", action="store_true")
    a = p.parse_args()
    print(json.dumps(run_grant_etl(a.db, a.checkpoint, a.limit_profs, a.workers, a.reset_checkpoint), indent=2))


if __name__ == "__main__":
    main()
