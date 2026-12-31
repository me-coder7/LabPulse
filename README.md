# LabPulse

**Active Lab Funding & Method-Level Professor Matcher**

LabPulse helps MS, PhD, and research internship applicants discover active, methodologically aligned faculty labs—replacing broad keyword searches and hallucinated LLM recommendations with verifiable paper DOIs, active federal grant signals, and recent junior author influx.

## Problem Statement

Prospective research students face two structural failures when shortlisting advisors:

1. **Topic vs. Method Drift:** Broad topic overlap (e.g., "machine learning") misses exact methodological alignment across architectures, datasets, and experimental pipelines.
2. **Stale Hiring & Funding Signals:** Historical publication lists show past work rather than whether a lab currently holds active grant runway or is actively onboarding new first-authors.

## Architecture Overview

LabPulse is organized into three auditable layers (see [`docs/01_MASTER_SRS.md`](docs/01_MASTER_SRS.md) and [`docs/02_WORKFLOWS_AND_SDLC.md`](docs/02_WORKFLOWS_AND_SDLC.md)):

1. **Layer 1 — Ingestion & Entity Resolution (`src/etl/`)**
   - Ingests CS/AI faculty and 36-month works with reconstructed abstracts from OpenAlex across 50 seeded universities (`30 US`, `12 EU`, `8 IN` in `data/seed_universities.json`).
   - Joins active US federal awards from NSF Awards and NIH RePORTER v2 via fuzzy PI + institution matching (`>= 0.88`).
   - Computes `new_first_authors_24m` where the PI appears as last author.
2. **Layer 2 — Hybrid Retrieval & Transparent Scoring (`src/retrieval/`, `src/ranking/`)**
   - Combines dense scientific embeddings (`allenai/specter2` + `allenai/specter2_adhoc_query`) with `BM25` via Reciprocal Rank Fusion (`k = 60`).
   - Scores labs transparently across method fit (`0.55`), grant runway (`0.25`), and 24-month first-author influx (`0.20`), re-normalizing weights (`0.73` / `0.27`) for non-US professors outside NSF/NIH scope so international faculty are never penalized to zero.
3. **Layer 3 — Auditable Fit Cards & Telemetry (`src/api/`, `app/`)**
   - FastAPI backend and Streamlit UI surfacing verbatim OpenAlex DOI links, verified grant badges (or an explicit out-of-scope notice), and 1-click user feedback (`shortlist`, `copy_hook`, `not_relevant` + reason taxonomy).

### Current Status & Known Scope Boundaries (Phase 2A — Retrieval & Scoring)

- **Phase 0 (`v0.0-init`):** Repository scaffold, planning specs, 50-university seed dataset, and SQLite schema (`src/db/schema.py`) complete.
- **Phase 1 (`v0.1-etl`):** Populated `4,958` active CS/AI professors across `50` seeded universities (`2,959` US, `1,199` EU, `800` India), `45,422` unique 36-month papers (`100.0%` valid DOIs), 24-month author velocity (`mean = 3.05`, `max = 27`), and `896` active federal grants (`777` NSF, `119` NIH across `587` US faculty) — `phase_1_gate_met: true` in [`data/etl_report.json`](data/etl_report.json).
- **Phase 2A (Hybrid Retrieval & Transparent Scoring):**
  - Implemented `SPECTER2` corpus (`allenai/specter2_base` + `allenai/specter2` proximity adapter) and CPU query encoder (`allenai/specter2_adhoc_query`, `31.3 ms` warm CPU latency) in `src/retrieval/encode_corpus.py` and `src/retrieval/encoder.py`.
  - Implemented `BM25` + cosine RRF (`k = 60`) aggregation in `src/retrieval/hybrid.py` and log-scaled transparent scoring with non-US weight re-normalization (`0.73` / `0.27`) in `src/ranking/scorer.py` (`N = 20` offline unit tests passing).
  - Exported all `45,422` papers to `data/raw/papers_to_encode.jsonl` ready for Colab T4 GPU encoding (`--encode` -> `data/embeddings.npy` -> `--sync-db`).
- **Documented Limitations:**
  - NSF Awards and NIH RePORTER cover US-affiliated principal investigators only. All `1,999` non-US professors across Europe and India are tagged `OUT_OF_SCOPE` for federal grant checks (`0` grants linked, `active_grant_runway_months IS NULL`) and scored on re-normalized method fit + student influx weights.
  - Full-corpus `embeddings.npy` encoding, offline benchmark (`eval/run_benchmark.py`), FastAPI, and Streamlit UI ship next in Phases 2B–3.

## Documentation

- [`docs/LabPulse_SRS.pdf`](docs/LabPulse_SRS.pdf) — Exported Master SRS with architecture and 14-day SDLC workflow diagrams
- [`docs/01_MASTER_SRS.md`](docs/01_MASTER_SRS.md) — Master Software Requirements Specification (`FR-01`–`FR-12`, `NFR-01`–`NFR-07`, SQLite schema)
- [`docs/02_WORKFLOWS_AND_SDLC.md`](docs/02_WORKFLOWS_AND_SDLC.md) — Mermaid diagrams, XML workflow contracts, 14-day SDLC, risk register
- [`docs/03_GITHUB_EOD_PLAYBOOK.md`](docs/03_GITHUB_EOD_PLAYBOOK.md) — Target repository structure and daily EOD GitHub workflow
- [`docs/04_ANTIGRAVITY_HANDOFF.md`](docs/04_ANTIGRAVITY_HANDOFF.md) — Engineering guardrails and phase prompts

## Setup (Windows PowerShell)

```powershell
# 1. Create and activate the virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install pinned dependencies
pip install -r requirements.txt

# 3. Configure optional OpenAlex polite pool email
Copy-Item .env.example .env

# 4. Initialize the SQLite database schema (creates data/labpulse.db)
python -m src.db.schema

# 5. Ingest OpenAlex faculty & 36m works (resumable; use --limit-unis 3 for a fast smoke test)
python -m src.etl.fetch_openalex

# 6. Compute 24-month junior first-author velocity and match active NSF/NIH grants
python -m src.etl.compute_velocity
python -m src.etl.fetch_grants

# 7. Validate SQLite integrity and export data/etl_report.json
python -m src.etl.validate_db

# 8. Export corpus JSONL for Colab T4 GPU encoding, encode embeddings, and sync row indices
python -m src.retrieval.encode_corpus --export-jsonl
python -m src.retrieval.encode_corpus --encode
python -m src.retrieval.encode_corpus --sync-db

# 9. Run the unit test suite
pytest -v
```
