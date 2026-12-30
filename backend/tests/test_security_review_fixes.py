"""Regression tests for the 2026-12-30 security review findings."""
import pytest
from sqlalchemy.orm import Session

from app import initial_data
from app.core.config import (
    DEFAULT_ADMIN_PASSWORD,
    DEFAULT_SECRET_KEY,
    InsecureConfigurationError,
    Settings,
    validate_production_config,
)


# --- Finding 1: placeholder secret / default admin password ------------------
@pytest.mark.parametrize("secret", [DEFAULT_SECRET_KEY, "", "too-short", "x" * 31])
def test_insecure_secret_key_is_rejected(secret: str) -> None:
    with pytest.raises(InsecureConfigurationError) as exc_info:
        validate_production_config(Settings(secret_key=secret))
    assert "APP_SECRET_KEY" in str(exc_info.value)


def test_long_random_secret_key_is_accepted() -> None:
    validate_production_config(Settings(secret_key="a" * 64))


@pytest.mark.parametrize("password", [DEFAULT_ADMIN_PASSWORD, "", "short"])
def test_initial_admin_refuses_weak_password(
    monkeypatch, db: Session, password: str
) -> None:
    monkeypatch.setattr(initial_data.settings, "admin_password", password)
    with pytest.raises(InsecureConfigurationError) as exc_info:
        initial_data.create_initial_admin()
    assert "APP_ADMIN_PASSWORD" in str(exc_info.value)
