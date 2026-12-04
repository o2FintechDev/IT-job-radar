# IT Job Radar

Agent IA de veille des offres informatiques en France : ingestion, nettoyage,
catégorisation, extraction de compétences, analyse de CV et matching explicable.

**Statut : Étape 1 (squelette + /health).**

## Démarrage rapide

    cp .env.example .env
    make up
    curl http://localhost:8000/health

Documentation interactive : http://localhost:8000/docs

## Tests

    make test

## Stack

Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.0, PostgreSQL 16, Docker Compose.