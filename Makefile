.PHONY: up down logs test migrate seed sync-jobs lint

up:
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f api

test:
	docker compose run --rm --build tests

lint:
	docker compose run --rm tests ruff check .

migrate:
	@echo "Disponible à l'Étape 2 (Alembic)"

seed:
	@echo "Disponible à l'Étape 3 (données d'exemple)"

sync-jobs:
	@echo "Disponible aux Étapes 3 et 10 (worker de synchronisation)"