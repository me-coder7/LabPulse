# LabPulse — System Workflows (Mermaid & XML) & Iterative SDLC

**Project:** LabPulse  
**Purpose:** Visual architecture, machine-readable workflow specifications for Antigravity, iterative SDLC phases, and risk management.

---

## 1. Visual System Workflows (Mermaid)

### 1.1 End-to-End Architecture & Data Flow

```mermaid
flowchart LR
    subgraph Offline["Offline Weekly Pipeline (ETL + Embeddings)"]
        OA["OpenAlex API (Authors & 36m Works)"] --> ETL["Python ETL & Entity Resolver"]
        NSF["NSF Awards API"] --> ETL
        NIH["NIH RePORTER v2 API"] --> ETL
        ETL --> DB[("SQLite / Postgres DB")]
        ETL --> EMB["SPECTER2 Batch Encoder (Colab T4 / CPU)"]
        EMB --> VEC[("embeddings.npy + BM25 Index")]
    end

    subgraph Online["Online Query Path (< 5s p95)"]
        USR["Student Applicant"] --> UI["Web UI (Streamlit / Next.js)"]
        UI --> API["FastAPI Retrieval Service"]
        API --> QENC["SPECTER2 Adhoc Query Encoder"]
        QENC --> RRF["Hybrid RRF Ranker (SPECTER2 + BM25)"]
        VEC --> RRF
        DB --> VEL["Active Lab Velocity Scorer"]
        RRF --> COMP["Transparent Linear Combiner"]
        VEL --> COMP
        COMP --> CARD["Auditable Fit Cards (DOI + Grant Proof)"]
        CARD --> UI
    end

    subgraph Loop["Closed Telemetry Loop"]
        UI -->|"Shortlist / Reject + Reason"| TEL[("feedback_events Table")]
        TEL --> AUDIT["Weekly Precision@5 & Failure Audit"]
        AUDIT -->|"v1.1 Weight & Filter Fixes"| COMP
    end
```

### 1.2 Online Query & Auditable Fit Card Sequence

```mermaid
sequenceDiagram
    actor Student
    participant UI as Web Frontend
    participant API as FastAPI Backend
    participant IDX as Vector & BM25 Index
    participant DB as SQLite / Postgres

    Student->>UI: Paste research abstract + select region filter
    UI->>API: POST /api/match (text, region, grant_only)
    API->>API: Encode query with SPECTER2 adhoc_query (<150ms)
    par Hybrid Retrieval
        API->>IDX: Top-100 cosine similarity (embeddings.npy)
        API->>IDX: Top-100 lexical match (BM25)
    end
    API->>API: Fuse rankings via RRF (k=60) -> Top-40 professors
    API->>DB: Fetch metadata, top overlapping DOIs, active grants
    API->>API: Compute normalized score (re-weight if non-US)
    API->>DB: Insert query_logs (latency_ms, top5_ids)
    API-->>UI: Return Top-10 Auditable Fit Cards JSON
    UI-->>Student: Render Fit Cards with DOI & Grant badges
    Student->>UI: Click "Shortlist" or "Not Relevant (Outdated Focus)"
    UI->>API: POST /api/feedback (query_id, prof_id, action, reason)
    API->>DB: Persist feedback_events row
```

### 1.3 Closed-Loop Product Iteration State Machine

```mermaid
stateDiagram-v2
    [*] --> SpecFreeze: Day 1 (SRS + Schema Locked)
    SpecFreeze --> DataIngested: Day 3 (3K+ PIs, Validated Grants)
    DataIngested --> EvalGatePassed: Day 6 (Offline Benchmark Logged)
    EvalGatePassed --> LiveMVP: Day 9 (Public URL + Telemetry Active)
    LiveMVP --> UserTesting: Days 10-12 (15-30 Real Student Sessions)
    UserTesting --> FailureAudit: Day 12 (Tag Top 2 Reject Causes)
    FailureAudit --> IterationShipped: Day 13 (v1.1 Fix + Before/After Metrics)
    IterationShipped --> FounderOutreach: Day 14 (1-Page Memo + Email to dk@ambitio.in)
    FounderOutreach --> [*]
```

### 1.4 Daily SDLC & GitHub EOD Push Workflow

```mermaid
flowchart TD
    START["Morning: Pick 1 Scoped Task from 03_GITHUB_EOD_PLAYBOOK.md"] --> BRANCH["Create/Switch Feature Branch (e.g., feat/etl-openalex)"]
    BRANCH --> CODE["Implement with Antigravity (Modular Python + Docstrings)"]
    CODE --> TEST["Run pytest + Schema/Latency Checks"]
    TEST --> PASS{"All Tests Pass?"}
    PASS -- "No" --> FIX["Debug & Fix Locally"] --> TEST
    PASS -- "Yes" --> LOG["Update CHANGELOG.md / Daily Dev Log"]
    LOG --> COMMIT["git add + Conventional Commit (feat:/fix:/eval:)"]
    COMMIT --> PUSH["EOD: git push origin <branch> -> Merge to main"]
    PUSH --> TAG{"Milestone Reached?"}
    TAG -- "Yes" --> REL["Create Git Tag (v0.1-etl, v0.2-eval, v1.0-launch)"]
    TAG -- "No" --> DONE["Daily Green Contribution Recorded"]
    REL --> DONE
```

---

## 2. Machine-Readable Workflow Specifications (XML)

Antigravity can parse these exact workflow contracts to generate pipeline modules, tests, and CLI entrypoints cleanly.

```xml
<workflows project="LabPulse" version="1.0">

  <workflow id="WF-01" name="WeeklyDataIngestionAndGrantJoin" schedule="weekly">
    <inputs>
      <input name="universities_seed" format="json" path="data/seed_universities.json"/>
      <input name="openalex_api" type="rest" auth="mailto_or_free_key"/>
      <input name="nsf_api" type="rest" auth="none"/>
      <input name="nih_reporter_api" type="rest" auth="none"/>
    </inputs>
    <steps>
      <step order="1" module="src/etl/fetch_openalex.py">
        Fetch active CS/AI authors (&gt;=2 works in 36m) per seed institution and up to 15 recent works with reconstructed abstracts.
      </step>
      <step order="2" module="src/etl/compute_velocity.py">
        Calculate new_first_authors_24m where PI is last author; flag single-author or alphabetical-order edge cases.
      </step>
      <step order="3" module="src/etl/fetch_grants.py">
        Query NSF Awards and NIH RePORTER v2 for US-affiliated PIs; apply fuzzy name + institution matching (&gt;=0.88); retain only active grants (end_date &gt; today).
      </step>
      <step order="4" module="src/etl/validate_db.py">
        Assert zero duplicate professor_ids, 100% valid DOI format on stored papers, and export summary stats to data/etl_report.json.
      </step>
    </steps>
    <outputs>
      <output path="data/labpulse.db" format="sqlite"/>
      <output path="data/etl_report.json" format="json"/>
    </outputs>
  </workflow>

  <workflow id="WF-02" name="OnlineHybridRetrievalAndScoring" sla_p95_ms="5000">
    <inputs>
      <input name="student_query" type="string" max_chars="2000"/>
      <input name="region_filter" type="enum" values="ALL,US,EU,IN"/>
      <input name="grant_only" type="boolean" default="false"/>
    </inputs>
    <steps>
      <step order="1" module="src/retrieval/encoder.py">
        Encode student_query using allenai/specter2_adhoc_query into L2-normalized float32 vector.
      </step>
      <step order="2" module="src/retrieval/hybrid.py">
        Run cosine top-100 on embeddings.npy and lexical top-100 on BM25; aggregate paper scores to professor level (max + mean top-2) and fuse via RRF (k=60).
      </step>
      <step order="3" module="src/ranking/scorer.py">
        Combine RRF_norm, GrantRunway_norm, and NewAuthorVelocity_norm; re-normalize weights when grant_coverage_scope == OUT_OF_SCOPE.
      </step>
      <step order="4" module="src/api/telemetry.py">
        Log anonymized query latency and top-5 IDs; return Top-10 Auditable Fit Cards with verbatim DOI URLs and grant IDs.
      </step>
    </steps>
  </workflow>

  <workflow id="WF-03" name="OfflineEvalGate" trigger="pre_release">
    <inputs>
      <input name="gold_standard_subset" source="niharshah/goldstandard-reviewer-paper-match"/>
    </inputs>
    <steps>
      <step order="1" module="eval/run_benchmark.py">
        Evaluate BM25-only, SPECTER2-only, and Hybrid RRF on pairwise ordering error rate (easy vs. hard pairs) and p95 latency.
      </step>
      <step order="2" module="eval/run_benchmark.py">
        Write metrics table to eval/results.json and fail CI/check if Hybrid RRF underperforms naive keyword baseline without explanation.
      </step>
    </steps>
  </workflow>

  <workflow id="WF-04" name="RealUserTelemetryAndIteration" trigger="post_launch">
    <steps>
      <step order="1" module="scripts/audit_telemetry.py">
        Compute total sessions, Precision@5 (shortlist + copy_hook rate), and frequency breakdown of not_relevant reasons.
      </step>
      <step order="2" module="manual_product_decision">
        Identify top 1-2 systematic failure modes, implement targeted v1.1 fix, and log before/after deltas for founder memo.
      </step>
    </steps>
  </workflow>

</workflows>
```

---

## 3. Iterative Agile-Research SDLC

LabPulse follows a **6-phase, 14-day iterative SDLC** designed so every phase ends with a runnable artifact, automated test pass, and clean GitHub milestone tag:

| Phase | Days | Focus | Exit Gate / Artifact | Git Tag |
| :--- | :--- | :--- | :--- | :--- |
| **Phase 0: Spec & Repo Freeze** | Day 1 | Folder setup, SRS commit, seed 50 universities, schema migration script. | Repo live on GitHub; `pytest` runs green on empty schema. | `v0.0-init` |
| **Phase 1: Data & Grant ETL** | Days 2–4 | OpenAlex ingestion, abstract reconstruction, NSF/NIH grant join, author velocity. | `data/etl_report.json` confirms >= 3,000 PIs and valid DOIs. | `v0.1-etl` |
| **Phase 2: Retrieval & Eval Gate** | Days 5–7 | `SPECTER2` batch encoding (Colab T4), BM25 + RRF ranker, offline benchmark. | `eval/results.json` logged; p95 latency < 5s verified. | `v0.2-eval` |
| **Phase 3: UI, Telemetry & Deploy** | Days 8–10 | FastAPI + clean frontend (Streamlit or Next.js), Fit Cards, feedback DB, free deploy. | Public HTTPS URL live; 1-click feedback writes to DB. | `v1.0-launch` |
| **Phase 4: Real Users & Iteration** | Days 11–13 | Acquire 15–30 real student applicants, audit rejection tags, ship 1 measurable fix. | `docs/TELEMETRY_AUDIT.md` with before/after numbers. | `v1.1-iter` |
| **Phase 5: Product Memo & Email** | Day 14 | 1-page AIRA product teardown + < 180-word email to `dk@ambitio.in`. | Clean README, live demo verified, email sent. | `v1.1-final` |

---

## 4. Risk Register & Mitigations

| Risk | Likelihood | Impact | Concrete Mitigation |
| :--- | :--- | :--- | :--- |
| **OpenAlex rate limits or missing abstracts** | Medium | High | Use free OpenAlex API key + exponential backoff; skip works without `abstract_inverted_index` rather than fabricating summaries. |
| **PI name collisions in NSF/NIH grant matching** | High | Medium | Require both normalized last+first name match AND institution fuzzy match >= 0.88; store `match_confidence` and show exact Grant ID for user verification. |
| **Non-US professors unfairly penalized** | High | High | Track `grant_coverage_scope = OUT_OF_SCOPE` and re-normalize weights across RRF + NewAuthorVelocity; display transparent neutral badge. |
| **Slow cold-start on free hosting** | Medium | Medium | Pre-load `embeddings.npy` (~150 MB) and `SPECTER2` model once at container startup; cache quantized `int8` or `float16` if RAM tightens. |
| **Low user sample size before hiring closes** | Medium | High | Launch v1.0 by Day 10; post free audited shortlist offers in college MS/PhD prep WhatsApp/Discord groups, LinkedIn, and r/gradadmissions immediately. |
