"""Sélection quotidienne : collecte des nouvelles offres, puis choix des 5 meilleures.

Usage :
    python -m app.jobs.daily_offers             # collecte puis sélection
    python -m app.jobs.daily_offers --no-sync   # sélection parmi les offres déjà en base
"""

from __future__ import annotations

import argparse
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import JobMatch
from app.jobs.sync_jobs import SyncReport, sync_all
from app.matching.selection import select_daily
from app.profile.service import ProfileStore

logger = logging.getLogger(__name__)


class NoProfileError(RuntimeError):
    """Aucun CV importé : impossible de noter les offres."""


@dataclass
class RunStatus:
    """Avancement de la dernière sélection lancée depuis l'interface."""

    running: bool = False
    step: str = ""
    new_jobs: int | None = None
    failed_sources: list[str] = field(default_factory=list)
    error: str | None = None


def run_daily(
    session: Session, *, sync: bool = True, status: RunStatus | None = None
) -> list[JobMatch]:
    status = status or RunStatus()
    store = ProfileStore(session)
    profile, candidate = store.load(), store.candidate()
    if profile is None or candidate is None:
        raise NoProfileError("Aucun profil : importe d'abord ton CV.")
    candidate_id = candidate.id
    if sync:
        status.step = "Collecte des nouvelles offres"
        reports: list[SyncReport] = sync_all(session)
        status.new_jobs = sum(r.created - r.duplicates for r in reports if r.created)
        # Une source en panne n'empêche pas de choisir parmi les autres.
        status.failed_sources = [r.source for r in reports if r.error]
    status.step = "Choix des meilleures offres"
    return select_daily(session, profile, candidate_id)


class DailyRunner:
    """Lance la sélection en arrière-plan, une seule à la fois."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.status = RunStatus()

    def start(self, session_factory: Callable[[], Session], *, sync: bool = True) -> bool:
        """False si une sélection est déjà en cours."""
        with self._lock:
            if self.status.running:
                return False
            self.status = RunStatus(running=True, step="Démarrage")
        threading.Thread(
            target=self._run, args=(session_factory, sync, self.status), daemon=True
        ).start()
        return True

    @staticmethod
    def _run(session_factory: Callable[[], Session], sync: bool, status: RunStatus) -> None:
        try:
            with session_factory() as session:
                run_daily(session, sync=sync, status=status)
        except NoProfileError as exc:
            status.error = str(exc)
        except Exception:  # noqa: BLE001 - l'erreur est affichée dans l'interface
            logger.exception("Échec de la sélection quotidienne")
            status.error = "La sélection a échoué. Détails dans la fenêtre de l'application."
        finally:
            status.running = False


runner = DailyRunner()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Choisit les offres du jour.")
    parser.add_argument("--no-sync", action="store_true", help="sans collecter de nouvelles offres")
    args = parser.parse_args(argv)
    logging.basicConfig(level=get_settings().log_level, format="%(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    from app.db.session import SessionLocal

    status = RunStatus()
    with SessionLocal() as session:
        try:
            offers = run_daily(session, sync=not args.no_sync, status=status)
        except NoProfileError as exc:
            print(exc)
            return 1
        for match in offers:
            job = match.job
            print(
                f"{match.score:5.1f}  {job.title} | {job.company or 'Secteur public'} | {job.url}"
            )
    if not offers:
        print("Aucune offre assez proche de ton profil aujourd'hui.")
    if status.failed_sources:
        print("Sources en erreur :", ", ".join(status.failed_sources))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
