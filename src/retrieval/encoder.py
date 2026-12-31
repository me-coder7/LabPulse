"""CPU query encoder for SPECTER2 adhoc scientific search."""

from __future__ import annotations

import argparse
import json
import time
from typing import Any

import numpy as np
import torch

BASE_MODEL_ID = "allenai/specter2_base"
CORPUS_ADAPTER_ID = "allenai/specter2"
QUERY_ADAPTER_ID = "allenai/specter2_adhoc_query"
EMBEDDING_DIM = 768


def l2_normalize(arr: np.ndarray) -> np.ndarray:
    """L2-normalize a 1D or 2D float32 array with zero-division safety."""
    vec = np.asarray(arr, dtype=np.float32)
    if vec.ndim == 1:
        norm = float(np.linalg.norm(vec))
        return vec / max(norm, 1e-12)
    norms = np.linalg.norm(vec, axis=1, keepdims=True)
    return vec / np.maximum(norms, 1e-12)


def load_specter2_model(
    model_id: str,
    adapter_id: str,
    load_as: str,
    device: str = "cpu",
) -> tuple[Any, Any]:
    """Load SPECTER2 tokenizer + AutoAdapterModel cleanly (avoids Windows symlink race)."""
    from adapters import AutoAdapterModel
    from huggingface_hub import snapshot_download
    from transformers import AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(model_id)
    adapter_dir = snapshot_download(adapter_id, max_workers=1)
    model = AutoAdapterModel.from_pretrained(model_id)
    model.load_adapter(adapter_dir, load_as=load_as, set_active=True)
    model.eval()
    model.to(device)
    return tokenizer, model


class Specter2QueryEncoder:
    """Loads allenai/specter2_base + allenai/specter2_adhoc_query once on CPU."""

    def __init__(
        self,
        model_id: str = BASE_MODEL_ID,
        adapter_id: str = QUERY_ADAPTER_ID,
        max_length: int = 512,
        tokenizer: Any | None = None,
        model: Any | None = None,
    ) -> None:
        self.model_id = model_id
        self.adapter_id = adapter_id
        self.max_length = max_length
        if tokenizer is not None and model is not None:
            self.tokenizer = tokenizer
            self.model = model
        else:
            self.tokenizer, self.model = load_specter2_model(model_id, adapter_id, load_as="adhoc_query", device="cpu")

    def encode(self, query_text: str) -> np.ndarray:
        """Encode student research profile into an L2-normalized float32 vector."""
        cleaned = (query_text or "").strip()
        if not cleaned:
            raise ValueError("Query text must not be empty.")
        encoded = self.tokenizer(
            cleaned,
            padding=True,
            truncation=True,
            max_length=self.max_length,
            return_tensors="pt",
        )
        with torch.inference_mode():
            outputs = self.model(**encoded)
            cls_vec = outputs.last_hidden_state[:, 0, :].detach().cpu().numpy()[0]
        vec = l2_normalize(cls_vec)
        if not np.all(np.isfinite(vec)):
            raise ValueError("Query encoder produced non-finite embedding values.")
        return vec


_CACHED_ENCODER: Specter2QueryEncoder | None = None


def get_query_encoder() -> Specter2QueryEncoder:
    """Return a singleton CPU Specter2QueryEncoder instance."""
    global _CACHED_ENCODER
    if _CACHED_ENCODER is None:
        _CACHED_ENCODER = Specter2QueryEncoder()
    return _CACHED_ENCODER


def encode_query(query_text: str) -> np.ndarray:
    """Convenience helper encoding a student profile with the cached CPU encoder."""
    return get_query_encoder().encode(query_text)


def main() -> None:
    """CLI entrypoint for verifying SPECTER2 query encoder loading and CPU latency."""
    parser = argparse.ArgumentParser(description="Verify SPECTER2 query encoder on CPU.")
    parser.add_argument("--smoke-test", action="store_true")
    parser.add_argument(
        "--query",
        default="Equivariant diffusion models and SE(3) flow matching for de novo protein backbone generation.",
    )
    args = parser.parse_args()
    if args.smoke_test:
        enc = get_query_encoder()
        _ = enc.encode(args.query)  # warm up
        t0 = time.perf_counter()
        vec = enc.encode(args.query)
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        print(json.dumps({
            "model_id": BASE_MODEL_ID,
            "adapter_id": QUERY_ADAPTER_ID,
            "shape": list(vec.shape),
            "dtype": str(vec.dtype),
            "l2_norm": round(float(np.linalg.norm(vec)), 6),
            "warm_cpu_latency_ms": elapsed_ms,
        }, indent=2))


if __name__ == "__main__":
    main()
