# IT Job Radar

[![CI](https://github.com/o2FintechDev/IT-job-radar/actions/workflows/ci.yml/badge.svg)](https://github.com/o2FintechDev/IT-job-radar/actions/workflows/ci.yml)

Agent IA de veille des offres informatiques en France : ingestion, nettoyage,
catégorisation, extraction de compétences, analyse de CV et matching explicable.

**Statut : Étape 3 (collecte des offres : secteur public et sites carrière des entreprises).**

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
| `make seed`            | Charge les offres fictives de `data/sample_jobs.json`        |
| `make sync-jobs`       | Collecte les offres de toutes les sources de `data/companies.yaml` |

Nouvelle migration après modification de `app/db/models.py` :

    alembic revision --autogenerate -m "description"   # venv local, base sur localhost:5433

(avec `POSTGRES_PORT=5433` et `POSTGRES_HOST=localhost` dans `.env`)

## Collecte des offres

    make seed                       # offres d'exemple, sans réseau
    make sync-jobs                  # toutes les sources de data/companies.yaml
    curl "http://localhost:8000/jobs?contract_type=CDI&region=Île-de-France"

Options de `python -m app.jobs.sync_jobs` : `--source scalian`, `--tag public`
(`gros_recruteur`, `croissance`, `leader`, `public`), `--days 30`, `--max 1000`, `--list`.

### Sources (`data/companies.yaml`)

Aucun compte ni clé d'API n'est nécessaire : uniquement des données publiques.

| Connecteur | Sources |
|---|---|
| Flux RSS Talentsoft | **Choisir le service public** (famille « Numérique » : État, collectivités territoriales, hôpitaux, y compris les offres d'emploi-territorial), Crédit Agricole |
| Open data (Licence Ouverte) | Groupe BPCE (filières Informatique et Digital) |
| SmartRecruiters | Scalian, Alten, Sopra Steria, Devoteam |
| Ashby | Mistral AI, Doctolib, Qonto, Alan, Back Market, Ledger |
| Greenhouse | Datadog, Mirakl, Dataiku |
| Lever | Contentsquare, Pigment, Swile, BlaBlaCar |

Ajouter une entreprise : une entrée dans `data/companies.yaml` (l'identifiant `board`
figure dans l'adresse de sa page carrière, par exemple `jobs.lever.co/<board>`).

Non couverts : les sites protégés contre les robots ou sans flux public (Airbus,
Air Liquide, Thales, Safran, Capgemini, Orange, EDF, BNP Paribas, Société Générale, AXA,
Accenture…). LinkedIn et Indeed ne sont pas collectés : leurs conditions d'utilisation
l'interdisent. Pour ces entreprises, utiliser les alertes e-mail de leur site carrière.

### Traitement de chaque offre

1. **filtrée** (`app/processing/categorize.py`) : seules les offres IT sont gardées, classées
   par famille (`developpement`, `data_ia`, `devops_cloud`, `infra_reseau`, `cybersecurite`,
   `support`, `gestion_projet_si`, `qa_test`) ;
2. **normalisée** (`app/processing/clean_jobs.py`) : HTML retiré, mentions (H/F) supprimées,
   contrat (CDI, CDD, Freelance, Stage, Alternance, Intérim, Fonction publique), expérience
   en années, télétravail (`full`, `hybrid`, `on_site`), région ;
3. **contrôlée** (`app/quality/checks.py`) : `valid`, `incomplete` ou `invalid`, anomalies
   dans `data_quality_issues` ;
4. **dédupliquée** (`app/processing/deduplicate.py`) : la même offre vue sur plusieurs sources
   pointe vers la première via `duplicate_of_id`.

Aucune donnée personnelle n'est stockée (noms et e-mails des recruteurs sont retirés).
`GET /jobs` masque par défaut les doublons et les offres invalides
(`include_duplicates=true`, `include_invalid=true` pour les voir).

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
