"""FastAPI retrieval & telemetry service, static SPA serving, and LabPulseEngine."""

from __future__ import annotations

from collections import defaultdict
from contextlib import asynccontextmanager
import json
from pathlib import Path
import sqlite3
import time
from typing import Any, Literal
import uuid

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
import numpy as np
from pydantic import BaseModel, Field

from src.api.telemetry import build_outreach_hook, log_feedback, log_query, restore_telemetry_backup
from src.db.schema import DEFAULT_DB_PATH, get_connection, init_db
from src.ranking.scorer import country_to_region, rank_candidates
from src.retrieval.encoder import get_query_encoder
from src.retrieval.hybrid import DEFAULT_BM25_PATH, RRF_K, BM25CorpusIndex, compute_hybrid_rrf, load_or_build_bm25

DEFAULT_EMBEDDINGS_PATH = Path("data") / "embeddings.npy"
DEFAULT_ETL_REPORT_PATH = Path("data") / "etl_report.json"
DEFAULT_EVAL_RESULTS_PATH = Path("eval") / "results.json"
DEFAULT_FRONTEND_DIST = Path("frontend") / "dist"


class MatchRequest(BaseModel):
    query: str = Field(..., min_length=3, max_length=2000)
    region_filter: Literal["ALL", "US", "EU", "IN"] = "ALL"
    min_pub_year: int | None = Field(default=None, ge=2000, le=2100)
    grant_only: bool = False
    top_k: int = Field(default=10, ge=1, le=25)
    session_id: str | None = None


class FeedbackRequest(BaseModel):
    query_id: str = Field(..., min_length=1)
    professor_id: str = Field(..., min_length=1)
    rank_position: int = Field(..., ge=1, le=100)
    action: Literal["shortlist", "copy_hook", "not_relevant"]
    reject_reason: str | None = None


class LabPulseEngine:
    """In-memory retrieval, transparent scoring, Fit Card enrichment, and telemetry."""

    def __init__(
        self,
        db_path: Path = DEFAULT_DB_PATH,
        embeddings_path: Path = DEFAULT_EMBEDDINGS_PATH,
        bm25_path: Path = DEFAULT_BM25_PATH,
        etl_report_path: Path = DEFAULT_ETL_REPORT_PATH,
        eval_results_path: Path = DEFAULT_EVAL_RESULTS_PATH,
        corpus: BM25CorpusIndex | None = None,
        embeddings: np.ndarray | None = None,
        encoder: Any | None = None,
    ) -> None:
        self.db_path, self.embeddings_path, self.bm25_path = db_path, embeddings_path, bm25_path
        self.etl_report_path, self.eval_results_path = etl_report_path, eval_results_path

        init_db(db_path)
        restore_telemetry_backup(db_path=db_path)
        conn = get_connection(db_path)
        try:
            self.prof_meta: dict[str, dict[str, Any]] = {
                r["professor_id"]: dict(r) for r in conn.execute("SELECT * FROM professors;").fetchall()
            }
            self.grants_by_prof: dict[str, list[dict[str, Any]]] = defaultdict(list)
            for g in conn.execute("SELECT * FROM grants ORDER BY end_date DESC;").fetchall():
                self.grants_by_prof[g["professor_id"]].append(dict(g))
        finally:
            conn.close()

        self.max_grant_runway = max((float(m.get("active_grant_runway_months") or 0.0) for m in self.prof_meta.values()), default=0.0)
        self.max_velocity = max((int(m.get("new_first_authors_24m") or 0) for m in self.prof_meta.values()), default=0)
        self.corpus = corpus if corpus is not None else load_or_build_bm25(db_path=db_path, cache_path=bm25_path)
        if embeddings is not None:
            self.embeddings: np.ndarray | None = embeddings
        elif embeddings_path.is_file():
            self.embeddings = np.load(embeddings_path, mmap_mode="r")
        else:
            self.embeddings = None
        self.encoder = encoder if encoder is not None else get_query_encoder()

    def _eligible_professors(self, region_filter: str, grant_only: bool) -> set[str] | None:
        if region_filter == "ALL" and not grant_only:
            return None
        eligible: set[str] = set()
        for pid, meta in self.prof_meta.items():
            if region_filter != "ALL" and country_to_region(meta.get("country_code", "")) != region_filter:
                continue
            if grant_only and not (
                meta.get("grant_coverage_scope") == "US_FEDERAL_CHECKED"
                and (meta.get("active_grant_runway_months") or 0.0) > 0.0
            ):
                continue
            eligible.add(pid)
        return eligible

    def health(self) -> dict[str, Any]:
        """Return dataset counts, encoder status, and cached benchmark summary."""
        etl_report = json.loads(self.etl_report_path.read_text(encoding="utf-8")) if self.etl_report_path.is_file() else {}
        eval_results = json.loads(self.eval_results_path.read_text(encoding="utf-8")) if self.eval_results_path.is_file() else {}
        return {
            "status": "ok",
            "professors_count": len(self.prof_meta),
            "papers_count": len(self.corpus.paper_ids),
            "active_grants_count": sum(len(v) for v in self.grants_by_prof.values()),
            "embeddings_shape": list(self.embeddings.shape) if self.embeddings is not None else None,
            "encoder_loaded": self.encoder is not None,
            "etl_report": etl_report,
            "eval_results": eval_results,
        }

    def match(self, req: MatchRequest) -> dict[str, Any]:
        """Run hybrid retrieval, score Fit Cards, log query_logs, and return top-K JSON."""
        t0 = time.perf_counter()
        session_id = (req.session_id or "").strip() or str(uuid.uuid4())
        q_vec = self.encoder.encode(req.query)
        eligible = self._eligible_professors(req.region_filter, req.grant_only)
        rrf_rows = compute_hybrid_rrf(
            query_text=req.query, query_vec=q_vec, corpus=self.corpus, embeddings=self.embeddings,
            top_k_track=150, rrf_k=RRF_K, min_pub_year=req.min_pub_year, eligible_prof_ids=eligible,
        )
        ranked = rank_candidates(
            candidates=rrf_rows, prof_metadata=self.prof_meta, region_filter=req.region_filter,
            grant_only=req.grant_only, top_k=req.top_k, max_grant_runway=self.max_grant_runway,
            max_velocity=self.max_velocity,
        )

        results: list[dict[str, Any]] = []
        for card in ranked:
            pid = card["professor_id"]
            grants = self.grants_by_prof.get(pid, [])
            if card["grant_coverage_scope"] == "OUT_OF_SCOPE":
                grant_badge = "Grant data not in NSF/NIH scope — verify lab page"
            elif grants:
                grant_badge = " · ".join(f"{g['agency']} {g['grant_id']} (Ends {g['end_date']})" for g in grants[:3])
            else:
                grant_badge = "No active NSF/NIH grant matched"
            results.append({
                **card,
                "active_grants": grants[:5],
                "grant_badge": grant_badge,
                "outreach_hook": build_outreach_hook(card["name"], card.get("top_papers", []), req.query),
            })

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        query_id = log_query(
            db_path=self.db_path, session_id=session_id, query_text_len=len(req.query),
            region_filter=req.region_filter, latency_ms=latency_ms,
            top5_professor_ids=[c["professor_id"] for c in results[:5]],
        )
        return {
            "query_id": query_id, "session_id": session_id, "latency_ms": latency_ms,
            "total_candidates": len(rrf_rows), "results": results,
        }

    def record_feedback(self, req: FeedbackRequest) -> dict[str, str]:
        """Persist a feedback click into feedback_events."""
        event_id = log_feedback(
            db_path=self.db_path, query_id=req.query_id, professor_id=req.professor_id,
            rank_position=req.rank_position, action=req.action, reject_reason=req.reject_reason,
        )
        return {"status": "recorded", "event_id": event_id}


def _attach_frontend(fastapi_app: FastAPI, dist_dir: Path | None) -> None:
    if dist_dir is None or not (dist_dir / "index.html").is_file():
        return
    dist_root = dist_dir.resolve()
    assets_dir = dist_root / "assets"
    if assets_dir.is_dir():
        fastapi_app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")

    @fastapi_app.get("/{full_path:path}", include_in_schema=False)
    def serve_spa(full_path: str) -> FileResponse:
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API route not found.")
        candidate = (dist_root / full_path).resolve()
        if full_path and candidate.is_file() and candidate.is_relative_to(dist_root):
            return FileResponse(candidate)
        return FileResponse(dist_root / "index.html")


def create_app(
    engine: LabPulseEngine | None = None,
    frontend_dist: Path | None = DEFAULT_FRONTEND_DIST,
) -> FastAPI:
    """Create FastAPI application, optionally injecting a test LabPulseEngine or dist path."""
    @asynccontextmanager
    async def lifespan(fastapi_app: FastAPI):
        if getattr(fastapi_app.state, "engine", None) is None:
            fastapi_app.state.engine = LabPulseEngine()
        yield

    fastapi_app = FastAPI(title="LabPulse API", version="1.0.0", lifespan=lifespan)
    fastapi_app.state.engine = engine
    fastapi_app.add_middleware(
        CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_methods=["*"], allow_headers=["*"],
    )

    @fastapi_app.get("/api/health")
    def api_health() -> dict[str, Any]:
        return fastapi_app.state.engine.health()

    @fastapi_app.post("/api/match")
    def api_match(req: MatchRequest) -> dict[str, Any]:
        return fastapi_app.state.engine.match(req)

    @fastapi_app.post("/api/feedback")
    def api_feedback(req: FeedbackRequest) -> dict[str, str]:
        try:
            return fastapi_app.state.engine.record_feedback(req)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except sqlite3.IntegrityError as exc:
            raise HTTPException(status_code=404, detail="Unknown query_id or professor_id.") from exc

    _attach_frontend(fastapi_app, frontend_dist)
    return fastapi_app


app = create_app()
