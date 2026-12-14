"""Contrat commun à toutes les sources d'offres d'emploi."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator, Set
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass(slots=True)
class RawJob:
    """Offre telle que fournie par une source, avant nettoyage.

    Les champs bruts (contrat, expérience, lieu...) sont conservés en texte :
    leur normalisation est faite par app.processing.clean_jobs, identique pour toutes
    les sources.
    """

    source: str
    source_job_id: str
    title: str
    description: str = ""
    company: str | None = None
    location: str | None = None
    postal_code: str | None = None
    region: str | None = None
    contract: str | None = None
    experience: str | None = None
    salary: str | None = None
    remote: str | None = None
    url: str | None = None
    published_at: datetime | None = None
    payload: dict[str, Any] = field(default_factory=dict)


class SourceNotConfiguredError(RuntimeError):
    """La source n'a pas ses identifiants (clés d'API absentes du .env)."""


class JobSource(ABC):
    """Une source d'offres : API officielle, flux, site carrière..."""

    name: str
    # Vrai si la source ne renvoie déjà que des offres IT (flux « Numérique », filière
    # « Informatique »...). Sinon, la synchronisation écarte les offres non IT.
    prefiltered_it: bool = False
    # Renseignés pendant la collecte :
    # - toutes les offres en ligne, si la source en donne la liste complète (sinon None).
    #   Celles qui n'y sont plus ont été retirées ;
    # - offres lues puis écartées par la source, à ne pas relire.
    open_ids: Set[str] | None = None
    skipped_ids: Set[str] = frozenset()

    def is_configured(self) -> bool:
        """Faux si des identifiants manquent : la synchronisation ignore alors la source."""
        return True

    @abstractmethod
    def fetch(
        self, *, since_days: int, limit: int, known_ids: frozenset[str] = frozenset()
    ) -> Iterator[RawJob]:
        """Renvoie au plus `limit` offres publiées depuis `since_days` jours.

        `known_ids` : identifiants déjà en base. Une source dont le détail coûte un appel
        par offre peut les ignorer ; les autres les renvoient pour les mettre à jour.
        """
