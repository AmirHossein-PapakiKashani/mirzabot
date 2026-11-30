"""SQLite compatibility fixture for the legacy MySQL mappings (test-only dialect adapters)."""

from __future__ import annotations

import pytest_asyncio
from sqlalchemy.dialects import mysql
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles

import db.models.tables  # noqa: F401 - populate Base.metadata with every legacy table
from db.models.base import Base


@compiles(mysql.TINYINT, "sqlite")
def _sqlite_tinyint(_type, _compiler, **_kwargs):
    return "INTEGER"


@compiles(mysql.ENUM, "sqlite")
def _sqlite_enum(_type, _compiler, **_kwargs):
    return "VARCHAR(100)"


@compiles(mysql.MEDIUMTEXT, "sqlite")
def _sqlite_mediumtext(_type, _compiler, **_kwargs):
    return "TEXT"


@compiles(mysql.TEXT, "sqlite")
def _sqlite_text(_type, _compiler, **_kwargs):
    return "TEXT"


@compiles(mysql.VARCHAR, "sqlite")
def _sqlite_varchar(type_, _compiler, **_kwargs):
    return f"VARCHAR({type_.length})" if type_.length else "VARCHAR"


@pytest_asyncio.fixture(autouse=True)
async def sqlite_database():
    """Build/drop the entire legacy metadata in isolated in-memory SQLite per test."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(
        engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )
    try:
        yield factory
    finally:
        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.drop_all)
        await engine.dispose()
