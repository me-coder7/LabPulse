# LabPulse — 14-Day Sprint Checklist & Daily GitHub EOD Playbook

**Goal:** Maintain a disciplined, auditable engineering cadence on your Windows laptop with Antigravity, pushing clean, tested commits to GitHub by EOD every single day.

---

## 1. Target Repository Structure

Create a new folder `labpulse/` on your system and place these planning docs inside `docs/`:

```text
labpulse/
├── docs/
│   ├── 01_MASTER_SRS.md
│   ├── 02_WORKFLOWS_AND_SDLC.md
│   ├── 03_GITHUB_EOD_PLAYBOOK.md
│   ├── 04_ANTIGRAVITY_HANDOFF.md
│   ├── TELEMETRY_AUDIT.md        # Added on Day 12
│   └── AIRA_PRODUCT_MEMO.md      # Added on Day 14
├── data/
│   ├── seed_universities.json    # Committed (small JSON)
│   ├── etl_report.json           # Committed (small JSON stats)
│   └── .gitkeep                  # labpulse.db & embeddings.npy are gitignored
├── src/
│   ├── db/
│   │   └── schema.py
│   ├── etl/
│   │   ├── fetch_openalex.py
│   │   ├── compute_velocity.py
│   │   ├── fetch_grants.py
│   │   └── validate_db.py
│   ├── retrieval/
│   │   ├── encode_corpus.py      # Run once on Colab T4 or local CPU
│   │   ├── encoder.py
│   │   └── hybrid.py
│   ├── ranking/
│   │   └── scorer.py
│   └── api/
│       ├── main.py
│       └── telemetry.py
├── app/
│   └── streamlit_app.py          # Or frontend/ Next.js app
├── eval/
│   ├── run_benchmark.py
│   └── results.json              # Committed benchmark proof
├── tests/
│   ├── test_schema.py
│   ├── test_scoring.py
│   └── test_retrieval.py
├── scripts/
│   └── audit_telemetry.py
├── .gitignore
├── requirements.txt
├── CHANGELOG.md
└── README.md
```

---

## 2. Day 0 Setup (Windows PowerShell + GitHub)

Run these once in VS Code terminal inside your new `labpulse/` folder:

```powershell
# 1. Initialize repo and Python virtual environment
git init -b main
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Create base .gitignore so large binaries & secrets never pollute Git
@"
.venv/
__pycache__/
*.pyc
.env
data/*.db
data/*.npy
data/*.pkl
data/raw/
.pytest_cache/
"@ | Out-File -Encoding utf8 .gitignore

# 3. Connect to your new GitHub repository
git remote add origin https://github.com/<your-username>/labpulse.git
```

**Important Large-File Rule:** Never commit `embeddings.npy` (~150 MB) or `labpulse.db` to Git history (GitHub blocks files > 100 MB). Host the precomputed `embeddings.npy` and `labpulse.db` on a **free Hugging Face Dataset repo** or **GitHub Release asset**, and include a 10-line `scripts/download_artifacts.py` so anyone (including your deployment container) can fetch them automatically.

---

## 3. Daily GitHub EOD Ritual (10 Minutes Every Evening)

Follow this exact 5-step sequence before closing your laptop each day so your GitHub contribution graph and commit history look like a senior product engineer's:

1. **Run tests:** `pytest -q` (never push broken code to `main`).
2. **Update `CHANGELOG.md`:** Append 2–3 bullets under today's date (`## YYYY-MM-DD`) stating what shipped and any metric observed.
3. **Check status & diff:** `git status` (verify no `.env` or large `.npy`/`.db` files are staged).
4. **Conventional Commit:** Use strict prefixes:
   - `feat:` new pipeline or UI capability
   - `fix:` bug fix or edge-case patch
   - `eval:` benchmark or telemetry script/results
   - `docs:` SRS, README, architecture, or memo updates
   - `test:` unit or integration tests
5. **Push to GitHub:**
   ```powershell
   git add -A
   git commit -m "feat(etl): ingest 3,400 CS faculty and 36m works from OpenAlex"
   git push origin main
   ```

---

## 4. 14-Day Execution & EOD Commit Schedule

| Day | Phase | Core Build Task | Verification Command | Target EOD Commit Message |
| :--- | :--- | :--- | :--- | :--- |
| **Day 1** | Phase 0 | Repo scaffold, `docs/`, `seed_universities.json` (50 unis), SQLite `schema.py`, initial `test_schema.py`. | `pytest tests/test_schema.py` | `chore(init): scaffold labpulse repo, SRS docs, and SQLite schema` + tag `v0.0-init` |
| **Day 2** | Phase 1 | Build `fetch_openalex.py` with polite-pool retries & abstract reconstruction; test on 5 universities first. | `python -m src.etl.fetch_openalex --limit-unis 5` | `feat(etl): add OpenAlex faculty and 36-month paper fetcher` |
| **Day 3** | Phase 1 | Run full 50-university OpenAlex pull + `compute_velocity.py` (`new_first_authors_24m`). | `python -m src.etl.compute_velocity` | `feat(etl): compute 24-month new first-author velocity across 50 unis` |
| **Day 4** | Phase 1 | Build `fetch_grants.py` (NSF Awards + NIH RePORTER v2 fuzzy PI matcher) + `validate_db.py`. | `python -m src.etl.validate_db` | `feat(etl): integrate active NSF/NIH grant matcher and DB validator` + tag `v0.1-etl` |
| **Day 5** | Phase 2 | Run `encode_corpus.py` with `allenai/specter2` on Colab T4 (5–10 min); upload artifacts to HF Dataset; build `encoder.py`. | `python -m src.retrieval.encoder --smoke-test` | `feat(retrieval): add SPECTER2 corpus encoder and query embedding module` |
| **Day 6** | Phase 2 | Build `hybrid.py` (cosine + BM25 + RRF) and `scorer.py` (transparent weights + non-US re-normalization) + `test_scoring.py`. | `pytest tests/test_scoring.py tests/test_retrieval.py` | `feat(ranking): implement SPECTER2+BM25 RRF and non-US weight re-normalization` |
| **Day 7** | Phase 2 | Build & run `eval/run_benchmark.py` on Gold-Standard Reviewer-Paper Match subset; commit `eval/results.json`. | `python eval/run_benchmark.py` | `eval(benchmark): log BM25 vs SPECTER2 vs Hybrid RRF error rates` + tag `v0.2-eval` |
| **Day 8** | Phase 3 | Build FastAPI service (`main.py`, `telemetry.py`) with `/api/match`, `/api/feedback`, and p95 latency logging. | `pytest tests/test_api.py` | `feat(api): add match endpoint, feedback logging, and latency telemetry` |
| **Day 9** | Phase 3 | Build clean Web UI (`streamlit_app.py` or Next.js) with Auditable Fit Cards, DOI/Grant badges, and Limitations drawer. | Local E2E test (5 real queries) | `feat(ui): render auditable fit cards with DOI proof and 1-click feedback` |
| **Day 10** | Phase 3 | Deploy to Hugging Face Spaces (or Render + Supabase); verify live HTTPS URL and < 5s p95 latency. | `curl` / live browser smoke test | `chore(deploy): launch LabPulse v1.0 public app with persistent telemetry` + tag `v1.0-launch` |
| **Day 11** | Phase 4 | Share live URL in college MS/PhD prep groups, research Discord/WhatsApp, LinkedIn, and r/gradadmissions; collect first 10+ sessions. | `python scripts/audit_telemetry.py` | `eval(telemetry): add real-user Precision@5 and rejection audit script` |
| **Day 12** | Phase 4 | Push to 20–30 real student sessions; categorize top rejection reasons in `docs/TELEMETRY_AUDIT.md`. | `python scripts/audit_telemetry.py --export` | `docs(telemetry): document real-user session audit and top failure modes` |
| **Day 13** | Phase 4 | Ship v1.1 fix targeting top 1–2 user-reported failure modes; verify before/after improvement + update `README.md`. | `pytest -q` + live re-test | `fix(ranking): address top user rejection mode from v1.0 telemetry` + tag `v1.1-iter` |
| **Day 14** | Phase 5 | Write `docs/AIRA_PRODUCT_MEMO.md` (1-page teardown + numbers) and send < 180-word email to `dk@ambitio.in`. | Final link & repo audit | `docs(release): add AIRA product teardown memo and final README metrics` + tag `v1.1-final` |
