"""Construit les sources à partir de data/companies.yaml."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from app.ingestion.base import JobSource
from app.ingestion.bpce_opendata import BpceOpenDataSource
from app.ingestion.job_boards import BOARDS, JobBoardSource
from app.ingestion.smartrecruiters import SmartRecruitersSource
from app.ingestion.talentsoft_rss import TalentsoftRssSource

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "data" / "companies.yaml"
SUPPORTED_ATS = ("smartrecruiters", "talentsoft_rss", "bpce_opendata", *BOARDS)


@dataclass(frozen=True)
class SourceConfig:
    key: str
    name: str
    ats: str
    board: str | None = None
    base_url: str | None = None
    feeds: list[str] = field(default_factory=list)
    prefiltered_it: bool = False
    tags: list[str] = field(default_factory=list)


def load_configs(path: Path = DEFAULT_PATH) -> list[SourceConfig]:
    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    configs = [SourceConfig(**entry) for entry in data.get("sources", [])]

    keys = [config.key for config in configs]
    duplicates = {key for key in keys if keys.count(key) > 1}
    if duplicates:
        raise ValueError(f"Clés en double dans {path.name} : {sorted(duplicates)}")
    for config in configs:
        if config.ats not in SUPPORTED_ATS:
            raise ValueError(f"{config.key} : ats inconnu « {config.ats} »")
        if config.ats in ("smartrecruiters", *BOARDS) and not config.board:
            raise ValueError(f"{config.key} : « board » est requis pour {config.ats}")
        if config.ats == "talentsoft_rss" and not config.base_url:
            raise ValueError(f"{config.key} : « base_url » est requis pour talentsoft_rss")
    return configs


def build_source(config: SourceConfig) -> JobSource:
    if config.ats == "smartrecruiters":
        return SmartRecruitersSource(config.key, config.name, config.board or "")
    if config.ats in BOARDS:
        return JobBoardSource(config.key, config.name, config.ats, config.board or "")
    if config.ats == "talentsoft_rss":
        return TalentsoftRssSource(
            config.key,
            config.base_url or "",
            config.feeds,
            # Pour le service public, l'employeur vient de chaque offre.
            company_name=None if "public" in config.tags else config.name,
            prefiltered_it=config.prefiltered_it,
        )
    return BpceOpenDataSource(config.key)
