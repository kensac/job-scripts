from __future__ import annotations

import os

from alembic import context
from sqlalchemy import create_engine

from api.orm.tables import Base


def _url() -> str:
    url = os.environ["DATABASE_URL"]
    for prefix in ("postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


def run_migrations_offline() -> None:
    context.configure(
        url=_url(),
        target_metadata=Base.metadata,
        literal_binds=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    from core.connection_settings import connect_kwargs

    # The same keepalives as the application's pool, so a migration whose
    # host vanished does not hold its locks for the kernel's two hours.
    engine = create_engine(_url(), connect_args=connect_kwargs())
    with engine.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=Base.metadata,
        )
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
