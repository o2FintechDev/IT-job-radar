from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL


class Settings(BaseSettings):
    """Configuration de l'application, lue depuis l'environnement ou le fichier .env."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "IT Job Radar"
    app_version: str = "0.1.0"
    app_env: str = "development"
    log_level: str = "INFO"

    postgres_user: str = "jobradar"
    postgres_password: str = ""
    postgres_db: str = "jobradar"
    postgres_host: str = "localhost"
    postgres_port: int = 5432

    # Un fournisseur ou une liste essayée dans l'ordre, ex. "ollama,mistral,mock" :
    # si le premier échoue (quota, service arrêté), le suivant prend le relais.
    # claude_code (abonnement Claude, usage personnel) | ollama (local, gratuit)
    # | mistral | anthropic (Claude) | mock (hors ligne, sans chat).
    llm_provider: str = "mock"
    # Vide : claude-opus-5-5.
    llm_model: str = ""
    # Vide : le SDK utilise ANTHROPIC_API_KEY ou la connexion `ant auth login`.
    llm_api_key: str = ""

    # Claude Code : vide = recherche automatique (PATH, puis extension VS Code).
    claude_code_path: str = ""
    # Vide = modèle par défaut du forfait.
    claude_code_model: str = ""
    claude_code_timeout_seconds: float = 300.0

    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:3b"
    # Un modèle local sur processeur peut mettre plusieurs minutes à lire un CV.
    ollama_timeout_seconds: float = 600.0
    mistral_api_key: str = ""
    mistral_model: str = "mistral-small-latest"

    # --- Ingestion des offres ---
    http_timeout_seconds: float = 30.0
    http_user_agent: str = "IT-Job-Radar/0.1 (+https://github.com/o2FintechDev/IT-job-radar)"
    # Offres publiées depuis 30 jours : une offre d'il y a 3 semaines est souvent encore ouverte.
    sync_published_since_days: int = 30
    sync_max_jobs_per_source: int = 1000

    # --- Sélection quotidienne ---
    daily_offers: int = 5
    # Note minimum (sur 100) : mieux vaut 3 bonnes offres que 5 dont 2 hors sujet.
    daily_min_score: float = 60.0
    daily_max_per_company: int = 2
    # Sans réponse après ce nombre de jours, une candidature est à relancer.
    follow_up_days: int = 10

    @property
    def database_url(self) -> str:
        # URL.create échappe les caractères spéciaux (@, :, /...) du mot de passe.
        return URL.create(
            drivername="postgresql+psycopg",
            username=self.postgres_user,
            password=self.postgres_password,
            host=self.postgres_host,
            port=self.postgres_port,
            database=self.postgres_db,
        ).render_as_string(hide_password=False)


@lru_cache
def get_settings() -> Settings:
    return Settings()
