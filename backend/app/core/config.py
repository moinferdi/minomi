"""Central application configuration.

All values can be set via environment variables with the ``APP_`` prefix
(e.g. ``APP_SECRET_KEY``) – see docker-compose.yml and .env.example.
"""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_SECRET_KEY = "change-me-to-a-long-random-value"
DEFAULT_ADMIN_PASSWORD = "ChangeMe123!"
MIN_SECRET_KEY_LENGTH = 32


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
    secret_key: str = DEFAULT_SECRET_KEY
    algorithm: str = "HS256"
    access_token_expire_minutes: int = 60 * 12  # 12 hours
    preview_token_expire_minutes: int = 15

    # --- Initial admin account (created on first start) -------------------------
    # Note: reserved TLDs such as ".local" are rejected by e-mail validation;
    # ".example" is explicitly reserved for documentation purposes.
    admin_email: str = "admin@minomi.example"
    admin_password: str = DEFAULT_ADMIN_PASSWORD
    admin_name: str = "Administrator"

    # Create sample data on the very first start (only if the DB is empty)
    seed_sample_data: bool = True

    # --- Media (file uploads) ---------------------------------------------------
    # Directory for uploaded files. In the container: /app/media
    # (Docker volume, see docker-compose.yml). Files are served publicly under
    # /media/<filename> (StaticFiles).
    media_dir: str = "media"
    media_max_size_mb: int = 5
    # Upper bound for any HTTP request body (uploads, JSON payloads). FastAPI
    # rejects larger requests before authentication/validation; the CMS nginx
    # additionally caps uploads at 6 MB.
    max_request_body_mb: int = 8

    # --- CORS ---------------------------------------------------------------------
    # Allowed origins for the website (Nuxt, port 3000) and the CMS frontend
    # (Vue/Vite, port 5173). Can be overridden in .env as a JSON list.
    cors_origins: list[str] = [
        "http://localhost:3000",
        "http://localhost:5173",
    ]


class InsecureConfigurationError(RuntimeError):
    """Raised when the backend starts with placeholder secrets."""


def validate_production_config(settings: Settings) -> None:
    """Abort startup when the JWT secret is still the placeholder or too short.

    The default secret is public in the repository; anyone who can reach the
    API could forge admin tokens without a password. A long random value is
    therefore mandatory for every start.
    """
    secret = (settings.secret_key or "").strip()
    if secret == DEFAULT_SECRET_KEY or len(secret) < MIN_SECRET_KEY_LENGTH:
        raise InsecureConfigurationError(
            "APP_SECRET_KEY ist unsicher: Der Platzhalter oder ein Schlüssel mit "
            f"weniger als {MIN_SECRET_KEY_LENGTH} Zeichen ist nicht erlaubt. Bitte "
            "einen langen Zufallswert setzen, z. B. mit "
            "`python -c \"import secrets; print(secrets.token_hex(32))\"`."
        )


@lru_cache
def get_settings() -> Settings:
    """Return the settings as a singleton (cached once per process)."""
    return Settings()
