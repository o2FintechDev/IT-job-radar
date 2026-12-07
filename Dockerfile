# ---------- Étape 1 : dépendances de production ----------
FROM python:3.12-slim AS builder
WORKDIR /build
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# ---------- Étape 2 : dépendances de développement ----------
FROM builder AS builder-dev
COPY requirements-dev.txt .
RUN pip install --no-cache-dir -r requirements-dev.txt

# ---------- Étape 3 : image d'exécution (prod) ----------
FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH"
RUN useradd --create-home --uid 1000 appuser
WORKDIR /app
COPY --from=builder /opt/venv /opt/venv
COPY --chown=appuser:appuser . .
USER appuser
EXPOSE 8000
ENTRYPOINT ["sh", "./docker/entrypoint.sh"]
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

# ---------- Étape 4 : image de test (dev) ----------
FROM runtime AS dev
COPY --from=builder-dev /opt/venv /opt/venv
# /app appartient à root : les caches des outils vont dans /tmp.
ENV RUFF_CACHE_DIR=/tmp/.ruff_cache
CMD ["pytest"]
