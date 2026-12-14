"""Client HTTP commun aux sources : débit limité, nouvelles tentatives, User-Agent identifiable."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Any

import httpx

from app.config import get_settings

logger = logging.getLogger(__name__)

RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class PoliteClient:
    """Enveloppe httpx.Client.

    - au plus un appel toutes les `min_interval` secondes ;
    - nouvelles tentatives avec attente croissante sur 429 et erreurs 5xx
      (respecte l'en-tête Retry-After) et sur les erreurs réseau.
    """

    def __init__(
        self,
        *,
        base_url: str = "",
        min_interval: float = 0.2,
        max_retries: int = 3,
        backoff: float = 1.0,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        settings = get_settings()
        self._client = httpx.Client(
            base_url=base_url,
            timeout=settings.http_timeout_seconds,
            headers={"User-Agent": settings.http_user_agent, "Accept": "application/json"},
            transport=transport,
            follow_redirects=True,
        )
        self._min_interval = min_interval
        self._max_retries = max_retries
        self._backoff = backoff
        self._sleep = sleep
        self._last_call = 0.0

    def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        attempt = 0
        while True:
            self._throttle()
            try:
                response = self._client.request(method, url, **kwargs)
            except httpx.TransportError as exc:
                if attempt >= self._max_retries:
                    raise
                delay = self._backoff * 2**attempt
                logger.warning(
                    "Erreur réseau sur %s (%s), nouvel essai dans %.1fs", url, exc, delay
                )
            else:
                if response.status_code not in RETRYABLE_STATUS or attempt >= self._max_retries:
                    return response
                delay = self._retry_after(response) or self._backoff * 2**attempt
                logger.warning(
                    "%s a répondu %s, nouvel essai dans %.1fs", url, response.status_code, delay
                )
            self._sleep(delay)
            attempt += 1

    def get(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("POST", url, **kwargs)

    def close(self) -> None:
        self._client.close()

    def _throttle(self) -> None:
        elapsed = time.monotonic() - self._last_call
        if elapsed < self._min_interval:
            self._sleep(self._min_interval - elapsed)
        self._last_call = time.monotonic()

    @staticmethod
    def _retry_after(response: httpx.Response) -> float | None:
        value = response.headers.get("Retry-After")
        if value is None:
            return None
        try:
            return min(float(value), 60.0)
        except ValueError:
            return None
