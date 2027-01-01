"""Initial database setup (run on container start).

1. Wait until the database is reachable.
2. Create the initial admin user if no user exists yet.
3. Create the default layout ``standard`` if no layout exists yet.
4. Optionally create sample data (Phase 4 – not implemented yet, logged only).

Run via: ``python -m app.initial_data``
"""
import logging
import time

from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError

from app.core.config import (
    DEFAULT_ADMIN_PASSWORD,
    InsecureConfigurationError,
    get_settings,
    validate_production_config,
)
from app.core.db import SessionLocal, engine
from app.core.security import hash_password
from app.enums import ElementKind, Role
from app.models import Layout, User

logger = logging.getLogger("minomi.initial_data")
logging.basicConfig(level=logging.INFO, format="%(levelname)s [%(name)s] %(message)s")

settings = get_settings()

DEFAULT_LAYOUT_KEY = "standard"
DEFAULT_LAYOUT_NAME = "Standard"
DEFAULT_LAYOUT_SLOT = {
    "key": "main",
    "label": "Hauptbereich",
    "allowed_kinds": [kind.value for kind in ElementKind],
    "allowed_component_ids": None,
    "max_elements": None,
}


def wait_for_database(attempts: int = 30, pause_seconds: float = 1.0) -> None:
    """Wait until the database accepts connections."""
    for attempt in range(1, attempts + 1):
        try:
            with engine.connect():
                return
        except OperationalError:
            logger.info(
                "Datenbank noch nicht erreichbar (Versuch %d/%d) ...",
                attempt,
                attempts,
            )
            time.sleep(pause_seconds)
    raise RuntimeError(f"Datenbank nach {attempts} Versuchen nicht erreichbar.")


def create_initial_admin() -> None:
    """Create the initial admin account if the users table is empty."""
    with SessionLocal() as db:
        if db.scalar(select(func.count()).select_from(User)):
            logger.info("Es existieren bereits Nutzer – kein initialer Admin nötig.")
            return
        if (
            settings.admin_password == DEFAULT_ADMIN_PASSWORD
            or len(settings.admin_password) < 8
        ):
            raise InsecureConfigurationError(
                "APP_ADMIN_PASSWORD ist unsicher (Standardwert oder kürzer als 8 "
                "Zeichen). Bitte vor dem ersten Start ein eigenes Passwort in .env "
                "setzen (z. B. `python -c \"import secrets; print(secrets.token_hex(24))\"`)."
            )
        admin = User(
            email=settings.admin_email.strip().lower(),
            name=settings.admin_name,
            role=Role.ADMIN,
            password_hash=hash_password(settings.admin_password),
        )
        db.add(admin)
        db.commit()
        logger.info("Initialer Admin-Account angelegt: %s", settings.admin_email)


def create_default_layout() -> None:
    """Create the default layout ``standard`` if no layout exists yet."""
    with SessionLocal() as db:
        if db.scalar(select(func.count()).select_from(Layout)):
            logger.info("Es existieren bereits Layouts – kein Standard-Layout nötig.")
            return
        layout = Layout(
            key=DEFAULT_LAYOUT_KEY,
            name=DEFAULT_LAYOUT_NAME,
            description="Standard-Layout mit einem Hauptbereich.",
            slots=[dict(DEFAULT_LAYOUT_SLOT)],
        )
        db.add(layout)
        db.commit()
        logger.info("Standard-Layout „%s“ angelegt.", DEFAULT_LAYOUT_KEY)


def main() -> None:
    validate_production_config(settings)
    wait_for_database()
    create_initial_admin()
    create_default_layout()
    if settings.seed_sample_data:
        # Sample content (collections, components, pages) is added in Phase 4.
        logger.info("Beispieldaten werden in Phase 4 ergänzt.")


if __name__ == "__main__":
    main()
