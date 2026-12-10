"""Central database configuration and SQLite/PostgreSQL connection adapter."""

from __future__ import annotations

import os
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

from app.config import PROJECT_ROOT, configured_value


DEFAULT_DB_PATH = PROJECT_ROOT / ".sahulat_tools.sqlite3"
_POOL_LOCK = threading.Lock()
_POSTGRES_POOLS: dict[tuple[str, int], Any] = {}


class DatabaseConfigurationError(RuntimeError):
    """Raised when database configuration is missing or unsafe."""


class DatabaseConnectionError(RuntimeError):
    """Raised when a configured database cannot be opened."""


@dataclass(frozen=True)
class DatabaseConfig:
    backend: str
    sqlite_path: Path
    database_url: str | None
    connect_timeout_seconds: float


def _load_dotenv() -> None:
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass


def load_database_config(db_path: str | Path | None = None) -> DatabaseConfig:
    """Resolve explicit per-call paths first, then configured backend settings."""

    _load_dotenv()
    if db_path is not None:
        value = str(db_path)
        if value.startswith(("postgres://", "postgresql://")):
            backend = "postgres"
            database_url = value
            sqlite_path = DEFAULT_DB_PATH
        else:
            backend = "sqlite"
            database_url = None
            sqlite_path = Path(db_path)
    else:
        backend = str(configured_value("DB_BACKEND", "sqlite")).strip().lower()
        if backend == "postgresql":
            backend = "postgres"
        if backend not in {"sqlite", "postgres"}:
            raise DatabaseConfigurationError("DB_BACKEND must be sqlite or postgres.")
        database_url = str(configured_value("DATABASE_URL", "")).strip() or None
        sqlite_path = Path(str(configured_value("SQLITE_DB_PATH", str(DEFAULT_DB_PATH))))
    try:
        timeout = float(configured_value("DB_CONNECT_TIMEOUT_SECONDS", "10"))
    except ValueError as exc:
        raise DatabaseConfigurationError("DB_CONNECT_TIMEOUT_SECONDS must be numeric.") from exc
    if not 1 <= timeout <= 120:
        raise DatabaseConfigurationError("DB_CONNECT_TIMEOUT_SECONDS must be between 1 and 120.")
    if backend == "postgres" and not database_url:
        raise DatabaseConfigurationError("DATABASE_URL is required when DB_BACKEND=postgres.")
    return DatabaseConfig(backend, sqlite_path, database_url, timeout)


def _tls_database_url(database_url: str) -> str:
    """Require TLS unless the URL already specifies an equal-or-stronger mode."""

    parsed = urlparse(database_url)
    if parsed.scheme not in {"postgres", "postgresql"}:
        raise DatabaseConfigurationError("DATABASE_URL must use postgres:// or postgresql://.")
    query = parse_qs(parsed.query, keep_blank_values=True)
    sslmodes = query.get("sslmode", [])
    if sslmodes and sslmodes[-1].lower() == "disable":
        raise DatabaseConfigurationError("TLS is required; DATABASE_URL cannot use sslmode=disable.")
    if not sslmodes:
        query["sslmode"] = ["require"]
    return urlunparse(parsed._replace(query=urlencode(query, doseq=True)))


def _apply_url_search_path(raw_connection: Any, database_url: str) -> None:
    """Apply an optional test/schema search path on every acquired connection."""

    options = parse_qs(urlparse(database_url).query, keep_blank_values=True).get("options", [])
    if not options:
        return
    option = options[-1]
    prefix = "-csearch_path="
    if not option.startswith(prefix):
        return
    schemas = [item.strip() for item in option[len(prefix):].split(",") if item.strip()]
    if not schemas or not all(item.replace("_", "").isalnum() for item in schemas):
        raise DatabaseConfigurationError("DATABASE_URL contains an invalid search path.")
    quoted = ", ".join('"' + item.replace('"', '""') + '"' for item in schemas)
    raw_connection.execute("SET search_path TO " + quoted)
    row = raw_connection.execute("SELECT current_schema() AS schema_name").fetchone()
    current_schema = row["schema_name"] if isinstance(row, dict) else row[0]
    if str(current_schema) != schemas[0]:
        raise DatabaseConfigurationError("PostgreSQL search_path could not be established for the configured connection.")


class DatabaseConnection:
    """Small compatibility wrapper exposing the existing execute/commit API."""

    def __init__(self, raw_connection: Any, backend: str, pool: Any = None):
        self.raw_connection = raw_connection
        self.backend = backend
        self.pool = pool

    def _sql(self, sql: str) -> str:
        return sql.replace("?", "%s") if self.backend == "postgres" else sql

    def execute(self, sql: str, params: tuple[Any, ...] | list[Any] = ()):
        return self.raw_connection.execute(self._sql(sql), self._adapt_params(params))

    def executemany(self, sql: str, params):
        statement = self._sql(sql)
        if self.backend == "postgres":
            # psycopg 3 exposes executemany on cursors, not on Connection.
            with self.raw_connection.cursor() as cursor:
                return cursor.executemany(statement, [self._adapt_params(item) for item in params])
        return self.raw_connection.executemany(statement, params)

    def _adapt_params(self, params):
        if self.backend != "postgres":
            return params
        try:
            from psycopg.types.json import Jsonb
        except ImportError:
            return params
        return tuple(Jsonb(value) if isinstance(value, (dict, list)) else value for value in params)

    def executescript(self, sql: str):
        if self.backend == "postgres":
            raise DatabaseConfigurationError("PostgreSQL schema must be applied through a versioned migration.")
        return self.raw_connection.executescript(sql)

    def commit(self) -> None:
        self.raw_connection.commit()

    def rollback(self) -> None:
        self.raw_connection.rollback()

    def close(self) -> None:
        if self.pool is not None:
            # Return pooled connections in a clean transaction state. This is
            # especially important for short-lived migration/inspection tools.
            try:
                self.raw_connection.rollback()
            except Exception:
                pass
            self.pool.putconn(self.raw_connection)
        else:
            self.raw_connection.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback) -> None:
        self.close()


def open_database(db_path: str | Path | None = None) -> DatabaseConnection:
    """Open SQLite locally or a TLS PostgreSQL connection from DATABASE_URL."""

    config = load_database_config(db_path)
    try:
        if config.backend == "sqlite":
            path = config.sqlite_path
            if path != Path(":memory:"):
                path.parent.mkdir(parents=True, exist_ok=True)
            raw = sqlite3.connect(path, timeout=config.connect_timeout_seconds)
            raw.row_factory = sqlite3.Row
            raw.execute("PRAGMA busy_timeout = 10000")
            return DatabaseConnection(raw, "sqlite")
        from psycopg.rows import dict_row
        dsn = _tls_database_url(config.database_url or "")
        try:
            from psycopg_pool import ConnectionPool
            pool_key = (dsn, int(config.connect_timeout_seconds))
            with _POOL_LOCK:
                pool = _POSTGRES_POOLS.get(pool_key)
                if pool is None:
                    pool = ConnectionPool(
                        conninfo=dsn,
                        min_size=1,
                        max_size=5,
                        timeout=config.connect_timeout_seconds,
                        kwargs={"row_factory": dict_row},
                    )
                    _POSTGRES_POOLS[pool_key] = pool
            raw = pool.getconn()
            _apply_url_search_path(raw, dsn)
            return DatabaseConnection(raw, "postgres", pool)
        except ImportError:
            import psycopg
            raw = psycopg.connect(
                dsn,
                connect_timeout=int(config.connect_timeout_seconds),
                row_factory=dict_row,
            )
            _apply_url_search_path(raw, dsn)
            return DatabaseConnection(raw, "postgres")
    except DatabaseConfigurationError:
        raise
    except Exception as exc:
        raise DatabaseConnectionError(f"Could not connect to the configured {config.backend} database: {type(exc).__name__}") from exc


def is_integrity_error(exc: BaseException) -> bool:
    return type(exc).__name__ in {"IntegrityError", "UniqueViolation", "ForeignKeyViolation", "CheckViolation"}


def close_database_pools() -> None:
    """Close process-global PostgreSQL pools for short-lived scripts/tests."""

    with _POOL_LOCK:
        pools = list(_POSTGRES_POOLS.values())
        _POSTGRES_POOLS.clear()
    for pool in pools:
        pool.close()


@contextmanager
def database_transaction(db_path: str | Path | None = None) -> Iterator[DatabaseConnection]:
    connection = open_database(db_path)
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
