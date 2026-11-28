"""Alembic околина, async (asyncpg).

URL-от се чита од app.core.config, не од alembic.ini - креденцијалите живеат
само во .env.
"""

from __future__ import annotations

import asyncio
from logging.config import fileConfig

from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context
from app.core.config import get_settings

# Увезувањето на app.models ја полни Base.metadata со сите табели.
from app.models import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

config.set_main_option("sqlalchemy.url", get_settings().database_url)


# Индекси што миграцијата ги создава со чист SQL: `CONCURRENTLY` не може
# внатре во трансакција, а pg_trgm бара екстензија - затоа ги нема во
# Base.metadata. Без овој список `alembic check` секогаш пријавува „отстранет
# индекс" и не може да биде порта во CI.
RAW_SQL_INDEXES = frozenset({"ix_price_row_day", "ix_product_name_trgm"})


def _include_object(obj, name, type_, reflected, compare_to) -> bool:
    """Ги игнорира табелите што не ни припаѓаат (пр. од екстензии)."""
    return not (type_ == "index" and reflected and name in RAW_SQL_INDEXES)


def run_migrations_offline() -> None:
    """Генерира SQL без врска со базата (`alembic upgrade head --sql`)."""
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        compare_server_default=True,
        include_object=_include_object,
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=True,
        include_object=_include_object,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        # Истите правила како во апликацијата: врска од надвор кон Render
        # бара TLS, врска внатре во него не.
        connect_args={"ssl": True} if get_settings().uses_ssl else {},
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
