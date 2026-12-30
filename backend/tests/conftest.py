"""Shared test fixtures (pytest).

The tests run against a real PostgreSQL database (``TEST_DATABASE_URL`` or the
default test database, see README / AGENT.md). Each test gets a clean database:
tables are created once per session from the SQLAlchemy metadata, then all rows
are truncated before every test. A dedicated migration test (test_migrations.py)
runs ``alembic upgrade head`` against a fresh schema.
"""
import os
import tempfile
from collections.abc import Iterator

# Point the media directory at a throwaway location BEFORE app.main is imported:
# the StaticFiles mount is created at import time from the settings.
os.environ.setdefault("APP_MEDIA_DIR", tempfile.mkdtemp(prefix="minomi-test-media-"))
# The JWT secret is intentionally a public test value (not a real credential).
os.environ.setdefault("APP_SECRET_KEY", "test-secret-key-for-pytest-only-0123456789")
os.environ.setdefault("APP_ADMIN_PASSWORD", "test-admin-password-for-pytest")

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.db import get_db
from app.core.security import hash_password
from app.enums import Role
from app.main import app
from app.models import Base, User

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://minomi:minomi@localhost:5437/minomi_test",
)

# Importing app.core.db created the production engine from settings; tests
# always use their own engine pointing at the test database.
engine = create_engine(TEST_DATABASE_URL, pool_pre_ping=True)
TestingSessionLocal = sessionmaker(
    bind=engine, autoflush=False, autocommit=False, expire_on_commit=False
)

# Make sure the application module uses the test database as well.
from app.core import db as app_db  # noqa: E402

app_db.engine = engine
app_db.SessionLocal = TestingSessionLocal


@pytest.fixture(scope="session", autouse=True)
def _create_schema() -> Iterator[None]:
    """Create all tables once for the test session (drop leftovers first)."""
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    yield
    Base.metadata.drop_all(bind=engine)


@pytest.fixture(autouse=True)
def _clean_tables() -> Iterator[None]:
    """Truncate all tables before every test and reset sequences."""
    table_names = ", ".join(
        f'"{table.name}"' for table in reversed(Base.metadata.sorted_tables)
    )
    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE TABLE {table_names} RESTART IDENTITY CASCADE"))
    yield


@pytest.fixture
def db() -> Iterator[Session]:
    """Direct database session for arranging test data."""
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()


def _override_get_db() -> Iterator[Session]:
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()


app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture
def client() -> Iterator[TestClient]:
    """Test client wired to the test database."""
    with TestClient(app) as test_client:
        yield test_client


def make_user(
    db: Session,
    email: str,
    password: str = "Password123!",
    role: Role = Role.EDITOR,
    name: str | None = None,
    is_active: bool = True,
) -> User:
    """Create a user directly in the database."""
    user = User(
        email=email.strip().lower(),
        name=name or email.split("@")[0],
        role=role,
        password_hash=hash_password(password),
        is_active=is_active,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def login_headers(client: TestClient, email: str, password: str = "Password123!") -> dict[str, str]:
    """Log in and return the Authorization header."""
    response = client.post(
        "/api/v1/auth/login",
        data={"username": email, "password": password},
    )
    assert response.status_code == 200, response.text
    token = response.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def admin(db: Session) -> User:
    return make_user(db, "admin@minomi.example", role=Role.ADMIN, name="Admin")


@pytest.fixture
def editor(db: Session) -> User:
    return make_user(db, "editor@minomi.example", role=Role.EDITOR, name="Editor")


@pytest.fixture
def admin_headers(client: TestClient, admin: User) -> dict[str, str]:
    return login_headers(client, admin.email)


@pytest.fixture
def editor_headers(client: TestClient, editor: User) -> dict[str, str]:
    return login_headers(client, editor.email)


@pytest.fixture(autouse=True)
def _reset_rate_limiter() -> Iterator[None]:
    """Reset the slowapi limiter between tests so limits don't leak."""
    from app.core.rate_limit import limiter

    limiter.reset()
    yield
    limiter.reset()
