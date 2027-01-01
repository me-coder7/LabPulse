"""Hugging Face Spaces entrypoint launching LabPulse FastAPI + built React SPA."""

from __future__ import annotations

import os
from pathlib import Path
import sys

import uvicorn

_ROOT = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from scripts.download_artifacts import ensure_artifacts


def main() -> None:
    """Download/verify artifacts and serve FastAPI + frontend/dist on port 7860."""
    ensure_artifacts(build_bm25=True)
    port = int(os.environ.get("PORT", "7860"))
    uvicorn.run("src.api.main:app", host="0.0.0.0", port=port)


if __name__ == "__main__":
    main()
