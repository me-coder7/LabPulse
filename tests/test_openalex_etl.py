"""Offline unit tests for OpenAlex client and ETL ingestion."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from src.db.schema import get_connection
from src.etl.fetch_openalex import run_etl
from src.etl.openalex_client import OpenAlexClient, OpenAlexRateLimitError, reconstruct_abstract


def test_reconstruct_abstract_handles_valid_and_empty_inputs() -> None:
    """Verify inverted-index abstract reconstruction and empty/None handling."""
    inverted = {
        "Method-level": [0],
        "retrieval": [1, 4],
        "beats": [2],
        "keyword": [3],
        "baselines.": [5],
    }
    assert reconstruct_abstract(inverted) == "Method-level retrieval beats keyword retrieval baselines."
    assert reconstruct_abstract({}) == ""
    assert reconstruct_abstract(None) == ""


def test_openalex_client_retries_on_rate_limit_and_server_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify exponential backoff on 429 and 5xx plus polite-pool headers/params."""
    sleep_calls: list[float] = []
    monkeypatch.setattr("src.etl.openalex_client.time.sleep", lambda s: sleep_calls.append(s))

    resp_429 = MagicMock(status_code=429, headers={"Retry-After": "1"})
    resp_503 = MagicMock(status_code=503, headers={})
    resp_200 = MagicMock(status_code=200, headers={})
    resp_200.json.return_value = {"results": [{"id": "https://openalex.org/I1"}]}

    session = MagicMock()
    session.headers = {}
    session.get.side_effect = [resp_429, resp_503, resp_200]

    client = OpenAlexClient(
        email="tester@example.com",
        api_key="test-key",
        backoff_base=0.5,
        max_retries=3,
        session=session,
    )
    data = client.get("institutions", params={"search": "MIT"})

    assert data == {"results": [{"id": "https://openalex.org/I1"}]}
    assert session.get.call_count == 3
    assert sleep_calls == [1.0, 1.0]
    assert "mailto:tester@example.com" in session.headers["User-Agent"]
    sent_params = session.get.call_args.kwargs["params"]
    assert sent_params["mailto"] == "tester@example.com"
    assert sent_params["api_key"] == "test-key"


def test_openalex_client_fails_fast_on_large_retry_after(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify daily budget 429 with huge Retry-After raises immediately without sleeping."""
    monkeypatch.setattr("src.etl.openalex_client.time.sleep", lambda _: pytest.fail("Should not sleep"))
    session = MagicMock()
    session.headers = {}
    session.get.return_value = MagicMock(status_code=429, headers={"Retry-After": "20188"})

    client = OpenAlexClient(max_retry_wait=30.0, session=session)
    with pytest.raises(OpenAlexRateLimitError):
        client.get("institutions", params={"search": "MIT"})


class _FakeOpenAlexClient:
    """Deterministic offline mock for OpenAlex API endpoints."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def get(self, endpoint: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        params = params or {}
        self.calls.append((endpoint, params))

        if endpoint == "institutions":
            search = params.get("search", "")
            if "MIT" in search:
                return {"results": [{"id": "https://openalex.org/I100", "display_name": "MIT", "country_code": "US", "type": "education"}]}
            return {"results": [{"id": "https://openalex.org/I200", "display_name": "Oxford", "country_code": "GB", "type": "education"}]}

        if endpoint == "authors":
            flt = params.get("filter", "")
            if "I100" in flt:
                return {
                    "results": [
                        {
                            "id": "https://openalex.org/A101",
                            "display_name": "Ada Researcher",
                            "topics": [{"field": {"id": "https://openalex.org/fields/17"}}],
                            "last_known_institutions": [{"id": "https://openalex.org/I100", "type": "education", "lineage": ["https://openalex.org/I100"]}],
                            "counts_by_year": [{"year": 2025, "works_count": 5}],
                        },
                        {
                            "id": "https://openalex.org/A102",
                            "display_name": "Bio Prof",
                            "topics": [{"field": {"id": "https://openalex.org/fields/27"}}],
                            "last_known_institutions": [{"id": "https://openalex.org/I100", "type": "education", "lineage": ["https://openalex.org/I100"]}],
                            "counts_by_year": [{"year": 2025, "works_count": 10}],
                        },
                        {
                            "id": "https://openalex.org/A103",
                            "display_name": "Visiting Prof",
                            "topics": [{"field": {"id": "https://openalex.org/fields/17"}}],
                            "last_known_institutions": [
                                {"id": "https://openalex.org/I999", "type": "education", "lineage": ["https://openalex.org/I999"]},
                                {"id": "https://openalex.org/I100", "type": "education", "lineage": ["https://openalex.org/I100"]},
                            ],
                            "counts_by_year": [{"year": 2025, "works_count": 6}],
                        },
                    ]
                }
            return {
                "results": [
                    {
                        "id": "https://openalex.org/A201",
                        "display_name": "Alan Vision",
                        "topics": [{"field": {"id": "https://openalex.org/fields/17"}}],
                        "last_known_institutions": [{"id": "https://openalex.org/I200", "type": "education", "lineage": ["https://openalex.org/I200"]}],
                        "counts_by_year": [{"year": 2025, "works_count": 4}],
                    },
                    {
                        "id": "https://openalex.org/A202",
                        "display_name": "Grace Systems",
                        "topics": [{"field": {"id": "https://openalex.org/fields/17"}}],
                        "last_known_institutions": [{"id": "https://openalex.org/I200", "type": "education", "lineage": ["https://openalex.org/I200"]}],
                        "counts_by_year": [{"year": 2025, "works_count": 3}],
                    },
                ]
            }

        if endpoint == "works":
            flt = params.get("filter", "")
            works_by_author = {
                "A101": [
                    {
                        "id": "https://openalex.org/W1",
                        "doi": "https://doi.org/10.1000/p1",
                        "title": "Sparse Retrieval",
                        "publication_year": 2025,
                        "abstract_inverted_index": {"Sparse": [0], "retrieval": [1]},
                        "authorships": [{"author": {"id": "https://openalex.org/A9"}}, {"author": {"id": "https://openalex.org/A101"}}],
                    },
                    {
                        "id": "https://openalex.org/W2",
                        "doi": "https://doi.org/10.1000/p2",
                        "title": "Dense Retrieval",
                        "publication_year": 2026,
                        "abstract_inverted_index": {"Dense": [0], "vectors": [1]},
                        "authorships": [{"author": {"id": "https://openalex.org/A101"}}],
                    },
                    {
                        "id": "https://openalex.org/W3",
                        "doi": None,
                        "title": "Missing DOI",
                        "publication_year": 2025,
                        "abstract_inverted_index": {"Skip": [0]},
                        "authorships": [{"author": {"id": "https://openalex.org/A101"}}],
                    },
                    {
                        "id": "https://openalex.org/W4",
                        "doi": "https://doi.org/10.1000/p4",
                        "title": "Missing Abstract",
                        "publication_year": 2025,
                        "abstract_inverted_index": None,
                        "authorships": [{"author": {"id": "https://openalex.org/A101"}}],
                    },
                ],
                "A201": [
                    {
                        "id": "https://openalex.org/W5",
                        "doi": "https://doi.org/10.1000/p5",
                        "title": "Only One Valid Paper",
                        "publication_year": 2025,
                        "abstract_inverted_index": {"Single": [0], "paper": [1]},
                        "authorships": [{"author": {"id": "https://openalex.org/A201"}}],
                    }
                ],
                "A202": [
                    {
                        "id": "https://openalex.org/W6",
                        "doi": "https://doi.org/10.1000/p6",
                        "title": "Distributed ML",
                        "publication_year": 2025,
                        "abstract_inverted_index": {"Distributed": [0], "training": [1]},
                        "authorships": [{"author": {"id": "https://openalex.org/A202"}}],
                    },
                    {
                        "id": "https://openalex.org/W7",
                        "doi": "https://doi.org/10.1000/p7",
                        "title": "Compiler Kernels",
                        "publication_year": 2026,
                        "abstract_inverted_index": {"Kernel": [0], "fusion": [1]},
                        "authorships": [{"author": {"id": "https://openalex.org/A202"}}],
                    },
                ],
            }
            matched = []
            for aid, items in works_by_author.items():
                if aid in flt:
                    matched.extend(items)
            return {"results": matched}
        raise ValueError(f"Unexpected endpoint: {endpoint}")


def test_run_etl_upsert_idempotency_and_skip_rules(tmp_path: Path) -> None:
    """Verify idempotent upserts, non-fabrication skips, and checkpoint resumption."""
    seed_path = tmp_path / "seed.json"
    seed_path.write_text(
        json.dumps([
            {"name": "MIT", "country_code": "US", "region": "US"},
            {"name": "Oxford", "country_code": "GB", "region": "EU"},
        ]),
        encoding="utf-8",
    )
    db_path = tmp_path / "test.db"
    ckpt_path = tmp_path / "ckpt.json"
    auth_path = tmp_path / "authorships.jsonl"

    client = _FakeOpenAlexClient()
    stats1 = run_etl(
        seed_path=seed_path, db_path=db_path, checkpoint_path=ckpt_path,
        max_profs_per_uni=10, reset_checkpoint=True, workers=1,
        authorships_path=auth_path, client=client,  # type: ignore[arg-type]
    )
    assert stats1["professors_upserted"] == 2
    assert stats1["papers_upserted"] == 4
    assert stats1["skipped_missing_doi"] == 1
    assert stats1["skipped_missing_abstract"] == 1
    assert stats1["skipped_insufficient_works"] == 1

    # Re-run with reset_checkpoint=True to verify SQLite upserts stay strictly idempotent.
    stats2 = run_etl(
        seed_path=seed_path, db_path=db_path, checkpoint_path=ckpt_path,
        max_profs_per_uni=10, reset_checkpoint=True, workers=1,
        authorships_path=auth_path, client=client,  # type: ignore[arg-type]
    )
    assert stats2["professors_upserted"] == 2

    conn = get_connection(db_path)
    try:
        profs = conn.execute("SELECT * FROM professors ORDER BY professor_id;").fetchall()
        papers = conn.execute("SELECT * FROM papers ORDER BY paper_id;").fetchall()
    finally:
        conn.close()

    assert len(profs) == 2
    assert profs[0]["professor_id"] == "A101"
    assert profs[0]["grant_coverage_scope"] == "US_FEDERAL_CHECKED"
    assert profs[1]["professor_id"] == "A202"
    assert profs[1]["grant_coverage_scope"] == "OUT_OF_SCOPE"
    assert len(papers) == 4
    assert papers[0]["abstract"] == "Sparse retrieval"
    assert papers[0]["is_pi_last_author"] == 1
    assert auth_path.exists()

    # Re-run without reset to verify checkpoint skips already-completed universities.
    calls_before = len(client.calls)
    stats3 = run_etl(
        seed_path=seed_path, db_path=db_path, checkpoint_path=ckpt_path,
        max_profs_per_uni=10, reset_checkpoint=False, workers=1,
        authorships_path=auth_path, client=client,  # type: ignore[arg-type]
    )
    assert stats3["universities_skipped_checkpoint"] == 2
    assert len(client.calls) == calls_before
