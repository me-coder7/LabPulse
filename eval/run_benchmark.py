"""Offline evaluation benchmark (Nihar Shah Gold Standard) and live DB smoke test."""

from __future__ import annotations

import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import csv
from datetime import datetime, timezone
from itertools import combinations
import json
from pathlib import Path
import sys
import time
from typing import Any

import numpy as np
import requests
import torch

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from src.db.schema import DEFAULT_DB_PATH, get_connection
from src.ranking.scorer import rank_candidates
from src.retrieval.encoder import BASE_MODEL_ID, CORPUS_ADAPTER_ID, get_query_encoder, l2_normalize, load_specter2_model
from src.retrieval.hybrid import RRF_K, BM25CorpusIndex, aggregate_paper_scores, compute_hybrid_rrf, load_or_build_bm25, tokenize

GOLD_RAW_BASE = "https://raw.githubusercontent.com/niharshah/goldstandard-reviewer-paper-match/main"
DEFAULT_CACHE_DIR = Path("data") / "raw" / "goldstandard"
DEFAULT_RESULTS_PATH = Path("eval") / "results.json"
DEFAULT_EMBEDDINGS_PATH = Path("data") / "embeddings.npy"
SMOKE_QUERIES: tuple[str, ...] = (
    "Equivariant diffusion models and SE(3) flow matching for de novo protein backbone generation.",
    "Large language model post-training alignment, verifiable reward modeling, and speculative decoding.",
    "Sim-to-real reinforcement learning and visuomotor policy learning for dexterous robotic manipulation.",
)


def compute_pairwise_metrics(preds: dict[str, dict[str, float]], refs: dict[str, dict[str, float]]) -> dict[str, Any]:
    """Compute overall, easy (|diff|>=2), and hard (|diff|==1, <=1) ordering error rates."""
    buckets: dict[str, list[float]] = {k: [0.0, 0] for k in ("overall", "easy_diff_ge_2", "hard_diff_eq_1", "hard_diff_le_1")}
    for reviewer, paper_scores in refs.items():
        rev_preds = preds.get(reviewer, {})
        for p1, p2 in combinations(paper_scores.keys(), 2):
            if p1 not in rev_preds or p2 not in rev_preds:
                continue
            true_diff = paper_scores[p1] - paper_scores[p2]
            if true_diff == 0:
                continue
            pred_diff = rev_preds[p1] - rev_preds[p2]
            err = 1.0 if (pred_diff * true_diff < 0) else (0.5 if pred_diff == 0 else 0.0)
            adiff = round(abs(true_diff), 6)
            for name, cond in [("overall", True), ("easy_diff_ge_2", adiff >= 2.0), ("hard_diff_eq_1", adiff == 1.0), ("hard_diff_le_1", 0.0 < adiff <= 1.0)]:
                if cond:
                    buckets[name][0] += err
                    buckets[name][1] += 1
    out: dict[str, Any] = {}
    for k, (esum, cnt) in buckets.items():
        out[f"{k}_error_rate"] = round(esum / cnt, 4) if cnt else None
        out[f"n_{k}"] = int(cnt)
    return out


def _download_file(url: str, dest: Path) -> Path:
    if not dest.is_file():
        dest.parent.mkdir(parents=True, exist_ok=True)
        resp = requests.get(url, timeout=30)
        resp.raise_for_status()
        dest.write_bytes(resp.content)
    return dest


def load_goldstandard_data(cache_dir: Path = DEFAULT_CACHE_DIR) -> tuple[dict[str, dict[str, float]], dict[str, dict[str, str]], list[dict[str, Any]]]:
    """Download/load Nihar Shah d_20_1 benchmark evaluations, submissions, and reviewer archives."""
    eval_path = _download_file(f"{GOLD_RAW_BASE}/data/evaluations.csv", cache_dir / "evaluations.csv")
    subs_path = _download_file(f"{GOLD_RAW_BASE}/evaluation_datasets/d_20_1/submissions.json", cache_dir / "submissions.json")
    refs: dict[str, dict[str, float]] = {}
    with eval_path.open(encoding="utf-8") as fh:
        for row in csv.DictReader(fh, delimiter="\t"):
            pid = (row.get("ParticipantID") or "").strip()
            if pid:
                refs[pid] = {
                    row[f"Paper{i}"].strip(): float(row[f"Expertise{i}"])
                    for i in range(1, 11) if (row.get(f"Paper{i}") or "").strip() and (row.get(f"Expertise{i}") or "").strip()
                }
    submissions_raw = json.loads(subs_path.read_text(encoding="utf-8"))
    submissions = {
        pid: {"title": (item.get("content", {}).get("title") or "").strip(), "abstract": (item.get("content", {}).get("abstract") or "").strip()}
        for pid, item in submissions_raw.items()
    }

    def _fetch_archive(rev_id: str) -> list[dict[str, Any]]:
        arch_path = _download_file(f"{GOLD_RAW_BASE}/evaluation_datasets/d_20_1/archives/~{rev_id}.jsonl", cache_dir / "archives" / f"~{rev_id}.jsonl")
        items: list[dict[str, Any]] = []
        for idx, line in enumerate(arch_path.read_text(encoding="utf-8").splitlines()):
            if line.strip():
                obj = json.loads(line)
                c = obj.get("content") or {}
                items.append({"paper_id": f"{rev_id}:{obj.get('id', idx)}", "professor_id": rev_id, "title": (c.get("title") or "").strip(), "abstract": (c.get("abstract") or "").strip(), "pub_year": 2024, "doi_url": ""})
        return items

    with ThreadPoolExecutor(max_workers=8) as pool:
        archive_rows = [row for sub in pool.map(_fetch_archive, list(refs.keys())) for row in sub]
    for idx, row in enumerate(archive_rows):
        row["embedding_row_idx"] = idx
    return refs, submissions, archive_rows


def _encode_archive_papers(archive_rows: list[dict[str, Any]], cache_path: Path) -> np.ndarray:
    if cache_path.is_file():
        arr = np.load(cache_path)
        if arr.shape[0] == len(archive_rows):
            return arr.astype(np.float32)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    tok, model = load_specter2_model(BASE_MODEL_ID, CORPUS_ADAPTER_ID, load_as="proximity", device=device)
    texts = [f"{r['title']}{tok.sep_token}{r['abstract']}" for r in archive_rows]
    chunks: list[np.ndarray] = []
    for i in range(0, len(texts), 32):
        enc = {k: v.to(device) for k, v in tok(texts[i : i + 32], padding=True, truncation=True, max_length=512, return_tensors="pt").items()}
        with torch.inference_mode():
            cls_vecs = model(**enc).last_hidden_state[:, 0, :].detach().cpu().numpy()
        chunks.append(l2_normalize(cls_vecs))
    arr = np.vstack(chunks).astype(np.float32)
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    np.save(cache_path, arr)
    return arr


def _score_by_track(scores: np.ndarray, prof_ids: list[str]) -> dict[str, float]:
    by_prof: dict[str, list[float]] = defaultdict(list)
    for idx, pid in enumerate(prof_ids):
        by_prof[pid].append(max(0.0, float(scores[idx])))
    return {pid: aggregate_paper_scores(vals) for pid, vals in by_prof.items()}


def run_offline_benchmark(cache_dir: Path = DEFAULT_CACHE_DIR, results_path: Path = DEFAULT_RESULTS_PATH) -> dict[str, Any]:
    """Run BM25, SPECTER2, and Hybrid RRF benchmark on Nihar Shah Gold Standard subset."""
    refs, submissions, archive_rows = load_goldstandard_data(cache_dir)
    corpus = BM25CorpusIndex.from_papers(archive_rows)
    archive_emb = _encode_archive_papers(archive_rows, cache_dir / "archive_embeddings.npy")
    encoder = get_query_encoder()

    target_papers = sorted({pid for p_map in refs.values() for pid in p_map if pid in submissions})
    _ = encoder.encode("warm up query")
    preds: dict[str, dict[str, dict[str, float]]] = {k: defaultdict(dict) for k in ("bm25_only", "specter2_only", "hybrid_rrf")}
    latencies: dict[str, list[float]] = {k: [] for k in preds}
    top_k_all = len(archive_rows)

    for paper_id in target_papers:
        q_text = f"{submissions[paper_id]['title']} {submissions[paper_id]['abstract']}".strip()
        t0 = time.perf_counter()
        q_toks = tokenize(q_text)
        lex_scores = np.asarray(corpus.bm25.get_scores(q_toks), dtype=np.float32) if q_toks else np.zeros(top_k_all, dtype=np.float32)
        bm25_prof = _score_by_track(lex_scores, corpus.professor_ids)
        latencies["bm25_only"].append((time.perf_counter() - t0) * 1000.0)

        t1 = time.perf_counter()
        specter_prof = _score_by_track(archive_emb @ encoder.encode(q_text), corpus.professor_ids)
        latencies["specter2_only"].append((time.perf_counter() - t1) * 1000.0)

        t2 = time.perf_counter()
        rrf_rows = compute_hybrid_rrf(q_text, encoder.encode(q_text), corpus, archive_emb, top_k_track=top_k_all, rrf_k=RRF_K)
        rrf_prof = {row["professor_id"]: row["rrf_raw"] for row in rrf_rows}
        latencies["hybrid_rrf"].append((time.perf_counter() - t2) * 1000.0)

        for rev_id, paper_map in refs.items():
            if paper_id in paper_map:
                preds["bm25_only"][rev_id][paper_id] = bm25_prof.get(rev_id, 0.0)
                preds["specter2_only"][rev_id][paper_id] = specter_prof.get(rev_id, 0.0)
                preds["hybrid_rrf"][rev_id][paper_id] = rrf_prof.get(rev_id, 0.0)

    strategies = {}
    for name in ("bm25_only", "specter2_only", "hybrid_rrf"):
        m = compute_pairwise_metrics(preds[name], refs)
        m["p50_latency_ms"] = round(float(np.percentile(latencies[name], 50)), 2)
        m["p95_latency_ms"] = round(float(np.percentile(latencies[name], 95)), 2)
        strategies[name] = m

    payload = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "dataset": "niharshah/goldstandard-reviewer-paper-match (d_20_1)",
        "num_reviewers": len(refs), "num_queries": len(target_papers), "num_archive_papers": len(archive_rows),
        "strategies": strategies,
    }
    results_path.parent.mkdir(parents=True, exist_ok=True)
    results_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return payload


def run_live_smoke(db_path: Path = DEFAULT_DB_PATH, embeddings_path: Path = DEFAULT_EMBEDDINGS_PATH) -> None:
    """Run 3 realistic student queries end-to-end against LabPulse DB and embeddings.npy."""
    if not embeddings_path.is_file():
        raise FileNotFoundError(f"Missing {embeddings_path}. Run Colab --encode and --sync-db first.")
    corpus, embeddings, encoder = load_or_build_bm25(db_path=db_path), np.load(embeddings_path, mmap_mode="r"), get_query_encoder()
    conn = get_connection(db_path)
    try:
        prof_meta = {r["professor_id"]: dict(r) for r in conn.execute("SELECT * FROM professors;").fetchall()}
        grants_by_prof: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for g in conn.execute("SELECT professor_id, agency, grant_id, end_date FROM grants ORDER BY end_date DESC;").fetchall():
            grants_by_prof[g["professor_id"]].append(dict(g))
    finally:
        conn.close()

    _ = encoder.encode(SMOKE_QUERIES[0])
    latencies: list[float] = []
    for idx, query in enumerate(SMOKE_QUERIES, start=1):
        t0 = time.perf_counter()
        rrf = compute_hybrid_rrf(query, encoder.encode(query), corpus, embeddings, top_k_track=150, rrf_k=RRF_K)
        top_cards = rank_candidates(rrf, prof_meta, region_filter="ALL", grant_only=False, top_k=3)
        ms = round((time.perf_counter() - t0) * 1000.0, 2)
        latencies.append(ms)
        print(f"\n=== Live Query {idx} ({ms} ms) ===\n{query}")
        for rank, c in enumerate(top_cards, start=1):
            g_list = grants_by_prof.get(c["professor_id"], [])
            grant_str = (
                ", ".join(f"{g['agency']} {g['grant_id']} (ends {g['end_date']})" for g in g_list[:2])
                if c["grant_coverage_scope"] == "US_FEDERAL_CHECKED" and g_list
                else ("No active NSF/NIH grant matched" if c["grant_coverage_scope"] == "US_FEDERAL_CHECKED"
                      else "Grant data not in NSF/NIH scope — verify lab page")
            )
            print(f"  #{rank} {c['name']} ({c['institution']}, {c['country_code']}) | score={c['final_score']:.3f} "
                  f"[fit={c['rrf_norm']:.2f}, grant={c['grant_norm']}, influx={c['velocity_norm']:.2f}] | {grant_str}")
            for p in c["top_papers"][:2]:
                print(f"     - {p['title']} ({p['pub_year']}) -> {p['doi_url']}")
    print(f"\nLive smoke p50={np.percentile(latencies, 50):.2f} ms, p95={np.percentile(latencies, 95):.2f} ms")


def main() -> None:
    """CLI entrypoint for offline evaluation benchmark and live DB smoke test."""
    parser = argparse.ArgumentParser(description="Run LabPulse offline retrieval benchmark or live smoke test.")
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE_DIR)
    parser.add_argument("--results", type=Path, default=DEFAULT_RESULTS_PATH)
    parser.add_argument("--smoke-live", action="store_true")
    args = parser.parse_args()
    if args.smoke_live:
        run_live_smoke()
    else:
        print(json.dumps(run_offline_benchmark(args.cache_dir, args.results), indent=2))


if __name__ == "__main__":
    main()
