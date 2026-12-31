"""Unit tests for offline pairwise ordering evaluation metrics."""

from __future__ import annotations

import pytest

from eval.run_benchmark import compute_pairwise_metrics


def test_pairwise_metrics_perfect_reversed_and_tied_orderings() -> None:
    """Verify overall, easy (|diff|>=2), and hard (|diff|==1) error rates."""
    refs = {
        "rev1": {
            "p_high": 5.0,
            "p_mid": 4.0,   # |diff|=1 vs p_high, |diff|=2 vs p_low
            "p_low": 2.0,   # |diff|=3 vs p_high
            "p_tie": 2.0,   # tied with p_low (skipped in denominator)
        }
    }

    perfect = {"rev1": {"p_high": 0.9, "p_mid": 0.6, "p_low": 0.2, "p_tie": 0.1}}
    m_perf = compute_pairwise_metrics(perfect, refs)
    assert m_perf["n_overall"] == 5
    assert m_perf["n_easy_diff_ge_2"] == 4
    assert m_perf["n_hard_diff_eq_1"] == 1
    assert m_perf["overall_error_rate"] == 0.0
    assert m_perf["easy_diff_ge_2_error_rate"] == 0.0
    assert m_perf["hard_diff_eq_1_error_rate"] == 0.0

    reversed_preds = {"rev1": {"p_high": 0.1, "p_mid": 0.3, "p_low": 0.9, "p_tie": 0.8}}
    m_rev = compute_pairwise_metrics(reversed_preds, refs)
    assert m_rev["overall_error_rate"] == 1.0
    assert m_rev["easy_diff_ge_2_error_rate"] == 1.0
    assert m_rev["hard_diff_eq_1_error_rate"] == 1.0

    tied_preds = {"rev1": {"p_high": 0.5, "p_mid": 0.5, "p_low": 0.5, "p_tie": 0.5}}
    m_tie = compute_pairwise_metrics(tied_preds, refs)
    assert m_tie["overall_error_rate"] == pytest.approx(0.5)
    assert m_tie["hard_diff_eq_1_error_rate"] == pytest.approx(0.5)
