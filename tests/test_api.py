"""Offline FastAPI and telemetry persistence tests using TestClient."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient
import numpy as np
import pytest

from src.api.main import LabPulseEngine, create_app
from src.api.telemetry import VALID_REJECT_REASONS, build_outreach_hook
from src.db.schema import get_connection, init_db


class _FakeEncoder:
    def encode(self, text: str) -> np.ndarray:
        return np.array([0.95, 0.31, 0.0], dtype=np.float32)


def _setup_test_engine(tmp_path: Path) -> tuple[LabPulseEngine, Path]:
    db_path = tmp_path / "api_test.db"
    emb_path = tmp_path / "embeddings.npy"
    bm25_path = tmp_path / "bm25.pkl"
    etl_path = tmp_path / "etl_report.json"
    eval_path = tmp_path / "results.json"

    init_db(db_path)
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute(
                "INSERT INTO professors VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);",
                ("P_US", "Ada Funded", "MIT", "US", "https://openalex.org/P_US", 8, "US_FEDERAL_CHECKED", 24.0, "2027-01-01T00:00:00Z"),
            )
            conn.execute(
                "INSERT INTO professors VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);",
                ("P_EU", "Alan Europe", "University of Oxford", "GB", "https://openalex.org/P_EU", 6, "OUT_OF_SCOPE", None, "2027-01-01T00:00:00Z"),
            )
            conn.execute(
                "INSERT INTO papers VALUES (?, ?, ?, ?, ?, ?, ?, ?);",
                ("W1", "P_US", "https://doi.org/10.1000/w1", "Diffusion Policy for Robotics", "Diffusion visuomotor robotic policy.", 2026, 1, 0),
            )
            conn.execute(
                "INSERT INTO papers VALUES (?, ?, ?, ?, ?, ?, ?, ?);",
                ("W2", "P_EU", "https://doi.org/10.1000/w2", "Equivariant Flow Matching", "Flow matching diffusion proteins.", 2026, 1, 1),
            )
            conn.execute(
                "INSERT INTO grants VALUES (?, ?, ?, ?, ?, ?, ?);",
                ("2500001", "P_US", "NSF", "Robot Diffusion Grant", 500000.0, "2029-01-01", 0.99),
            )
    finally:
        conn.close()

    np.save(emb_path, np.array([[0.95, 0.31, 0.0], [0.92, 0.39, 0.0]], dtype=np.float32))
    etl_path.write_text('{"total_professors": 2, "total_papers": 2}', encoding="utf-8")
    eval_path.write_text('{"strategies": {}}', encoding="utf-8")

    engine = LabPulseEngine(
        db_path=db_path, embeddings_path=emb_path, bm25_path=bm25_path,
        etl_report_path=etl_path, eval_results_path=eval_path, encoder=_FakeEncoder(),
    )
    return engine, db_path


def test_api_health_match_and_feedback_persistence(tmp_path: Path) -> None:
    """Verify /api/health, /api/match Fit Cards + query_logs, and /api/feedback persistence."""
    engine, db_path = _setup_test_engine(tmp_path)
    app = create_app(engine=engine)

    with TestClient(app) as client:
        h = client.get("/api/health")
        assert h.status_code == 200
        assert h.json()["professors_count"] == 2
        assert h.json()["embeddings_shape"] == [2, 3]

        m = client.post("/api/match", json={
            "query": "diffusion visuomotor policy robotics",
            "region_filter": "ALL",
            "grant_only": False,
            "top_k": 5,
        })
        assert m.status_code == 200
        body = m.json()
        assert body["query_id"]
        assert len(body["results"]) == 2
        cards = {c["professor_id"]: c for c in body["results"]}
        assert "NSF 2500001" in cards["P_US"]["grant_badge"]
        assert cards["P_EU"]["grant_badge"] == "Grant data not in NSF/NIH scope — verify lab page"
        assert "Dear Prof." in cards["P_US"]["outreach_hook"]

        # Region + grant_only filter test
        eu_only = client.post("/api/match", json={"query": "flow matching diffusion", "region_filter": "EU"}).json()
        assert [c["professor_id"] for c in eu_only["results"]] == ["P_EU"]
        grant_only = client.post("/api/match", json={"query": "diffusion", "grant_only": True}).json()
        assert [c["professor_id"] for c in grant_only["results"]] == ["P_US"]

        # Valid shortlist feedback
        fb1 = client.post("/api/feedback", json={
            "query_id": body["query_id"],
            "professor_id": "P_US",
            "rank_position": 1,
            "action": "shortlist",
        })
        assert fb1.status_code == 200

        # Valid not_relevant feedback with Wrong Affiliation
        fb2 = client.post("/api/feedback", json={
            "query_id": body["query_id"],
            "professor_id": "P_EU",
            "rank_position": 2,
            "action": "not_relevant",
            "reject_reason": "Wrong Affiliation",
        })
        assert fb2.status_code == 200

        # Invalid reject_reason -> 422; unknown query_id -> 404
        bad_reason = client.post("/api/feedback", json={
            "query_id": body["query_id"], "professor_id": "P_US", "rank_position": 1,
            "action": "not_relevant", "reject_reason": "Invalid Reason",
        })
        assert bad_reason.status_code == 422
        missing_q = client.post("/api/feedback", json={
            "query_id": "no-such-query", "professor_id": "P_US", "rank_position": 1, "action": "shortlist",
        })
        assert missing_q.status_code == 404

    conn = get_connection(db_path)
    try:
        q_rows = conn.execute("SELECT * FROM query_logs;").fetchall()
        f_rows = conn.execute("SELECT * FROM feedback_events ORDER BY rowid;").fetchall()
    finally:
        conn.close()

    assert len(q_rows) == 3
    assert len(json.loads(q_rows[0]["top5_professor_ids"])) == 2
    assert len(f_rows) == 2
    assert f_rows[1]["reject_reason"] == "Wrong Affiliation"
    assert "Wrong Affiliation" in VALID_REJECT_REASONS


def test_outreach_hook_handles_empty_papers() -> None:
    """Verify outreach hook falls back cleanly without papers."""
    hook = build_outreach_hook("Jane Doe", [], "graph neural networks")
    assert "Dear Prof. Doe" in hook
    assert "graph" in hook


def test_hf_telemetry_jsonl_backup_restore_and_silent_failures(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify JSONL append, non-blocking HF upload, startup restore, and silent sync errors."""
    import sys
    import types
    import src.api.telemetry as telemetry_mod

    db1 = tmp_path / "run1.db"
    jsonl1 = tmp_path / "run1.jsonl"
    init_db(db1)
    conn = get_connection(db1)
    try:
        with conn:
            conn.execute(
                "INSERT INTO professors VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);",
                ("P1", "Ada Lovelace", "MIT", "US", "https://openalex.org/P1", 4, "US_FEDERAL_CHECKED", 12.0, "2027-01-01T00:00:00Z"),
            )
    finally:
        conn.close()

    uploads: list[dict] = []

    class _FakeHfApi:
        def __init__(self, token: str | None = None) -> None:
            self.token = token

        def upload_file(self, **kwargs) -> None:
            uploads.append(kwargs)

    fake_hub = types.SimpleNamespace(HfApi=_FakeHfApi, hf_hub_download=lambda **kwargs: str(jsonl1))
    monkeypatch.setitem(sys.modules, "huggingface_hub", fake_hub)
    monkeypatch.setenv("HF_TELEMETRY_REPO", "user/labpulse-telemetry-private")
    monkeypatch.setenv("HF_TOKEN", "hf_secret_test_token")
    telemetry_mod.restore_telemetry_backup(db_path=db1, jsonl_path=jsonl1)

    qid = telemetry_mod.log_query(
        db_path=db1, session_id="sess_1", query_text_len=42, region_filter="US",
        latency_ms=123.4, top5_professor_ids=["P1"], jsonl_path=jsonl1,
    )
    if telemetry_mod._LAST_UPLOAD_THREAD is not None:
        telemetry_mod._LAST_UPLOAD_THREAD.join(timeout=2.0)
    telemetry_mod.log_feedback(
        db_path=db1, query_id=qid, professor_id="P1", rank_position=1,
        action="shortlist", jsonl_path=jsonl1,
    )
    if telemetry_mod._LAST_UPLOAD_THREAD is not None:
        telemetry_mod._LAST_UPLOAD_THREAD.join(timeout=2.0)

    assert len(uploads) == 2
    assert uploads[-1]["repo_id"] == "user/labpulse-telemetry-private"
    assert uploads[-1]["repo_type"] == "dataset"
    assert jsonl1.is_file()
    q_rec, f_rec = telemetry_mod.read_jsonl_telemetry(jsonl1)
    assert len(q_rec) == 1 and len(f_rec) == 1

    # Simulate container restart on a fresh SQLite DB: startup pulls JSONL and restores counts.
    db2 = tmp_path / "restart.db"
    jsonl2 = tmp_path / "restart.jsonl"
    init_db(db2)
    conn2 = get_connection(db2)
    try:
        with conn2:
            conn2.execute(
                "INSERT INTO professors VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?);",
                ("P1", "Ada Lovelace", "MIT", "US", "https://openalex.org/P1", 4, "US_FEDERAL_CHECKED", 12.0, "2027-01-01T00:00:00Z"),
            )
    finally:
        conn2.close()

    restored = telemetry_mod.restore_telemetry_backup(db_path=db2, jsonl_path=jsonl2)
    assert restored == {"restored_queries": 1, "restored_feedback": 1}

    # Failing upload or download must fail silently without ever breaking queries/feedback.
    class _FailingHfApi:
        def __init__(self, token: str | None = None) -> None:
            pass

        def upload_file(self, **kwargs) -> None:
            raise RuntimeError("HF hub unreachable")

    def _failing_download(**kwargs) -> str:
        raise RuntimeError("HF download failed")

    monkeypatch.setitem(sys.modules, "huggingface_hub", types.SimpleNamespace(HfApi=_FailingHfApi, hf_hub_download=_failing_download))
    assert telemetry_mod.restore_telemetry_backup(db_path=db2, jsonl_path=jsonl2) == {"restored_queries": 0, "restored_feedback": 0}
    qid2 = telemetry_mod.log_query(db_path=db2, session_id="sess_2", query_text_len=15, latency_ms=50.0, jsonl_path=jsonl2)
    if telemetry_mod._LAST_UPLOAD_THREAD is not None:
        telemetry_mod._LAST_UPLOAD_THREAD.join(timeout=2.0)
    assert qid2


def test_spa_serving_and_api_404_isolation(tmp_path: Path) -> None:
    """Verify FastAPI serves Vite index.html + assets at / while preserving 404 on unknown /api/* routes."""
    engine, _ = _setup_test_engine(tmp_path)
    dist_dir = tmp_path / "dist"
    (dist_dir / "assets").mkdir(parents=True)
    (dist_dir / "index.html").write_text("<html><body>LabPulse SPA</body></html>", encoding="utf-8")
    (dist_dir / "assets" / "app.js").write_text("console.log('ok');", encoding="utf-8")

    app = create_app(engine=engine, frontend_dist=dist_dir)
    with TestClient(app) as client:
        root = client.get("/")
        assert root.status_code == 200
        assert "LabPulse SPA" in root.text

        asset = client.get("/assets/app.js")
        assert asset.status_code == 200
        assert "console.log" in asset.text

        spa_route = client.get("/shortlist")
        assert spa_route.status_code == 200
        assert "LabPulse SPA" in spa_route.text

        api_missing = client.get("/api/does-not-exist")
        assert api_missing.status_code == 404
        assert api_missing.json()["detail"] == "API route not found."
