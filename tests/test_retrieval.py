"""Offline unit tests for hybrid BM25 + dense vector RRF retrieval."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
import torch

from src.db.schema import get_connection, init_db
from src.retrieval.encode_corpus import _load_records, export_jsonl, sync_db
from src.retrieval.encoder import Specter2QueryEncoder, l2_normalize
from src.retrieval.hybrid import (
    BM25CorpusIndex,
    aggregate_paper_scores,
    build_bm25_index,
    compute_hybrid_rrf,
    load_or_build_bm25,
)


def _sample_papers() -> list[dict]:
    return [
        {
            "paper_id": "W1", "professor_id": "P1", "doi_url": "https://doi.org/10.1000/w1",
            "title": "Diffusion Models for Protein Backbone Design",
            "abstract": "Equivariant score matching and SE3 diffusion sampling for protein structure generation.",
            "pub_year": 2026, "embedding_row_idx": 0,
        },
        {
            "paper_id": "W2", "professor_id": "P1", "doi_url": "https://doi.org/10.1000/w2",
            "title": "Flow Matching on Riemannian Manifolds for Molecules",
            "abstract": "Continuous normalizing flows and diffusion bridges for molecular docking.",
            "pub_year": 2025, "embedding_row_idx": 1,
        },
        {
            "paper_id": "W3", "professor_id": "P2", "doi_url": "https://doi.org/10.1000/w3",
            "title": "Sparse Attention Kernels on GPU Clusters",
            "abstract": "Fast CUDA flash attention primitives for long-context language models.",
            "pub_year": 2026, "embedding_row_idx": 2,
        },
        {
            "paper_id": "W4", "professor_id": "P3", "doi_url": "https://doi.org/10.1000/w4",
            "title": "Offline Reinforcement Learning for Quadruped Locomotion",
            "abstract": "Conservative Q-learning for legged robotics over rough terrain.",
            "pub_year": 2024, "embedding_row_idx": 3,
        },
    ]


def test_aggregate_paper_scores_rewards_depth_and_peak() -> None:
    """Verify max + padded top-2 mean aggregation."""
    assert aggregate_paper_scores([]) == 0.0
    single = aggregate_paper_scores([0.8])
    double = aggregate_paper_scores([0.8, 0.7])
    assert double > single
    assert single == pytest.approx(1.2)
    assert double == pytest.approx(1.55)


def test_compute_hybrid_rrf_fuses_dense_and_lexical_and_tracks_evidence() -> None:
    """Verify RRF ordering, top-3 overlapping papers, and matched keywords."""
    corpus = BM25CorpusIndex.from_papers(_sample_papers())
    # P1 aligns on both dims 0/1 and lexical "diffusion protein"; P2 only slightly on dim 0; P3 orthogonal.
    embeddings = np.array([
        [0.95, 0.31, 0.0, 0.0],
        [0.90, 0.43, 0.0, 0.0],
        [0.40, 0.0, 0.91, 0.0],
        [0.0, 0.0, 0.10, 0.99],
    ], dtype=np.float32)
    query_vec = np.array([0.96, 0.28, 0.0, 0.0], dtype=np.float32)

    results = compute_hybrid_rrf(
        query_text="diffusion protein generation flow matching",
        query_vec=query_vec,
        corpus=corpus,
        embeddings=embeddings,
        top_k_track=10,
        rrf_k=60,
    )

    assert len(results) >= 2
    top = results[0]
    assert top["professor_id"] == "P1"
    assert top["rrf_norm"] == pytest.approx(1.0)
    assert top["dense_rank"] == 1
    assert top["lexical_rank"] == 1
    assert [p["paper_id"] for p in top["top_papers"]] == ["W1", "W2"]
    assert "diffusion" in top["top_papers"][0]["matched_keywords"]


def test_hybrid_rrf_filters_and_bm25_pickle_roundtrip(tmp_path: Path) -> None:
    """Verify min_pub_year / eligible_prof_ids filtering and SQLite->BM25 cache build/load."""
    db_path = tmp_path / "ret.db"
    bm25_path = tmp_path / "bm25.pkl"
    init_db(db_path)

    conn = get_connection(db_path)
    try:
        with conn:
            for pid in ("P1", "P2", "P3"):
                conn.execute(
                    "INSERT INTO professors VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);",
                    (pid, f"Prof {pid}", "MIT", "US", f"https://openalex.org/{pid}", 3, "US_FEDERAL_CHECKED", 12.0, "2026-12-31T00:00:00Z"),
                )
            for p in _sample_papers():
                conn.execute(
                    "INSERT INTO papers VALUES (?, ?, ?, ?, ?, ?, ?, ?);",
                    (p["paper_id"], p["professor_id"], p["doi_url"], p["title"], p["abstract"], p["pub_year"], 1, p["embedding_row_idx"]),
                )
    finally:
        conn.close()

    built = build_bm25_index(db_path=db_path, cache_path=bm25_path)
    assert bm25_path.is_file()
    loaded = load_or_build_bm25(db_path=db_path, cache_path=bm25_path)
    assert loaded.paper_ids == built.paper_ids

    filtered = compute_hybrid_rrf(
        query_text="quadruped robotics cuda attention",
        query_vec=None,
        corpus=loaded,
        embeddings=None,
        min_pub_year=2025,
        eligible_prof_ids={"P2", "P3"},
    )
    # P3's paper is pub_year=2024, so min_pub_year=2025 leaves only P2.
    assert [r["professor_id"] for r in filtered] == ["P2"]


def test_query_encoder_and_export_sync_roundtrip(tmp_path: Path) -> None:
    """Verify query encoder L2-normalization/guards and export_jsonl + sync_db roundtrip."""
    class _FakeTok:
        def __call__(self, text: str, **_: object) -> dict[str, torch.Tensor]:
            return {"input_ids": torch.tensor([[101, 200, 102]])}

    class _FakeOut:
        def __init__(self, hidden: torch.Tensor) -> None:
            self.last_hidden_state = hidden

    class _FakeModel:
        def __call__(self, **_: object) -> _FakeOut:
            return _FakeOut(torch.tensor([[[3.0, 4.0, 0.0], [1.0, 1.0, 1.0]]]))

    enc = Specter2QueryEncoder(tokenizer=_FakeTok(), model=_FakeModel())
    vec = enc.encode("diffusion protein folding")
    assert vec.dtype == np.float32
    assert vec.shape == (3,)
    assert np.linalg.norm(vec) == pytest.approx(1.0)
    assert vec[0] == pytest.approx(0.6)
    assert vec[1] == pytest.approx(0.8)
    assert l2_normalize(np.zeros(4, dtype=np.float32)).sum() == 0.0
    with pytest.raises(ValueError):
        enc.encode("   ")

    db_path = tmp_path / "sync.db"
    jsonl_path = tmp_path / "papers.jsonl"
    ids_path = tmp_path / "ids.json"
    npy_path = tmp_path / "emb.npy"
    init_db(db_path)

    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO professors VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);",
                ("P1", "Prof P1", "MIT", "US", "https://openalex.org/P1", 3, "US_FEDERAL_CHECKED", 12.0, "2026-12-31T00:00:00Z"),
            )
            for p in _sample_papers()[:2]:
                conn.execute(
                    "INSERT INTO papers VALUES (?, ?, ?, ?, ?, ?, ?, ?);",
                    (p["paper_id"], "P1", p["doi_url"], p["title"], p["abstract"], p["pub_year"], 1, None),
                )
    finally:
        conn.close()

    exp = export_jsonl(db_path=db_path, output_jsonl=jsonl_path)
    assert exp["exported_count"] == 2
    ids_path.write_text('["W1", "W2"]', encoding="utf-8")
    np.save(npy_path, np.eye(2, 4, dtype=np.float32))
    synced = sync_db(db_path=db_path, ids_path=ids_path, embeddings_path=npy_path)
    assert synced["db_rows_synced"] == 2

    conn = get_connection(db_path)
    try:
        rows = {r["paper_id"]: r["embedding_row_idx"] for r in conn.execute("SELECT paper_id, embedding_row_idx FROM papers;").fetchall()}
    finally:
        conn.close()
    assert rows == {"W1": 0, "W2": 1}


def test_load_records_handles_unicode_line_sep_and_truncated_json(tmp_path: Path) -> None:
    """Verify _load_records preserves literal \\u2028/\\u2029 and reports failing line numbers."""
    jsonl_path = tmp_path / "papers.jsonl"
    # Write literal U+2028 and U+2029 inside JSON string (ensure_ascii=False).
    line1 = json.dumps({"paper_id": "W1", "title": "T1", "abstract": "LineA\u2028LineB\u2029LineC"}, ensure_ascii=False)
    line2 = json.dumps({"paper_id": "W2", "title": "T2", "abstract": "Normal"})
    jsonl_path.write_text(f"{line1}\n{line2}\n", encoding="utf-8")

    loaded = _load_records(jsonl_path, tmp_path / "unused.db", limit=None)
    assert len(loaded) == 2
    assert loaded[0]["abstract"] == "LineA\u2028LineB\u2029LineC"
    assert len(_load_records(jsonl_path, tmp_path / "unused.db", limit=1)) == 1

    bad_path = tmp_path / "truncated.jsonl"
    bad_path.write_text(f"{line1}\n{{\"paper_id\": \"W_TRUNC", encoding="utf-8")
    with pytest.raises(ValueError, match="line 2"):
        _load_records(bad_path, tmp_path / "unused.db", limit=None)


def test_download_artifacts_skips_present_and_errors_when_unconfigured(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify scripts/download_artifacts.py skips existing files and fails cleanly if unconfigured."""
    from scripts.download_artifacts import ensure_artifacts

    monkeypatch.delenv("LABPULSE_HF_REPO_ID", raising=False)
    monkeypatch.delenv("LABPULSE_DB_URL", raising=False)
    monkeypatch.delenv("LABPULSE_EMBEDDINGS_URL", raising=False)

    with pytest.raises(RuntimeError, match="Missing"):
        ensure_artifacts(data_dir=tmp_path)

    (tmp_path / "labpulse.db").write_bytes(b"sqlite")
    (tmp_path / "embeddings.npy").write_bytes(b"npy")
    assert ensure_artifacts(data_dir=tmp_path) == {"labpulse.db": "present", "embeddings.npy": "present"}


def test_hybrid_rrf_deduplicates_same_title_papers() -> None:
    """Verify duplicate arXiv + conference titles collapse into one slot in top_papers and aggregation."""
    dup_papers = [
        {
            "paper_id": "W_ARXIV", "professor_id": "P_DUP", "doi_url": "https://doi.org/10.48550/arxiv.2501.0001",
            "title": "AURA: Risk-Aware Alignment!", "abstract": "Risk-aware alignment for language models.",
            "pub_year": 2025, "embedding_row_idx": 0,
        },
        {
            "paper_id": "W_CONF", "professor_id": "P_DUP", "doi_url": "https://doi.org/10.1000/conf.2026",
            "title": "aura risk aware alignment", "abstract": "Risk-aware alignment for language models.",
            "pub_year": 2026, "embedding_row_idx": 1,
        },
        {
            "paper_id": "W_OTHER", "professor_id": "P_DUP", "doi_url": "https://doi.org/10.1000/other",
            "title": "Verifiable Reward Modeling", "abstract": "Reward modeling and alignment.",
            "pub_year": 2026, "embedding_row_idx": 2,
        },
        {
            "paper_id": "W_P2_A", "professor_id": "P_DISTINCT", "doi_url": "https://doi.org/10.1000/p2a",
            "title": "Risk-Aware Alignment via Preference", "abstract": "Risk-aware alignment and reward models.",
            "pub_year": 2026, "embedding_row_idx": 3,
        },
        {
            "paper_id": "W_P2_B", "professor_id": "P_DISTINCT", "doi_url": "https://doi.org/10.1000/p2b",
            "title": "Speculative Decoding with Risk-Aware Reward", "abstract": "Risk-aware alignment and reward decoding.",
            "pub_year": 2026, "embedding_row_idx": 4,
        },
    ]
    corpus = BM25CorpusIndex.from_papers(dup_papers)
    emb = np.array([
        [0.95, 0.31, 0.0],
        [0.94, 0.34, 0.0],
        [0.50, 0.86, 0.0],
        [0.95, 0.31, 0.0],
        [0.92, 0.39, 0.0],
    ], dtype=np.float32)
    q_vec = np.array([0.95, 0.31, 0.0], dtype=np.float32)

    results = compute_hybrid_rrf("risk-aware alignment reward", q_vec, corpus, emb, top_k_track=10)
    by_pid = {r["professor_id"]: r for r in results}
    top_ids = [p["paper_id"] for p in by_pid["P_DUP"]["top_papers"]]
    assert len(top_ids) == 2
    assert "W_CONF" in top_ids  # newest 2026 version kept over 2025 arXiv duplicate
    assert "W_OTHER" in top_ids
    assert "W_ARXIV" not in top_ids
    # P_DISTINCT has 2 genuinely distinct high-scoring papers, so it beats P_DUP's 1 duplicated + 1 lower paper.
    assert results[0]["professor_id"] == "P_DISTINCT"
