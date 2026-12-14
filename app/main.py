import logging
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.routes_jobs import router as jobs_router
from app.config import get_settings
from app.db.session import get_db

settings = get_settings()
logging.basicConfig(level=settings.log_level)
logger = logging.getLogger(__name__)


class HealthResponse(BaseModel):
    status: str
    app: str
    version: str
    environment: str


class DatabaseHealthResponse(BaseModel):
    status: str
    database: str


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Agent IA de veille des offres IT en France : matching CV/offres explicable.",
)
app.include_router(jobs_router)


@app.get("/health", response_model=HealthResponse, tags=["system"])
def health() -> HealthResponse:
    """Liveness : l'API répond."""
    return HealthResponse(
        status="ok",
        app=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
    )


@app.get("/health/db", response_model=DatabaseHealthResponse, tags=["system"])
def health_db(db: Annotated[Session, Depends(get_db)]) -> DatabaseHealthResponse:
    """Readiness : la base PostgreSQL répond."""
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        logger.error("Database health check failed: %s", type(exc).__name__)
        raise HTTPException(status_code=503, detail="Database unavailable") from exc
    return DatabaseHealthResponse(status="ok", database="up")
