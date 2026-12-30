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

### Current Status & Known Scope Boundaries (Day 2 — Phase 1A)

- **Phase 0 (`v0.0-init`):** Repository scaffold, planning specs, 50-university seed dataset, and SQLite schema (`src/db/schema.py`) complete.
- **Phase 1A (OpenAlex ETL):** Polite-pool OpenAlex client (`src/etl/openalex_client.py`) and resumable faculty/works fetcher (`src/etl/fetch_openalex.py`) implemented and verified (`N = 8` unit tests passing; 3-university live smoke test ingested `45` professors and `566` unique recent papers across MIT, Stanford, and CMU).
- **Documented Limitation:** NSF Awards and NIH RePORTER cover US-affiliated principal investigators only. Non-US universities in Europe and India are explicitly tagged `OUT_OF_SCOPE` for federal grant checks and scored on re-normalized method fit + student influx weights. Grant joining (`fetch_grants.py`), velocity (`compute_velocity.py`), embeddings, and UI ship in upcoming phases.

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

# 5. Run a 3-university OpenAlex smoke test
python -m src.etl.fetch_openalex --limit-unis 3 --max-profs-per-uni 15

# 6. Run the unit test suite
pytest -v
```
