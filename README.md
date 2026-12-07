# IT Job Radar

[![CI](https://github.com/o2FintechDev/IT-job-radar/actions/workflows/ci.yml/badge.svg)](https://github.com/o2FintechDev/IT-job-radar/actions/workflows/ci.yml)

Agent IA de veille des offres informatiques en France : ingestion, nettoyage,
catégorisation, extraction de compétences, analyse de CV et matching explicable.

**Statut : Étape 2 (base de données PostgreSQL, migrations Alembic, repositories, /health/db).**

## Démarrage rapide

    cp .env.example .env
    make up
    curl http://localhost:8000/health
    curl http://localhost:8000/health/db

Au démarrage, le service `api` applique automatiquement les migrations
(`RUN_MIGRATIONS=1` dans `docker-compose.yml`).

Documentation interactive : http://localhost:8000/docs

PostgreSQL est exposé sur `localhost:5433` (port 5432 dans le réseau Docker).

## Commandes

| Commande               | Rôle                                                         |
|------------------------|--------------------------------------------------------------|
| `make up` / `make down` | Démarre / arrête la stack                                   |
| `make logs`            | Suit les logs de l'API                                       |
| `make test`            | Lance pytest (base dédiée `jobradar_test`, recréée à chaque run) |
| `make lint`            | `ruff check` + vérification du formatage                     |
| `make format`          | Corrige le lint et reformate (venv local, `requirements-dev.txt`) |
| `make migrate`         | `alembic upgrade head`                                       |
| `make migration-check` | Vérifie que les modèles et les migrations sont synchronisés  |

Nouvelle migration après modification de `app/db/models.py` :

    alembic revision --autogenerate -m "description"   # venv local, base sur localhost:5433

(avec `POSTGRES_PORT=5433` et `POSTGRES_HOST=localhost` dans `.env`)

## Modèle de données

`candidates`, `candidate_skills`, `jobs`, `job_skills`, `job_matches`, `agent_runs`,
`data_quality_issues` (voir `app/db/models.py` et `alembic/versions/`).

## Backlog Jira (optionnel)

Le backlog est décrit dans `tools/backlog.yaml`. Les scripts lisent les variables
d'environnement `JIRA_BASE_URL`, `JIRA_EMAIL`, `JIRA_API_TOKEN` et `JIRA_PROJECT_KEY`
(défaut `ITJR`), et nécessitent `pip install -r requirements-dev.txt`.

    python tools/jira_seed.py --dry-run   # plan, sans contacter Jira
    python tools/jira_seed.py             # crée les tickets manquants (idempotent)
    python tools/jira_export.py           # exporte les tickets vers tools/jira_export.yaml

`tools/.jira_state.json` mémorise la correspondance backlog → clés Jira : il est
versionné pour que le seed reste idempotent.

## Stack

Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.0, Alembic, PostgreSQL 16, Docker Compose.
