"""Construit les sources à partir de data/companies.yaml."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from app.ingestion.base import JobSource
from app.ingestion.bpce_opendata import BpceOpenDataSource
from app.ingestion.career_sites import CAREER_SITES, SitemapSource
from app.ingestion.consulting_sites import CONSULTING_SITES
from app.ingestion.job_boards import BOARDS, JobBoardSource
from app.ingestion.smartrecruiters import SmartRecruitersSource
from app.ingestion.talentsoft_rss import TalentsoftRssSource
from app.ingestion.telecom_sites import TELECOM_SITES

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "data" / "companies.yaml"
SITES = {**CAREER_SITES, **CONSULTING_SITES, **TELECOM_SITES}
SUPPORTED_ATS = ("smartrecruiters", "talentsoft_rss", "bpce_opendata", *BOARDS, *SITES)


@dataclass(frozen=True)
class SourceConfig:
    key: str
    name: str
    ats: str
    board: str | None = None
    base_url: str | None = None
    feeds: list[str | dict[str, Any]] = field(default_factory=list)
    # Sites de filiales (talentsoft_rss) : {name, base_url, feeds}.
    subsidiaries: list[dict[str, Any]] = field(default_factory=list)
    prefiltered_it: bool = False
    # sitemap : partie d'adresse commune aux offres, et site limité à la France.
    include: str = "/job/"
    french_only: bool = False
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
        if config.ats in ("talentsoft_rss", *SITES) and not config.base_url:
            raise ValueError(f"{config.key} : « base_url » est requis pour {config.ats}")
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
            subsidiaries=config.subsidiaries,
        )
    if config.ats == "sitemap":
        return SitemapSource(
            config.key, config.name, config.base_url or "", config.include, config.french_only
        )
    if config.ats in SITES:
        return SITES[config.ats](config.key, config.name, config.base_url or "")
    return BpceOpenDataSource(config.key)
