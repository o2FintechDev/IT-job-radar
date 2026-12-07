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

    llm_provider: str = "mock"
    llm_model: str = ""
    llm_api_key: str = ""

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
