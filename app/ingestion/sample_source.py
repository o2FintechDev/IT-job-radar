"""Source d'exemple : offres fictives lues dans data/sample_jobs.json (sans réseau)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.ingestion.base import JobSource, RawJob

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "data" / "sample_jobs.json"


class SampleSource(JobSource):
    name = "sample"
    prefiltered_it = True

    def __init__(self, path: Path = DEFAULT_PATH) -> None:
        self._path = path

    def fetch(
        self, *, since_days: int, limit: int, known_ids: frozenset[str] = frozenset()
    ) -> Iterator[RawJob]:
        items = json.loads(self._path.read_text(encoding="utf-8"))
        now = datetime.now(UTC)
        for item in items[:limit]:
            # Dates relatives ("il y a N jours") pour que les exemples restent récents.
            age = item.pop("published_days_ago", 0)
            if age > since_days:
                continue
            yield RawJob(
                source=self.name,
                published_at=now - timedelta(days=age),
                payload=dict(item),
                **item,
            )
