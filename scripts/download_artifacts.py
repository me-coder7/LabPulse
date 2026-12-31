"""Download or verify precomputed LabPulse DB and embeddings artifacts for deployment."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

import requests

DEFAULT_DATA_DIR = Path("data")
REQUIRED_ARTIFACTS: tuple[str, ...] = ("labpulse.db", "embeddings.npy")


def _download_url(url: str, dest: Path, timeout: float = 120.0) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest.with_suffix(dest.suffix + ".part")
    with requests.get(url, stream=True, timeout=timeout) as resp:
        resp.raise_for_status()
        with tmp_path.open("wb") as fh:
            for chunk in resp.iter_content(chunk_size=1024 * 1024):
                if chunk:
                    fh.write(chunk)
    tmp_path.replace(dest)


def ensure_artifacts(
    data_dir: Path = DEFAULT_DATA_DIR,
    hf_repo_id: str | None = None,
    force: bool = False,
) -> dict[str, str]:
    """Ensure labpulse.db and embeddings.npy exist locally, downloading if configured."""
    repo_id = (hf_repo_id if hf_repo_id is not None else os.environ.get("LABPULSE_HF_REPO_ID", "")).strip()
    url_overrides = {
        "labpulse.db": os.environ.get("LABPULSE_DB_URL", "").strip(),
        "embeddings.npy": os.environ.get("LABPULSE_EMBEDDINGS_URL", "").strip(),
    }
    status: dict[str, str] = {}

    for filename in REQUIRED_ARTIFACTS:
        dest = data_dir / filename
        if dest.is_file() and dest.stat().st_size > 0 and not force:
            status[filename] = "present"
            continue

        direct_url = url_overrides.get(filename, "")
        if direct_url:
            _download_url(direct_url, dest)
            status[filename] = "downloaded_url"
        elif repo_id:
            from huggingface_hub import hf_hub_download

            data_dir.mkdir(parents=True, exist_ok=True)
            hf_hub_download(
                repo_id=repo_id,
                repo_type="dataset",
                filename=filename,
                local_dir=str(data_dir),
            )
            status[filename] = "downloaded_hf"
        else:
            raise RuntimeError(
                f"Missing {dest}. Set LABPULSE_HF_REPO_ID or LABPULSE_DB_URL/LABPULSE_EMBEDDINGS_URL, "
                "or generate locally via ETL + encode_corpus."
            )
    return status


def main() -> None:
    """CLI entrypoint for fetching LabPulse deployment artifacts."""
    parser = argparse.ArgumentParser(description="Fetch precomputed LabPulse DB and embeddings.")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--repo-id", default=None, help="Hugging Face Dataset repo id (e.g. user/labpulse-data).")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    print(ensure_artifacts(data_dir=args.data_dir, hf_repo_id=args.repo_id, force=args.force))


if __name__ == "__main__":
    main()
