"""Export papers JSONL, batch-encode with SPECTER2 (CUDA/CPU), and sync row indices."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np
import torch

from src.retrieval.encoder import BASE_MODEL_ID, CORPUS_ADAPTER_ID, l2_normalize, load_specter2_model

DEFAULT_DB_PATH = Path("data") / "labpulse.db"
DEFAULT_JSONL_PATH = Path("data") / "raw" / "papers_to_encode.jsonl"
DEFAULT_EMBEDDINGS_PATH = Path("data") / "embeddings.npy"
DEFAULT_IDS_PATH = Path("data") / "raw" / "embedding_paper_ids.json"


def export_jsonl(
    db_path: Path = DEFAULT_DB_PATH,
    output_jsonl: Path = DEFAULT_JSONL_PATH,
    limit: int | None = None,
) -> dict[str, Any]:
    """Export (paper_id, title, abstract) from SQLite to JSONL for Colab/batch encoding."""
    from src.db.schema import get_connection

    conn = get_connection(db_path)
    try:
        sql = "SELECT paper_id, title, abstract FROM papers ORDER BY paper_id"
        params: tuple[Any, ...] = ()
        if limit is not None:
            sql += " LIMIT ?"
            params = (limit,)
        rows = conn.execute(sql, params).fetchall()
    finally:
        conn.close()

    output_jsonl.parent.mkdir(parents=True, exist_ok=True)
    with output_jsonl.open("w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps({
                "paper_id": r["paper_id"],
                "title": r["title"],
                "abstract": r["abstract"] or "",
            }) + "\n")
    return {"exported_count": len(rows), "output_path": str(output_jsonl)}


def _load_records(jsonl_path: Path, db_path: Path, limit: int | None) -> list[dict[str, str]]:
    if jsonl_path.is_file():
        records: list[dict[str, str]] = []
        with jsonl_path.open("r", encoding="utf-8") as fh:
            for line_no, raw_line in enumerate(fh, start=1):
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError as exc:
                    raise ValueError(f"Malformed JSON in {jsonl_path} at line {line_no}: {exc}") from exc
                if limit is not None and len(records) >= limit:
                    break
        return records
    from src.db.schema import get_connection

    conn = get_connection(db_path)
    try:
        sql = "SELECT paper_id, title, abstract FROM papers ORDER BY paper_id"
        rows = conn.execute(sql + (" LIMIT ?" if limit is not None else ""), (limit,) if limit is not None else ()).fetchall()
    finally:
        conn.close()
    return [{"paper_id": r["paper_id"], "title": r["title"], "abstract": r["abstract"] or ""} for r in rows]


def encode_corpus(
    input_jsonl: Path = DEFAULT_JSONL_PATH,
    db_path: Path = DEFAULT_DB_PATH,
    output_npy: Path = DEFAULT_EMBEDDINGS_PATH,
    output_ids: Path = DEFAULT_IDS_PATH,
    batch_size: int = 64,
    max_length: int = 512,
    device: str | None = None,
    limit: int | None = None,
) -> dict[str, Any]:
    """Encode paper title+abstract corpus into L2-normalized float32 embeddings.npy."""
    records = _load_records(input_jsonl, db_path, limit)
    if not records:
        raise ValueError("No paper records found to encode.")

    resolved_device = device or ("cuda" if torch.cuda.is_available() else "cpu")
    tokenizer, model = load_specter2_model(
        BASE_MODEL_ID, CORPUS_ADAPTER_ID, load_as="proximity", device=resolved_device
    )

    texts = [f"{r['title']}{tokenizer.sep_token}{r.get('abstract', '')}" for r in records]
    paper_ids = [r["paper_id"] for r in records]
    chunks: list[np.ndarray] = []

    for start in range(0, len(texts), batch_size):
        batch_texts = texts[start : start + batch_size]
        encoded = tokenizer(
            batch_texts, padding=True, truncation=True, max_length=max_length, return_tensors="pt"
        )
        encoded = {k: v.to(resolved_device) for k, v in encoded.items()}
        with torch.inference_mode():
            if resolved_device.startswith("cuda"):
                with torch.autocast(device_type="cuda", dtype=torch.float16):
                    outputs = model(**encoded)
            else:
                outputs = model(**encoded)
            cls_vecs = outputs.last_hidden_state[:, 0, :].detach().cpu().numpy()
        chunks.append(l2_normalize(cls_vecs))

    embeddings = np.vstack(chunks).astype(np.float32)
    output_npy.parent.mkdir(parents=True, exist_ok=True)
    output_ids.parent.mkdir(parents=True, exist_ok=True)
    np.save(output_npy, embeddings)
    output_ids.write_text(json.dumps(paper_ids), encoding="utf-8")
    return {
        "encoded_count": len(paper_ids),
        "shape": list(embeddings.shape),
        "dtype": str(embeddings.dtype),
        "device": resolved_device,
        "embeddings_path": str(output_npy),
        "ids_path": str(output_ids),
    }


def sync_db(
    db_path: Path = DEFAULT_DB_PATH,
    ids_path: Path = DEFAULT_IDS_PATH,
    embeddings_path: Path = DEFAULT_EMBEDDINGS_PATH,
) -> dict[str, Any]:
    """Map ordered embedding_paper_ids.json indices into papers.embedding_row_idx."""
    from src.db.schema import get_connection

    paper_ids: list[str] = json.loads(ids_path.read_text(encoding="utf-8"))
    if embeddings_path.is_file():
        shape = np.load(embeddings_path, mmap_mode="r").shape
        if shape[0] != len(paper_ids):
            raise ValueError(f"Row mismatch: {embeddings_path} has {shape[0]} rows vs {len(paper_ids)} IDs.")

    updates = [(idx, pid) for idx, pid in enumerate(paper_ids)]
    conn = get_connection(db_path)
    try:
        with conn:
            conn.execute("UPDATE papers SET embedding_row_idx = NULL;")
            conn.executemany("UPDATE papers SET embedding_row_idx = ? WHERE paper_id = ?;", updates)
        synced = conn.execute("SELECT COUNT(*) FROM papers WHERE embedding_row_idx IS NOT NULL;").fetchone()[0]
    finally:
        conn.close()
    return {"ids_loaded": len(paper_ids), "db_rows_synced": synced}


def main() -> None:
    """CLI entrypoint for exporting JSONL, encoding embeddings, and syncing SQLite."""
    p = argparse.ArgumentParser(description="SPECTER2 corpus export, batch encoding, and DB sync.")
    p.add_argument("--export-jsonl", action="store_true")
    p.add_argument("--encode", action="store_true")
    p.add_argument("--sync-db", action="store_true")
    p.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    p.add_argument("--input-jsonl", type=Path, default=DEFAULT_JSONL_PATH)
    p.add_argument("--output-npy", type=Path, default=DEFAULT_EMBEDDINGS_PATH)
    p.add_argument("--output-ids", type=Path, default=DEFAULT_IDS_PATH)
    p.add_argument("--batch-size", type=int, default=64)
    p.add_argument("--max-length", type=int, default=512)
    p.add_argument("--device", default=None)
    p.add_argument("--limit", type=int, default=None)
    a = p.parse_args()
    if a.export_jsonl:
        print(json.dumps(export_jsonl(a.db, a.input_jsonl, a.limit), indent=2))
    if a.encode:
        print(json.dumps(encode_corpus(a.input_jsonl, a.db, a.output_npy, a.output_ids, a.batch_size, a.max_length, a.device, a.limit), indent=2))
    if a.sync_db:
        print(json.dumps(sync_db(a.db, a.output_ids, a.output_npy), indent=2))
    if not (a.export_jsonl or a.encode or a.sync_db):
        p.print_help()


if __name__ == "__main__":
    main()
