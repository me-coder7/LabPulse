"""Transparent linear scoring with log-scaling and non-US weight re-normalization."""

from __future__ import annotations

import math
from typing import Any

US_WEIGHTS: dict[str, float] = {"rrf": 0.55, "grant": 0.25, "velocity": 0.20}
NON_US_WEIGHTS: dict[str, float] = {"rrf": 0.73, "grant": 0.00, "velocity": 0.27}


def country_to_region(country_code: str) -> str:
    """Map ISO-2 country code to LabPulse region enum (US, IN, EU)."""
    code = (country_code or "").strip().upper()
    if code == "US":
        return "US"
    if code == "IN":
        return "IN"
    return "EU"


def log_norm(value: float | int | None, max_value: float | int | None) -> float:
    """Compute bounded log1p(x) / log1p(max_x) in [0.0, 1.0] with zero NaNs."""
    if value is None or max_value is None:
        return 0.0
    v, m = float(value), float(max_value)
    if not (math.isfinite(v) and math.isfinite(m)) or v <= 0.0 or m <= 0.0:
        return 0.0
    denom = math.log1p(m)
    if denom <= 0.0 or not math.isfinite(denom):
        return 0.0
    return min(1.0, max(0.0, math.log1p(v) / denom))


def score_professor(
    rrf_norm: float,
    grant_scope: str,
    grant_runway_months: float | None,
    new_first_authors_24m: int,
    max_grant_runway: float,
    max_velocity: float,
) -> dict[str, Any]:
    """Compute transparent decomposed match score per FR-06."""
    safe_rrf = 0.0 if (rrf_norm is None or not math.isfinite(float(rrf_norm))) else min(1.0, max(0.0, float(rrf_norm)))
    vel_norm = log_norm(new_first_authors_24m, max_velocity)

    if grant_scope == "US_FEDERAL_CHECKED":
        grant_norm = log_norm(grant_runway_months or 0.0, max_grant_runway)
        weights = US_WEIGHTS
        final = (
            weights["rrf"] * safe_rrf
            + weights["grant"] * grant_norm
            + weights["velocity"] * vel_norm
        )
        grant_norm_out: float | None = grant_norm
    else:
        weights = NON_US_WEIGHTS
        final = weights["rrf"] * safe_rrf + weights["velocity"] * vel_norm
        grant_norm_out = None

    final_clamped = min(1.0, max(0.0, float(final)))
    return {
        "final_score": round(final_clamped, 6),
        "rrf_norm": round(safe_rrf, 6),
        "grant_norm": round(grant_norm_out, 6) if grant_norm_out is not None else None,
        "velocity_norm": round(vel_norm, 6),
        "weights_used": dict(weights),
        "grant_coverage_scope": grant_scope,
    }


def rank_candidates(
    candidates: list[dict[str, Any]],
    prof_metadata: dict[str, dict[str, Any]],
    region_filter: str = "ALL",
    grant_only: bool = False,
    top_k: int = 10,
    max_grant_runway: float | None = None,
    max_velocity: float | None = None,
) -> list[dict[str, Any]]:
    """Filter and rank hybrid retrieval candidates with transparent sub-scores."""
    region_norm = (region_filter or "ALL").strip().upper()
    if region_norm not in {"ALL", "US", "EU", "IN"}:
        raise ValueError(f"Unsupported region_filter: {region_filter}")

    max_grant = float(
        max_grant_runway if max_grant_runway is not None else max(
            (float(m.get("active_grant_runway_months") or 0.0) for m in prof_metadata.values()),
            default=0.0,
        )
    )
    max_vel = float(
        max_velocity if max_velocity is not None else max(
            (int(m.get("new_first_authors_24m") or 0) for m in prof_metadata.values()),
            default=0,
        )
    )

    ranked: list[dict[str, Any]] = []
    for cand in candidates:
        pid = cand["professor_id"]
        meta = prof_metadata.get(pid)
        if not meta:
            continue
        prof_region = country_to_region(meta.get("country_code", ""))
        if region_norm != "ALL" and prof_region != region_norm:
            continue
        scope = meta.get("grant_coverage_scope", "OUT_OF_SCOPE")
        runway = meta.get("active_grant_runway_months")
        if grant_only and not (scope == "US_FEDERAL_CHECKED" and (runway or 0.0) > 0.0):
            continue

        breakdown = score_professor(
            rrf_norm=cand.get("rrf_norm", 0.0),
            grant_scope=scope,
            grant_runway_months=runway,
            new_first_authors_24m=int(meta.get("new_first_authors_24m") or 0),
            max_grant_runway=max_grant,
            max_velocity=max_vel,
        )
        ranked.append({
            "professor_id": pid,
            "name": meta["name"],
            "institution": meta["institution"],
            "country_code": meta["country_code"],
            "region": prof_region,
            "openalex_url": meta["openalex_url"],
            "new_first_authors_24m": int(meta.get("new_first_authors_24m") or 0),
            "active_grant_runway_months": runway,
            "rrf_raw": cand.get("rrf_raw", 0.0),
            "dense_rank": cand.get("dense_rank"),
            "lexical_rank": cand.get("lexical_rank"),
            "top_papers": cand.get("top_papers", []),
            **breakdown,
        })

    ranked.sort(key=lambda item: (item["final_score"], item["rrf_norm"]), reverse=True)
    return ranked[:top_k]
