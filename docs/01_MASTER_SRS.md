# LabPulse — Master Software Requirements Specification (SRS)

**Project:** LabPulse (Active Lab Funding & Method-Level Professor Matcher)  
**Target Role Context:** Ambitio Product Intern (AIRA Team, Bengaluru)  
**Version:** 1.0 (Spec Freeze)  
**Owner:** Mohan Sai Praneeth  

---

## 1. Product Vision & Scope

### 1.1 Problem Statement
Students applying for MS, PhD, or research internships routinely shortlist professors using broad keyword searches or generic LLM prompts. This fails for two structural reasons:
1. **Topic vs. Method Drift:** Broad topic overlap ("machine learning") misses exact methodological alignment (e.g., specific architectures, datasets, or experimental pipelines).
2. **Stale Hiring & Funding Signals:** Publication history shows what a professor studied in the past—not whether their lab currently has active grant runway or is onboarding new students this cycle.

### 1.2 Product Objective
Build **LabPulse**, a fast, zero-hallucination web application that accepts a student's research profile (abstract, project summary, or research interests) and returns ranked, **Auditable Fit Cards** in under 5 seconds (p95), combining:
- **Method-level scientific retrieval** (`SPECTER2` dense embeddings + `BM25` lexical fusion).
- **Live Lab Velocity signals** (active US federal grant runway from NSF/NIH APIs + recent 24-month new first-author influx from OpenAlex).
- **Closed-loop user telemetry** (1-click Shortlist / Draft Outreach / Not Relevant + reason tagging) to measure real Precision@5 and drive one evidence-backed product iteration.

### 1.3 Strict v1 Scope Boundaries
- **In Scope:** 3,000–5,000 active Computer Science, AI, Data Science, and Robotics faculty across 40–60 research universities (US, Europe, and India); papers published in the last 36 months; active NSF/NIH grants for US-affiliated PIs; offline retrieval evaluation benchmark; public web UI with telemetry logging.
- **Out of Scope (v1):** Scraping 248,000+ professors; scraping private university lab webpages behind anti-bot walls; automated email sending (SMTP/Gmail OAuth); black-box admit probability percentages without ground-truth outcome data.

---

## 2. Actor Analysis

| Actor | Type | Primary Goals | System Permissions / Interface | Key Failure / Friction Risk |
| :--- | :--- | :--- | :--- | :--- |
| **Student Applicant** (MS/PhD / Research Intern) | Primary Human | Find active, method-aligned labs quickly; verify proof before emailing; avoid dead/unfunded labs. | Public Web UI: submit query, filter region/field, inspect Fit Cards, click feedback buttons. | Distrusts opaque scores; abandons if latency > 10s or links are broken. |
| **Product Owner / Builder** (Mohan) | Primary Human | Run ETL pipeline, verify offline eval metrics, inspect real-user telemetry, ship v1.1 fix. | Local CLI / Python scripts, SQLite/Supabase admin, GitHub repo, deployment dashboard. | Over-scoping ETL; shipping without real user sessions or regression tests. |
| **OpenAlex API** | External System | Supply disambiguated authors, institutional affiliations, and 36-month works/abstracts. | Read-only REST JSON (polite pool via `mailto` header / free API key). | Rate limits, missing abstracts, alphabetical authorship in math/theory subfields. |
| **NSF Awards & NIH RePORTER APIs** | External System | Supply active PI grants, award amounts, and project end dates. | Read-only REST JSON (free public endpoints). | Name disambiguation mismatches (e.g., common surnames); zero coverage for non-US PIs. |
| **Offline Eval Harness** | Internal System | Benchmark retrieval variants against Nihar Shah's Gold Standard Reviewer-Paper Match dataset. | Local Python script running before deployment (`eval/run_benchmark.py`). | Data leakage or unlogged baseline changes masking regressions. |
| **Hiring Reviewer / Instinct** | Secondary Stakeholder | Audit product agency, technical rigor, real-user numbers, and intellectual honesty. | Public Live URL, GitHub repository, 1-page product teardown memo. | Rejects hype, synthetic metrics, or unverified accuracy claims. |

---

## 3. Functional Requirements

### 3.1 Data Ingestion & Entity Resolution (Layer 1)
- **FR-01 (University & Faculty Seed):** System shall ingest 3,000–5,000 active CS/AI faculty from a curated JSON list of 40–60 target universities using OpenAlex `authors` and `institutions` endpoints, filtering to authors with >= 2 publications in the last 36 months.
- **FR-02 (Recent Paper Corpus):** System shall fetch up to 15 most recent papers (last 36 months) per faculty member, storing `work_id`, `doi`, `title`, reconstructed `abstract`, `publication_year`, `venue`, and ordered `authorships`.
- **FR-03 (Active Grant Matching):** System shall query NSF Awards API and NIH RePORTER v2 API for US-affiliated faculty, matching by normalized PI name + institution fuzzy match (threshold >= 0.88) and storing only active grants (`end_date > current_date`).
- **FR-04 (New First-Author Velocity):** System shall compute `new_first_authors_24m` per professor by counting unique first-authors (excluding the PI) who co-authored a paper where the PI appears as last author within the last 24 months.

### 3.2 Hybrid Retrieval & Ranking Engine (Layer 2)
- **FR-05 (Dual-Track Retrieval):** System shall encode professor paper abstracts offline using `allenai/specter2` (proximity adapter) into normalized `float32` vectors and index paper text in `BM25` (`rank_bm25`). At query time, the student profile shall be encoded with `allenai/specter2_adhoc_query` and fused with `BM25` via Reciprocal Rank Fusion (`RRF`, `k = 60`).
- **FR-06 (Transparent Linear Scoring):** System shall compute a decomposable match score:
  `Score(s, p) = 0.55 * RRF_norm(s, p) + 0.25 * GrantRunway_norm(p) + 0.20 * NewAuthorVelocity_norm(p)`
  For non-US professors where NSF/NIH grant data is unavailable, the system shall re-normalize weights across available signals (`0.73 * RRF_norm + 0.27 * NewAuthorVelocity_norm`) so non-US faculty are never penalized to zero.
- **FR-07 (Query Filtering):** Users shall be able to filter results by region (`All`, `US`, `Europe`, `India`), minimum recency window, and optional "Verified Active Grant Only" toggle.

### 3.3 Auditable Fit Cards & User Feedback (Layer 3)
- **FR-08 (Auditable Fit Card):** Every ranked professor card shall display:
  1. Professor name, institution, OpenAlex profile link, and decomposed sub-score bars (Method Fit, Funding Runway, Student Influx).
  2. Top 2–3 overlapping recent papers with exact clickable DOI URLs and highlighted shared keywords.
  3. Active grant badges (Agency, Award ID, End Date) OR an explicit neutral badge: `Grant data not in NSF/NIH scope — verify lab page`.
- **FR-09 (1-Click Telemetry & Rejection Taxonomy):** Every Fit Card shall include interactive feedback controls: `Shortlist`, `Copy Outreach Hook`, and `Not Relevant` (which prompts a 1-click reason: `Wrong Subfield`, `Outdated Focus`, `Not Taking Students`, or `Other`).
- **FR-10 (Telemetry Persistence):** Every query session and feedback click shall persist to SQLite (local) or Supabase Postgres (production) with `session_id`, `query_hash`, `latency_ms`, `rank_position`, `professor_id`, `action`, and `reject_reason`.

### 3.4 Offline Evaluation & Accountability
- **FR-11 (Offline Eval Gate):** System shall include a reproducible CLI benchmark (`eval/run_benchmark.py`) comparing `BM25 only`, `SPECTER2 only`, and `SPECTER2 + BM25 RRF` on pairwise ordering error rate using a subset of Nihar Shah's Gold Standard Reviewer-Paper Match dataset, outputting results to `eval/results.json`.
- **FR-12 (Limitations Disclosure):** The web UI footer/drawer shall display an explicit "Model & Data Limitations" panel stating dataset size, last refresh date, NSF/NIH geographic scope, and exact offline benchmark error rates.

---

## 4. Non-Functional Requirements

| ID | Category | Requirement & Measurable Target |
| :--- | :--- | :--- |
| **NFR-01** | **Latency** | End-to-end query latency < 5.0 seconds at p95 (well under AIRA's 60-second ceiling); query embedding < 150 ms on CPU. |
| **NFR-02** | **Memory Footprint** | Precomputed embeddings for <= 50,000 abstracts (`float32`, 768-dim) <= 160 MB; total backend RAM <= 1 GB (fits free HF Spaces / Render tier). |
| **NFR-03** | **Citation Integrity** | 0% hallucinated DOIs or Grant IDs: every displayed paper link and grant ID must originate verbatim from OpenAlex, NSF, or NIH API responses. |
| **NFR-04** | **Cost Ceiling** | ₹0 hosting and ₹0 core inference cost (no mandatory paid LLM APIs for retrieval or ranking). |
| **NFR-05** | **Privacy** | Do not require user login or collect PII (names/emails/resumes). Store only anonymized session UUIDs and opt-in feedback events. |
| **NFR-06** | **Reproducibility** | Deterministic seeds, pinned `requirements.txt`, and automated `pytest` checks for ETL schema, score bounds `[0, 1]`, and non-US weight re-normalization. |
| **NFR-07** | **Accountability** | All public claims (README, UI, email) must state exact denominators (e.g., `N = 24 sessions, 120 ratings`) and at least one documented failure mode. |

---

## 5. Core Data Schema (SQLite / Postgres)

### `professors`
| Column | Type | Notes |
| :--- | :--- | :--- |
| `professor_id` | TEXT PK | OpenAlex Author ID (e.g., `A5023888391`) |
| `name` | TEXT | Display name |
| `institution` | TEXT | Primary affiliated university |
| `country_code` | TEXT | ISO-2 code (`US`, `GB`, `CH`, `IN`, etc.) |
| `openalex_url` | TEXT | Canonical profile link |
| `new_first_authors_24m` | INTEGER | Count of unique junior first-authors (last 24m) |
| `grant_coverage_scope` | TEXT | `US_FEDERAL_CHECKED` or `OUT_OF_SCOPE` |
| `active_grant_runway_months` | REAL | Max remaining months on active verified grant (nullable) |
| `updated_at` | TEXT | ISO-8601 UTC timestamp |

### `papers`
| Column | Type | Notes |
| :--- | :--- | :--- |
| `paper_id` | TEXT PK | OpenAlex Work ID |
| `professor_id` | TEXT FK | References `professors.professor_id` |
| `doi_url` | TEXT | Verifiable DOI URL |
| `title` | TEXT | Paper title |
| `abstract` | TEXT | Reconstructed plaintext abstract |
| `pub_year` | INTEGER | Publication year |
| `is_pi_last_author` | INTEGER | Boolean (`1` or `0`) |
| `embedding_row_idx` | INTEGER | Row index into `data/embeddings.npy` |

### `grants`
| Column | Type | Notes |
| :--- | :--- | :--- |
| `grant_id` | TEXT PK | NSF Award ID or NIH Project Number |
| `professor_id` | TEXT FK | Matched PI |
| `agency` | TEXT | `NSF` or `NIH` |
| `title` | TEXT | Official grant title |
| `award_amount_usd` | REAL | Total award amount |
| `end_date` | TEXT | ISO-8601 date (`YYYY-MM-DD`) |
| `match_confidence` | REAL | Name + institution fuzzy match score (`0.88–1.00`) |

### `query_logs` & `feedback_events`
- `query_logs`: `session_id`, `query_id` (PK), `query_text_len`, `region_filter`, `latency_ms`, `top5_professor_ids` (JSON), `created_at`.
- `feedback_events`: `event_id` (PK), `query_id` (FK), `professor_id` (FK), `rank_position`, `action` (`shortlist` / `copy_hook` / `not_relevant`), `reject_reason` (nullable), `created_at`.

---

## 6. Definition of Done (v1.0 Launch)

1. SQLite database populated with >= 3,000 verified CS/AI professors, >= 20,000 recent papers with valid DOIs, and verified active NSF/NIH grants for US faculty.
2. Offline benchmark (`eval/run_benchmark.py`) executed and logged in `eval/results.json` showing exact pairwise error rates for all 3 retrieval baselines.
3. All `pytest` unit tests passing (schema integrity, non-US weight re-normalization, zero-NaN scoring, p95 latency check).
4. Public live URL deployed on free tier, tested by >= 15–30 real student applicants, with telemetry audited and >= 1 measurable v1.1 fix shipped before emailing `dk@ambitio.in`.
