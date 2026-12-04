import logging

from fastapi import FastAPI
from pydantic import BaseModel

from app.config import get_settings

settings = get_settings()
logging.basicConfig(level=settings.log_level)
logger = logging.getLogger(__name__)


class HealthResponse(BaseModel):
    status: str
    app: str
    version: str
    environment: str


app = FastAPI(
    title=settings.app_name,
    version=settings.app_version,
    description="Agent IA de veille des offres IT en France : matching CV/offres explicable.",
)


@app.get("/health", response_model=HealthResponse, tags=["system"])
def health() -> HealthResponse:
    """Indique que l'API répond. Le contrôle de la base sera ajouté à l'Étape 2."""
    return HealthResponse(
        status="ok",
        app=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
    )