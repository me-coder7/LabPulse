"""Lightweight OpenAlex REST API client with polite pool and retry backoff."""

from __future__ import annotations

import os
from pathlib import Path
import time
from typing import Any

import requests

OPENALEX_BASE_URL = "https://api.openalex.org"


def load_env_vars(env_path: str | Path = ".env") -> dict[str, str]:
    """Read key=value pairs from .env if present, letting os.environ win."""
    merged: dict[str, str] = {}
    path = Path(env_path)
    if path.is_file():
        for raw_line in path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and value:
                merged[key] = value
    for key, value in os.environ.items():
        if value:
            merged[key] = value
    return merged


def reconstruct_abstract(inverted_index: dict[str, list[int]] | None) -> str:
    """Reconstruct plaintext abstract from an OpenAlex abstract_inverted_index."""
    if not inverted_index or not isinstance(inverted_index, dict):
        return ""
    pairs: list[tuple[int, str]] = []
    for word, positions in inverted_index.items():
        if not isinstance(word, str) or not isinstance(positions, list):
            continue
        cleaned = word.strip()
        if not cleaned:
            continue
        for pos in positions:
            if isinstance(pos, int) and pos >= 0:
                pairs.append((pos, cleaned))
    if not pairs:
        return ""
    pairs.sort(key=lambda item: item[0])
    return " ".join(word for _, word in pairs)


class OpenAlexClient:
    """Minimal synchronous OpenAlex API client with rate-limit backoff."""

    def __init__(
        self,
        email: str | None = None,
        api_key: str | None = None,
        timeout: float = 20.0,
        max_retries: int = 4,
        backoff_base: float = 1.0,
        env_path: str | Path = ".env",
        session: requests.Session | None = None,
    ) -> None:
        env = load_env_vars(env_path)
        self.email = (email if email is not None else env.get("OPENALEX_EMAIL", "")).strip() or None
        self.api_key = (api_key if api_key is not None else env.get("OPENALEX_API_KEY", "")).strip() or None
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff_base = backoff_base
        self._owns_session = session is None
        self.session = session or requests.Session()
        user_agent = f"LabPulse/1.0 (mailto:{self.email})" if self.email else "LabPulse/1.0"
        self.session.headers.update({"User-Agent": user_agent, "Accept": "application/json"})

    def get(self, endpoint: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """Execute a GET request against OpenAlex with exponential backoff on 429/5xx."""
        url = endpoint if endpoint.startswith("http") else f"{OPENALEX_BASE_URL}/{endpoint.lstrip('/')}"
        req_params: dict[str, Any] = dict(params or {})
        if self.email and "mailto" not in req_params:
            req_params["mailto"] = self.email
        if self.api_key and "api_key" not in req_params:
            req_params["api_key"] = self.api_key

        for attempt in range(self.max_retries + 1):
            try:
                response = self.session.get(url, params=req_params, timeout=self.timeout)
            except (requests.Timeout, requests.ConnectionError):
                if attempt >= self.max_retries:
                    raise
                time.sleep(self.backoff_base * (2**attempt))
                continue

            if response.status_code == 429 or 500 <= response.status_code < 600:
                if attempt >= self.max_retries:
                    response.raise_for_status()
                retry_after = response.headers.get("Retry-After", "")
                delay = float(retry_after) if retry_after.isdigit() else self.backoff_base * (2**attempt)
                time.sleep(max(delay, self.backoff_base * (2**attempt)))
                continue

            response.raise_for_status()
            return response.json()

        raise RuntimeError(f"OpenAlex request exhausted retries for {url}")

    def close(self) -> None:
        """Close the underlying HTTP session if owned by this client."""
        if self._owns_session:
            self.session.close()

    def __enter__(self) -> OpenAlexClient:
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()
