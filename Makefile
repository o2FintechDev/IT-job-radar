.PHONY: up down logs test lint format migrate migration-check seed sync-jobs jira-plan jira-seed

up:
	docker compose up -d --build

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

seed:
	@echo "Disponible à l'Étape 3 (données d'exemple)"

sync-jobs:
	@echo "Disponible aux Étapes 3 et 10 (worker de synchronisation)"

jira-plan:
	python tools/jira_seed.py --dry-run

jira-seed:
	python tools/jira_seed.py
