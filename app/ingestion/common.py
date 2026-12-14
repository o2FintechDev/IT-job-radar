"""Utilitaires partagés par les connecteurs."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime

import httpx

# Champs à ne jamais stocker : données personnelles des recruteurs.
PERSONAL_DATA_KEYS = ("recruteur", "recruiter", "email", "creator", "hiring_manager", "phone")


def parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def parse_rfc822(value: str | None) -> datetime | None:
    """Date des flux RSS : 'Mon, 07 Dec 2026 23:15:14 Z'."""
    if not value:
        return None
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def from_timestamp_ms(value: int | None) -> datetime | None:
    return datetime.fromtimestamp(value / 1000, tz=UTC) if value else None


def is_too_old(published_at: datetime | None, since_days: int) -> bool:
    """Une offre sans date est conservée : on ne peut pas savoir si elle est ancienne."""
    if published_at is None:
        return False
    return published_at < datetime.now(UTC) - timedelta(days=since_days)


def without_personal_data(payload: dict) -> dict:
    """Copie du payload sans les champs nominatifs (noms, e-mails de recruteurs...)."""
    return {
        key: value
        for key, value in payload.items()
        if not any(marker in key.lower() for marker in PERSONAL_DATA_KEYS)
    }


def raise_for_status(response: httpx.Response, source: str) -> None:
    if response.status_code >= 400:
        raise httpx.HTTPStatusError(
            f"{source} a répondu {response.status_code} : {response.text[:200]}",
            request=response.request,
            response=response,
        )
