"""Central application configuration.

All values can be set via environment variables with the ``APP_`` prefix
(e.g. ``APP_SECRET_KEY``) – see docker-compose.yml and .env.example.
"""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="APP_",
        extra="ignore",
    )

    # --- Application ----------------------------------------------------------
    app_name: str = "minomi API"
    debug: bool = False
    api_v1_prefix: str = "/api/v1"

    # --- Database ---------------------------------------------------------------
    database_url: str = (
        "postgresql+psycopg://minomi:minomi@localhost:5432/minomi"
    )

    # --- Auth / security --------------------------------------------------------
    secret_key: str = "change-me-to-a-long-random-value"
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 60 * 12  # 12 hours
    preview_token_expire_minutes: int = 15

    # --- Initial admin account (created on first start) -------------------------
    # Note: reserved TLDs such as ".local" are rejected by e-mail validation;
    # ".example" is explicitly reserved for documentation purposes.
    admin_email: str = "admin@minomi.example"
    admin_password: str = "ChangeMe123!"
    admin_name: str = "Administrator"

    # Create sample data on the very first start (only if the DB is empty)
    seed_sample_data: bool = True

    # --- Media (file uploads) ---------------------------------------------------
    # Directory for uploaded files. In the container: /app/media
    # (Docker volume, see docker-compose.yml). Files are served publicly under
    # /media/<filename> (StaticFiles).
    media_dir: str = "media"
    media_max_size_mb: int = 5

    # --- CORS ---------------------------------------------------------------------
    # Allowed origins for the website (Nuxt, port 3000) and the CMS frontend
    # (Vue/Vite, port 5173). Can be overridden in .env as a JSON list.
    cors_origins: list[str] = [
        "http://localhost:3000",
        "http://localhost:5173",
    ]


@lru_cache
def get_settings() -> Settings:
    """Return the settings as a singleton (cached once per process)."""
    return Settings()
