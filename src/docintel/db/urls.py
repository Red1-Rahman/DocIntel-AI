from sqlalchemy.engine import make_url


def ensure_async_database_url(database_url: str) -> str:
    url = make_url(database_url)
    if url.get_dialect().is_async:
        return database_url
    if url.get_backend_name() != "postgresql":
        raise ValueError("Database URL must use an async-compatible dialect")
    return url.set(drivername="postgresql+asyncpg").render_as_string(hide_password=False)
