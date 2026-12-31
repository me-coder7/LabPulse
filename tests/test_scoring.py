"""Offline unit tests for transparent scoring, log scaling, and non-US re-normalization."""

from __future__ import annotations

import math

import pytest

from src.ranking.scorer import (
    NON_US_WEIGHTS,
    US_WEIGHTS,
    country_to_region,
    log_norm,
    rank_candidates,
    score_professor,
)


def test_log_norm_bounds_and_outlier_resilience() -> None:
    """Verify log1p scaling handles zero/None/NaN safely and softens extreme outliers."""
    assert log_norm(None, 84.0) == 0.0
    assert log_norm(0, 84.0) == 0.0
    assert log_norm(-5.0, 84.0) == 0.0
    assert log_norm(float("nan"), 84.0) == 0.0
    assert log_norm(10.0, 0.0) == 0.0
    assert log_norm(84.0, 84.0) == pytest.approx(1.0)
    # 24 months vs 84-month outlier remains > 0.70 rather than 24/84 = 0.286
    assert log_norm(24.0, 84.0) > 0.70


def test_us_and_non_us_weight_renormalization() -> None:
    """Verify FR-06 weights for US_FEDERAL_CHECKED vs OUT_OF_SCOPE faculty."""
    us_res = score_professor(
        rrf_norm=0.8,
        grant_scope="US_FEDERAL_CHECKED",
        grant_runway_months=24.0,
        new_first_authors_24m=6,
        max_grant_runway=24.0,
        max_velocity=6,
    )
    assert us_res["weights_used"] == US_WEIGHTS
    assert us_res["grant_norm"] == pytest.approx(1.0)
    assert us_res["final_score"] == pytest.approx(0.55 * 0.8 + 0.25 * 1.0 + 0.20 * 1.0, abs=1e-5)

    eu_res = score_professor(
        rrf_norm=0.8,
        grant_scope="OUT_OF_SCOPE",
        grant_runway_months=None,
        new_first_authors_24m=6,
        max_grant_runway=24.0,
        max_velocity=6,
    )
    assert eu_res["weights_used"] == NON_US_WEIGHTS
    assert eu_res["grant_norm"] is None
    assert eu_res["final_score"] == pytest.approx(0.73 * 0.8 + 0.27 * 1.0, abs=1e-5)

    # Non-US faculty with equal method fit & velocity must not suffer 0-grant penalty vs unfunded US PI.
    us_unfunded = score_professor(
        rrf_norm=0.8,
        grant_scope="US_FEDERAL_CHECKED",
        grant_runway_months=0.0,
        new_first_authors_24m=6,
        max_grant_runway=24.0,
        max_velocity=6,
    )
    assert eu_res["final_score"] > us_unfunded["final_score"]


def test_rank_candidates_filters_bounds_and_zero_nans() -> None:
    """Verify region/grant_only filters, [0, 1] bounds, and zero-NaN invariants."""
    assert country_to_region("US") == "US"
    assert country_to_region("IN") == "IN"
    assert country_to_region("GB") == "EU"
    assert country_to_region("CH") == "EU"

    prof_meta = {
        "P_US_FUNDED": {
            "name": "US Funded", "institution": "MIT", "country_code": "US",
            "openalex_url": "https://openalex.org/P_US_FUNDED",
            "grant_coverage_scope": "US_FEDERAL_CHECKED",
            "active_grant_runway_months": 36.0, "new_first_authors_24m": 8,
        },
        "P_US_NONE": {
            "name": "US Unfunded", "institution": "Stanford", "country_code": "US",
            "openalex_url": "https://openalex.org/P_US_NONE",
            "grant_coverage_scope": "US_FEDERAL_CHECKED",
            "active_grant_runway_months": 0.0, "new_first_authors_24m": 5,
        },
        "P_EU": {
            "name": "EU Prof", "institution": "ETH Zurich", "country_code": "CH",
            "openalex_url": "https://openalex.org/P_EU",
            "grant_coverage_scope": "OUT_OF_SCOPE",
            "active_grant_runway_months": None, "new_first_authors_24m": 10,
        },
        "P_IN": {
            "name": "IN Prof", "institution": "IIT Bombay", "country_code": "IN",
            "openalex_url": "https://openalex.org/P_IN",
            "grant_coverage_scope": "OUT_OF_SCOPE",
            "active_grant_runway_months": None, "new_first_authors_24m": 12,
        },
    }
    candidates = [
        {"professor_id": "P_US_FUNDED", "rrf_norm": 0.9, "top_papers": []},
        {"professor_id": "P_US_NONE", "rrf_norm": float("nan"), "top_papers": []},
        {"professor_id": "P_EU", "rrf_norm": 1.0, "top_papers": []},
        {"professor_id": "P_IN", "rrf_norm": 0.85, "top_papers": []},
    ]

    all_ranked = rank_candidates(candidates, prof_meta, region_filter="ALL", grant_only=False, top_k=10)
    assert len(all_ranked) == 4
    for row in all_ranked:
        assert math.isfinite(row["final_score"])
        assert 0.0 <= row["final_score"] <= 1.0
        assert 0.0 <= row["rrf_norm"] <= 1.0
        assert 0.0 <= row["velocity_norm"] <= 1.0

    in_only = rank_candidates(candidates, prof_meta, region_filter="IN", grant_only=False)
    assert [r["professor_id"] for r in in_only] == ["P_IN"]

    grant_only = rank_candidates(candidates, prof_meta, region_filter="ALL", grant_only=True)
    assert [r["professor_id"] for r in grant_only] == ["P_US_FUNDED"]
