"""Migration test: alembic upgrade head on a fresh PostgreSQL schema."""
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from tests.conftest import TEST_DATABASE_URL


def test_alembic_upgrade_head_on_fresh_schema() -> None:
    # Use a dedicated schema so the session's tables are not touched.
    schema = "migration_test"
    admin_engine = create_engine(TEST_DATABASE_URL, isolation_level="AUTOCOMMIT")
    with admin_engine.connect() as connection:
        connection.execute(text(f'DROP SCHEMA IF EXISTS {schema} CASCADE'))
        connection.execute(text(f'CREATE SCHEMA {schema}'))

    url = TEST_DATABASE_URL + f"?options=-csearch_path%3D{schema}"
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.upgrade(config, "head")

    engine = create_engine(url)
    inspector = inspect(engine)
    tables = set(inspector.get_table_names(schema=schema))
    assert {
        "users",
        "media",
        "layouts",
        "components",
        "collections",
        "collection_entries",
        "pages",
        "page_elements",
        "alembic_version",
    } <= tables

    # Constraints/indices spot checks
    entry_indexes = {index["name"] for index in inspector.get_indexes("collection_entries", schema=schema)}
    assert "ix_collection_entries_collection_status" in entry_indexes
    page_indexes = {index["name"] for index in inspector.get_indexes("pages", schema=schema)}
    assert "ix_pages_slug" in page_indexes
    user_columns = {column["name"] for column in inspector.get_columns("users", schema=schema)}
    assert "token_version" in user_columns

    # Downgrade back to base works (reversibility).
    command.downgrade(config, "base")
    tables_after = set(inspect(create_engine(url)).get_table_names(schema=schema))
    assert tables_after == {"alembic_version"}

    with admin_engine.connect() as connection:
        connection.execute(text(f"DROP SCHEMA {schema} CASCADE"))
