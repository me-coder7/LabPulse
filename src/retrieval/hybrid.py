"""Hybrid dense (SPECTER2/SciNCL) + lexical (BM25) retrieval with RRF fusion."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
import pickle
import re
from typing import Any

import numpy as np
from rank_bm25 import BM25Okapi

from src.db.schema import DEFAULT_DB_PATH, get_connection

RRF_K = 60
DEFAULT_TOP_K_TRACK = 150
DEFAULT_BM25_PATH = Path("data") / "bm25.pkl"
_STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "for", "from", "has",
    "have", "in", "into", "is", "it", "its", "of", "on", "or", "our", "such", "than",
    "that", "the", "their", "them", "these", "this", "to", "using", "via", "was",
    "we", "were", "which", "while", "with", "within", "without",
})


def normalize_title(title: str) -> str:
    """Normalize paper title (lowercase, strip punctuation/spaces) for deduplication."""
    return re.sub(r"[^a-z0-9]+", " ", (title or "").lower()).strip()


def tokenize(text: str) -> list[str]:
    """Tokenize scientific text into lowercase alphanumeric/hyphen technical terms."""
    return [t for t in re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", (text or "").lower()) if len(t) >= 2 and t not in _STOPWORDS]


def extract_matched_keywords(query_text: str, doc_text: str, limit: int = 6) -> list[str]:
    """Return unique query keywords present in a paper's title/abstract."""
    doc_tokens, seen, matched = set(tokenize(doc_text)), set(), []
    for tok in tokenize(query_text):
        if tok in doc_tokens and tok not in seen:
            seen.add(tok)
            matched.append(tok)
            if len(matched) >= limit:
                break
    return matched


@dataclass
class BM25CorpusIndex:
    """In-memory corpus metadata aligned with embeddings.npy and BM25Okapi."""

    paper_ids: list[str]
    professor_ids: list[str]
    titles: list[str]
    abstracts: list[str]
    doi_urls: list[str]
    pub_years: np.ndarray
    embedding_row_indices: np.ndarray
    bm25: BM25Okapi

    @classmethod
    def from_papers(cls, rows: list[dict[str, Any]]) -> BM25CorpusIndex:
        """Build a BM25CorpusIndex directly from paper records (great for unit tests)."""
        titles = [r["title"] for r in rows]
        abstracts = [r["abstract"] for r in rows]
        row_idx = np.array(
            [int(r["embedding_row_idx"]) if r.get("embedding_row_idx") is not None else i for i, r in enumerate(rows)],
            dtype=np.int32,
        )
        return cls(
            paper_ids=[r["paper_id"] for r in rows],
            professor_ids=[r["professor_id"] for r in rows],
            titles=titles,
            abstracts=abstracts,
            doi_urls=[r.get("doi_url") or "" for r in rows],
            pub_years=np.array([int(r.get("pub_year") or 0) for r in rows], dtype=np.int32),
            embedding_row_indices=row_idx,
            bm25=BM25Okapi([tokenize(f"{t} {a}") or ["empty"] for t, a in zip(titles, abstracts)]),
        )


def build_bm25_index(db_path: Path = DEFAULT_DB_PATH, cache_path: Path = DEFAULT_BM25_PATH) -> BM25CorpusIndex:
    """Build BM25CorpusIndex from SQLite papers table and persist to cache_path."""
    conn = get_connection(db_path)
    try:
        rows = [dict(r) for r in conn.execute(
            "SELECT paper_id, professor_id, doi_url, title, abstract, pub_year, embedding_row_idx "
            "FROM papers ORDER BY COALESCE(embedding_row_idx, 999999999), paper_id;"
        ).fetchall()]
    finally:
        conn.close()
    corpus = BM25CorpusIndex.from_papers(rows)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    with cache_path.open("wb") as fh:
        pickle.dump(corpus, fh, protocol=pickle.HIGHEST_PROTOCOL)
    return corpus


def load_or_build_bm25(db_path: Path = DEFAULT_DB_PATH, cache_path: Path = DEFAULT_BM25_PATH) -> BM25CorpusIndex:
    """Load cached BM25 index if available, otherwise build from SQLite."""
    if cache_path.is_file():
        with cache_path.open("rb") as fh:
            return pickle.load(fh)
    return build_bm25_index(db_path=db_path, cache_path=cache_path)


def aggregate_paper_scores(scores: list[float]) -> float:
    """Aggregate a professor's top matching papers as max + padded top-2 mean."""
    if not scores:
        return 0.0
    ordered = sorted(scores, reverse=True)
    s1 = ordered[0]
    s2 = ordered[1] if len(ordered) >= 2 else 0.0
    return float(s1 + 0.5 * (s1 + s2))


def _top_k_indices(scores: np.ndarray, k: int, min_val: float = 0.0) -> list[int]:
    if len(scores) == 0 or k <= 0:
        return []
    valid = np.flatnonzero(np.isfinite(scores) & (scores > min_val))
    if len(valid) == 0:
        return []
    if len(valid) <= k:
        return valid[np.argsort(-scores[valid])].tolist()
    top_idx = valid[np.argpartition(-scores[valid], k - 1)[:k]]
    return top_idx[np.argsort(-scores[top_idx])].tolist()


def _dedup_track_scores(
    indices: list[int], scores: np.ndarray, corpus: BM25CorpusIndex, rrf_k: int, paper_rrf: dict[str, dict[int, float]]
) -> dict[str, list[float]]:
    best_by_prof_title: dict[str, dict[str, float]] = defaultdict(dict)
    for rank, idx in enumerate(indices, start=1):
        pid = corpus.professor_ids[idx]
        paper_rrf[pid][idx] += 1.0 / (rrf_k + rank)
        tkey = normalize_title(corpus.titles[idx]) or corpus.paper_ids[idx]
        val = float(scores[idx])
        if val > best_by_prof_title[pid].get(tkey, float("-inf")):
            best_by_prof_title[pid][tkey] = val
    return {pid: list(tmap.values()) for pid, tmap in best_by_prof_title.items()}


def _select_top_unique_papers(
    doc_scores: dict[int, float], corpus: BM25CorpusIndex, query_text: str, limit: int = 3
) -> list[dict[str, Any]]:
    by_title: dict[str, int] = {}
    for idx, rrf_val in doc_scores.items():
        tkey = normalize_title(corpus.titles[idx]) or corpus.paper_ids[idx]
        prev = by_title.get(tkey)
        if prev is None:
            by_title[tkey] = idx
        else:
            cand_key = (int(corpus.pub_years[idx]), rrf_val)
            prev_val = doc_scores[prev]
            prev_key = (int(corpus.pub_years[prev]), prev_val)
            if cand_key > prev_key:
                by_title[tkey] = idx
    chosen = sorted(by_title.values(), key=lambda i: (doc_scores[i], int(corpus.pub_years[i])), reverse=True)[:limit]
    return [
        {
            "paper_id": corpus.paper_ids[i],
            "title": corpus.titles[i],
            "doi_url": corpus.doi_urls[i],
            "pub_year": int(corpus.pub_years[i]),
            "matched_keywords": extract_matched_keywords(query_text, f"{corpus.titles[i]} {corpus.abstracts[i]}"),
        }
        for i in chosen
    ]


def compute_hybrid_rrf(
    query_text: str, query_vec: np.ndarray | None, corpus: BM25CorpusIndex,
    embeddings: np.ndarray | None = None, top_k_track: int = DEFAULT_TOP_K_TRACK,
    rrf_k: int = RRF_K, min_pub_year: int | None = None, eligible_prof_ids: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Run dense + BM25 top-K retrieval, aggregate deduplicated papers, and fuse via RRF."""
    n_docs = len(corpus.paper_ids)
    if n_docs == 0:
        return []
    mask = np.ones(n_docs, dtype=bool)
    if min_pub_year is not None:
        mask &= corpus.pub_years >= min_pub_year
    if eligible_prof_ids is not None:
        mask &= np.fromiter((pid in eligible_prof_ids for pid in corpus.professor_ids), dtype=bool, count=n_docs)

    dense_indices: list[int] = []
    dense_scores = np.zeros(n_docs, dtype=np.float32)
    if query_vec is not None and embeddings is not None and len(embeddings) > 0:
        q = np.asarray(query_vec, dtype=np.float32).reshape(-1)
        row_idx = corpus.embedding_row_indices
        valid_emb = mask & (row_idx >= 0) & (row_idx < len(embeddings))
        if np.any(valid_emb):
            dense_scores[valid_emb] = embeddings[row_idx[valid_emb]] @ q
            dense_scores[~valid_emb] = -np.inf
            dense_indices = _top_k_indices(dense_scores, top_k_track, min_val=0.0)

    query_tokens = tokenize(query_text)
    lex_indices: list[int] = []
    lex_scores = np.zeros(n_docs, dtype=np.float32)
    if query_tokens:
        lex_scores = np.where(mask, np.asarray(corpus.bm25.get_scores(query_tokens), dtype=np.float32), 0.0)
        lex_indices = _top_k_indices(lex_scores, top_k_track, min_val=0.0)

    paper_rrf_by_prof: dict[str, dict[int, float]] = defaultdict(lambda: defaultdict(float))
    dense_by_prof = _dedup_track_scores(dense_indices, dense_scores, corpus, rrf_k, paper_rrf_by_prof)
    lex_by_prof = _dedup_track_scores(lex_indices, lex_scores, corpus, rrf_k, paper_rrf_by_prof)

    dense_rank = {pid: r for r, (pid, _) in enumerate(sorted(((p, aggregate_paper_scores(s)) for p, s in dense_by_prof.items()), key=lambda x: (-x[1], x[0])), start=1)}
    lex_rank = {pid: r for r, (pid, _) in enumerate(sorted(((p, aggregate_paper_scores(s)) for p, s in lex_by_prof.items()), key=lambda x: (-x[1], x[0])), start=1)}
    all_pids = sorted(set(dense_rank) | set(lex_rank))
    if not all_pids:
        return []

    raw_rrf = {
        pid: (1.0 / (rrf_k + dense_rank[pid]) if pid in dense_rank else 0.0)
        + (1.0 / (rrf_k + lex_rank[pid]) if pid in lex_rank else 0.0)
        for pid in all_pids
    }
    max_rrf = max(raw_rrf.values())
    results = [
        {
            "professor_id": pid,
            "rrf_raw": float(rrf_score),
            "rrf_norm": min(1.0, max(0.0, float(rrf_score / max_rrf) if max_rrf > 0 else 0.0)),
            "dense_rank": dense_rank.get(pid),
            "lexical_rank": lex_rank.get(pid),
            "top_papers": _select_top_unique_papers(paper_rrf_by_prof[pid], corpus, query_text, limit=3),
        }
        for pid, rrf_score in raw_rrf.items()
    ]
    results.sort(key=lambda x: (-x["rrf_raw"], x["professor_id"]))
    return results
