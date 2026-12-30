# Antigravity Handoff & Engineering Guardrails

Drop all four Markdown files (`01_MASTER_SRS.md` through `04_ANTIGRAVITY_HANDOFF.md`) into `labpulse/docs/` and paste the **Master Kickoff Prompt** below into Antigravity on Day 1.

## 1. Non-Negotiable Engineering Guardrails (For Antigravity)

1. **Zero Mock/Synthetic Production Data:** Never fabricate professor names, paper DOIs, abstracts, or grant IDs. Every displayed record must trace verbatim to OpenAlex, NSF, or NIH API outputs.

2. **Respect Non-US Coverage Honestly:** Never assign `0` funding penalty to European or Indian professors simply because NSF/NIH are US agencies. Always check `grant_coverage_scope` and re-normalize weights per `FR-06`.

3. **Small, Modular Files:** Keep each Python module under \~250 lines with clear type hints, docstrings, and zero notebook spaghetti inside `src/`.

4. **Tests Before EOD Push:** Every new module in `src/` must ship with at least one unit test in `tests/`. Never skip `pytest` before committing.

5. **No Paid API Lock-In:** Core retrieval (`SPECTER2` + `BM25`) and scoring must run locally on CPU with ₹0 API cost.

6. **Protect Git History:** Never commit `.env`, `labpulse.db`, or `embeddings.npy`. Keep Git history clean with Conventional Commits.

## 2. Master Kickoff Prompt (Copy-Paste to Antigravity on Day 1)

```
You are my senior full-stack ML and product engineering collaborator helping me build LabPulse — an Active Lab Funding & Method-Level Professor Matcher targeting the Ambitio Product Intern role.

First, read all specification files in `docs/`:
- `docs/01_MASTER_SRS.md`
- `docs/02_WORKFLOWS_AND_SDLC.md`
- `docs/03_GITHUB_EOD_PLAYBOOK.md`
- `docs/04_ANTIGRAVITY_HANDOFF.md`

Strictly follow all Functional Requirements (FR-01 to FR-12), Non-Functional Requirements (NFR-01 to NFR-07), XML workflow contracts, and Engineering Guardrails.

Today is Day 1 (Phase 0). Do NOT jump ahead to UI or embeddings yet.
Complete ONLY Day 1 tasks:
1. Create the exact folder tree defined in `docs/03_GITHUB_EOD_PLAYBOOK.md`.
2. Create `requirements.txt` with pinned, lightweight dependencies (`requests`, `sqlite-utils` or built-in `sqlite3`, `rank-bm25`, `numpy`, `scipy`, `rapidfuzz`, `fastapi`, `uvicorn`, `streamlit`, `pytest`).
3. Create `data/seed_universities.json` with 50 real, well-known CS/AI research universities across the US (30), Europe (12), and India (8), including their country codes and OpenAlex Institution IDs (or exact canonical names to resolve via OpenAlex).
4. Implement `src/db/schema.py` creating the exact SQLite tables from `01_MASTER_SRS.md` (`professors`, `papers`, `grants`, `query_logs`, `feedback_events`).
5. Implement `tests/test_schema.py` verifying table creation, foreign keys, and idempotency.
6. Run `pytest` and show me the exact test output and suggested Day 1 EOD git commit command.

```

## 3. Phase-by-Phase Continuation Prompts (Days 2–13)

### Phase 1 Prompt (Days 2–4: ETL & Grant Join)

```
Read `WF-01` in `docs/02_WORKFLOWS_AND_SDLC.md` and `FR-01` to `FR-04` in `docs/01_MASTER_SRS.md`.
Implement `src/etl/fetch_openalex.py`, `src/etl/compute_velocity.py`, `src/etl/fetch_grants.py`, and `src/etl/validate_db.py`.
Requirements:
- Use OpenAlex polite pool (`mailto` env var or free API key) with exponential backoff and checkpointing so interrupted runs resume cleanly.
- Reconstruct plaintext abstracts from OpenAlex's `abstract_inverted_index`.
- Match NSF Awards and NIH RePORTER v2 active grants (`end_date > today`) for US PIs using `rapidfuzz` (threshold >= 0.88 on PI + institution).
- Test end-to-end on `--limit-unis 3` first, verify `data/etl_report.json`, and add unit tests in `tests/test_etl.py`.

```

### Phase 2 Prompt (Days 5–7: Hybrid Retrieval & Offline Eval Gate)

```
Read `WF-02`, `WF-03`, and `FR-05`, `FR-06`, `FR-11`.
1. Write `src/retrieval/encode_corpus.py` (clean script I can run on Google Colab T4 or locally) using `allenai/specter2_base` + `allenai/specter2` proximity adapter to save L2-normalized `float32` vectors to `data/embeddings.npy` and update `papers.embedding_row_idx`.
2. Implement `src/retrieval/encoder.py` (`allenai/specter2_adhoc_query`), `src/retrieval/hybrid.py` (cosine + BM25 + RRF k=60), and `src/ranking/scorer.py` (exact linear formula + non-US weight re-normalization).
3. Implement `eval/run_benchmark.py` comparing BM25-only, SPECTER2-only, and Hybrid RRF on pairwise ordering error rate and p95 latency, saving results to `eval/results.json`.
4. Add `tests/test_scoring.py` asserting score bounds [0, 1], zero NaNs, and non-US re-normalization.

```

### Phase 3 Prompt (Days 8–10: API, Auditable Fit Cards & Deploy)

```
Read `FR-07` to `FR-10`, `FR-12`, and `NFR-01` to `NFR-05`.
1. Build `src/api/main.py` and `src/api/telemetry.py` (FastAPI) with `/api/match` and `/api/feedback`, logging anonymized latency and user actions.
2. Build `app/streamlit_app.py` (clean, minimalist editorial UI — zero clutter) displaying Auditable Fit Cards: decomposed sub-score bars, top 2–3 overlapping papers with clickable DOI links, active grant badges (or neutral out-of-scope badge), 1-click feedback buttons (`Shortlist`, `Copy Outreach Hook`, `Not Relevant` + reason), and an expandable "Model & Data Limitations" drawer.
3. Add a `Dockerfile` or Hugging Face Spaces config plus `scripts/download_artifacts.py` for zero-cost deployment.

```

### Phase 4 Prompt (Days 11–13: Telemetry Audit & v1.1 Iteration)

```
Read `WF-04` and `NFR-07`.
Implement `scripts/audit_telemetry.py` to query `query_logs` and `feedback_events` and print:
- Total anonymized sessions & queries
- p50 and p95 latency (ms)
- Precision@5 proxy (share of rated top-5 cards marked `shortlist` or `copy_hook`)
- Exact counts and percentages of every `not_relevant` reason (`Wrong Subfield`, `Outdated Focus`, `Not Taking Students`, `Other`).
Export a clean Markdown summary to `docs/TELEMETRY_AUDIT.md` so we can pick the #1 failure mode to fix in v1.1.

```