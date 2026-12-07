#!/bin/sh
set -e

# Applique les migrations au démarrage si RUN_MIGRATIONS=1 (activé pour le service api).
if [ "${RUN_MIGRATIONS:-0}" = "1" ]; then
    echo "Application des migrations Alembic..."
    alembic upgrade head
fi

exec "$@"
