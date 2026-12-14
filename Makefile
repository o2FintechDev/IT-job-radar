.PHONY: run up down logs test lint format migrate migration-check seed sync-jobs jira-plan jira-seed

up:
	docker compose up -d --build

# API lancée sur le PC (venv local) : nécessaire pour LLM_PROVIDER=claude_code
run:
	docker compose up -d --wait db
	docker compose stop api
	python -m alembic upgrade head
	python -m uvicorn app.main:app --port 8000

down:
	docker compose down

logs:
	docker compose logs -f api

test:
	docker compose run --rm --build tests

lint:
	docker compose run --rm --build tests sh -c "ruff check . && ruff format --check ."

# Modifie les fichiers du dépôt : s'exécute avec le venv local
# (pip install -r requirements-dev.txt).
format:
	python -m ruff check --fix .
	python -m ruff format .

migrate:
	docker compose run --rm --build api alembic upgrade head

migration-check:
	docker compose run --rm api alembic check

# Charge les offres fictives de data/sample_jobs.json.
seed:
	docker compose run --rm --build api python -m app.jobs.sync_jobs --source sample --days 31

# Collecte les offres de toutes les sources de data/companies.yaml.
sync-jobs:
	docker compose run --rm --build api python -m app.jobs.sync_jobs

jira-plan:
	python tools/jira_seed.py --dry-run

jira-seed:
	python tools/jira_seed.py
