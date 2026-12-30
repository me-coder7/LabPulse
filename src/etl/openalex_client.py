"""Lightweight OpenAlex REST API client with polite pool and retry backoff."""

from __future__ import annotations

import os
from pathlib import Path
import threading
import time
from typing import Any

import requests

OPENALEX_BASE_URL = "https://api.openalex.org"


class OpenAlexRateLimitError(RuntimeError):
    """Raised when OpenAlex daily budget is exhausted (large Retry-After)."""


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
            key, value = key.strip(), value.strip().strip('"').strip("'")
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
    pairs = [
        (pos, word.strip())
        for word, positions in inverted_index.items()
        if isinstance(word, str) and word.strip() and isinstance(positions, list)
        for pos in positions
        if isinstance(pos, int) and pos >= 0
    ]
    if not pairs:
        return ""
    pairs.sort(key=lambda item: item[0])
    return " ".join(word for _, word in pairs)


class OpenAlexClient:
    """Thread-safe synchronous OpenAlex API client with rate-limit backoff."""

    def __init__(
        self,
        email: str | None = None,
        api_key: str | None = None,
        timeout: float = 25.0,
        max_retries: int = 4,
        backoff_base: float = 1.0,
        max_retry_wait: float = 30.0,
        env_path: str | Path = ".env",
        session: requests.Session | None = None,
    ) -> None:
        env = load_env_vars(env_path)
        self.email = (email if email is not None else env.get("OPENALEX_EMAIL", "")).strip() or None
        self.api_key = (api_key if api_key is not None else env.get("OPENALEX_API_KEY", "")).strip() or None
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff_base = backoff_base
        self.max_retry_wait = max_retry_wait
        self._fixed_session = session
        self._local = threading.local()
        self._owned_sessions: list[requests.Session] = []
        self._lock = threading.Lock()
        self._headers = {
            "User-Agent": f"LabPulse/1.0 (mailto:{self.email})" if self.email else "LabPulse/1.0",
            "Accept": "application/json",
        }
        if self._fixed_session is not None:
            self._fixed_session.headers.update(self._headers)

    def _get_session(self) -> requests.Session:
        if self._fixed_session is not None:
            return self._fixed_session
        sess = getattr(self._local, "session", None)
        if sess is None:
            sess = requests.Session()
            sess.headers.update(self._headers)
            self._local.session = sess
            with self._lock:
                self._owned_sessions.append(sess)
        return sess

    def get(self, endpoint: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        """Execute a GET request against OpenAlex with bounded exponential backoff."""
        url = endpoint if endpoint.startswith("http") else f"{OPENALEX_BASE_URL}/{endpoint.lstrip('/')}"
        req_params: dict[str, Any] = dict(params or {})
        if self.email and "mailto" not in req_params:
            req_params["mailto"] = self.email
        if self.api_key and "api_key" not in req_params:
            req_params["api_key"] = self.api_key

        sess = self._get_session()
        for attempt in range(self.max_retries + 1):
            try:
                response = sess.get(url, params=req_params, timeout=self.timeout)
            except (requests.Timeout, requests.ConnectionError):
                if attempt >= self.max_retries:
                    raise
                time.sleep(min(self.backoff_base * (2**attempt), self.max_retry_wait))
                continue

            if response.status_code == 429 or 500 <= response.status_code < 600:
                retry_after = response.headers.get("Retry-After", "")
                if response.status_code == 429 and retry_after.isdigit() and float(retry_after) > self.max_retry_wait:
                    raise OpenAlexRateLimitError(
                        f"OpenAlex daily budget exhausted (Retry-After={retry_after}s). "
                        "Configure OPENALEX_API_KEY in .env to unlock the free $1/day tier."
                    )
                if attempt >= self.max_retries:
                    response.raise_for_status()
                raw_delay = float(retry_after) if retry_after.isdigit() else 0.0
                time.sleep(min(max(raw_delay, self.backoff_base * (2**attempt)), self.max_retry_wait))
                continue

            response.raise_for_status()
            return response.json()

        raise RuntimeError(f"OpenAlex request exhausted retries for {url}")

    def close(self) -> None:
        """Close all thread-local HTTP sessions created by this client."""
        with self._lock:
            for sess in self._owned_sessions:
                sess.close()
            self._owned_sessions.clear()

    def __enter__(self) -> OpenAlexClient:
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()
