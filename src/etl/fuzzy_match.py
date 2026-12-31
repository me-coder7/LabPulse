"""Normalized PI name and institution fuzzy matching for federal grant joins."""

from __future__ import annotations

from datetime import datetime
import re
from typing import Any

from rapidfuzz import fuzz

MATCH_THRESHOLD = 0.88

_INST_ALIASES = {
    "georgia tech research corporation": "georgia institute of technology",
    "leland stanford junior university": "stanford university",
    "university of michigan ann arbor": "university of michigan",
    "purdue university west lafayette": "purdue university",
    "university of washington seattle": "university of washington",
    "massachusetts inst of technology": "massachusetts institute of technology",
    "california inst of technology": "california institute of technology",
    "william marsh rice university": "rice university",
    "president and fellows of harvard college": "harvard university",
}


def normalize_institution(name: str) -> str:
    """Normalize university/awardee names for campus-safe fuzzy comparison."""
    s = re.sub(r"\s+", " ", re.sub(r"[,.\-\u2013\u2014/'\"]+", " ", (name or "").lower())).strip()
    if s in _INST_ALIASES:
        return _INST_ALIASES[s]
    for prefix in ("the board of trustees of ", "board of trustees of ", "the regents of ", "regents of ", "trustees of "):
        if s.startswith(prefix):
            s = s[len(prefix):]
    for pat, rep in [
        (r"\bin the city of new york\b", ""), (r"\bresearch foundation for\b", ""),
        (r"\bresearch corporation\b", ""), (r"\bat\b", " "), (r"\bthe\b", " "),
        (r"\buniv\b", "university"), (r"\binst\b", "institute"),
    ]:
        s = re.sub(pat, rep, s)
    s = re.sub(r"\s+", " ", s).strip()
    return _INST_ALIASES.get(s, s)


def normalize_person_name(name: str) -> str:
    """Normalize PI names (handle 'Last, First' and single-letter middle initials)."""
    raw = (name or "").strip()
    if "," in raw:
        last, first = [p.strip() for p in raw.split(",", 1)]
        raw = f"{first} {last}"
    cleaned = re.sub(r"[,.\-/'\"]+", " ", raw.lower()).split()
    tokens = [t for t in cleaned if len(t) > 1]
    return " ".join(tokens or cleaned)


def score_pi_institution_match(pi_a: str, pi_b: str, inst_a: str, inst_b: str) -> tuple[bool, float]:
    """Return (matched, min_confidence) requiring both PI and institution >= 0.88."""
    pi_score = fuzz.token_sort_ratio(normalize_person_name(pi_a), normalize_person_name(pi_b)) / 100.0
    inst_score = fuzz.token_sort_ratio(normalize_institution(inst_a), normalize_institution(inst_b)) / 100.0
    conf = round(min(pi_score, inst_score), 4)
    return (pi_score >= MATCH_THRESHOLD and inst_score >= MATCH_THRESHOLD), conf


def parse_iso_date(raw: str | None) -> str | None:
    """Parse YYYY-MM-DD or MM/DD/YYYY grant end dates into YYYY-MM-DD."""
    if not raw or not isinstance(raw, str):
        return None
    s = raw.strip()
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        return s[:10]
    try:
        return datetime.strptime(s[:10], "%m/%d/%Y").strftime("%Y-%m-%d")
    except ValueError:
        return None


def parse_usd(val: Any) -> float | None:
    """Parse dollar amount string/number to float."""
    if val is None or val == "":
        return None
    try:
        return float(str(val).replace("$", "").replace(",", "").strip())
    except ValueError:
        return None
