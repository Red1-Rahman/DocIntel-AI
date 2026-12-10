import pytest

from docintel.db.urls import ensure_async_database_url


@pytest.mark.parametrize(
    "database_url",
    [
        "postgresql://user:password@localhost:5432/docintel",
        "postgresql+psycopg2://user:password@localhost:5432/docintel",
    ],
)
def test_sync_postgresql_url_uses_asyncpg(database_url: str) -> None:
    assert (
        ensure_async_database_url(database_url)
        == "postgresql+asyncpg://user:password@localhost:5432/docintel"
    )


def test_async_url_is_preserved() -> None:
    database_url = "postgresql+asyncpg://user:password@localhost:5432/docintel"
    assert ensure_async_database_url(database_url) == database_url


def test_sync_non_postgresql_url_is_rejected() -> None:
    with pytest.raises(ValueError, match="async-compatible dialect"):
        ensure_async_database_url("sqlite:///docintel.db")
