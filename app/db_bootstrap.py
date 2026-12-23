"""Database readiness, Alembic migration runner, pgvector setup, and knowledge-base bootstrap."""

from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path

from sqlalchemy import inspect, text

from app.config import BASE_DIR, settings
from app.database import engine, session_scope
from app.integrations.seed_loader import seed_taxonomy_and_rules

logger = logging.getLogger("complicheck.bootstrap")


def wait_for_database(timeout_seconds: int = 45) -> None:
    """Wait until the configured database accepts SELECT 1."""
    deadline = time.monotonic() + timeout_seconds
    last_err: Exception | None = None
    while time.monotonic() < deadline:
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return
        except Exception as exc:
            last_err = exc
            time.sleep(1.5)
    raise RuntimeError(f"Database did not become ready within {timeout_seconds}s: {last_err}")


def run_alembic_upgrade() -> None:
    """Run Alembic migrations cleanly without repo-local alembic/ package shadowing."""
    root_str = str(BASE_DIR)
    saved_path = list(sys.path)
    try:
        sys.path[:] = [p for p in sys.path if p not in ("", root_str)]
        from alembic import command
        from alembic.config import Config
    finally:
        sys.path[:] = saved_path

    cfg = Config(str(BASE_DIR / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", settings.database_url)

    insp = inspect(engine)
    existing_tables = set(insp.get_table_names())
    if existing_tables and "alembic_version" not in existing_tables and "organizations" in existing_tables:
        # Tables were previously created via init_db(); stamp baseline so Alembic manages future DDL cleanly.
        logger.info("Existing schema without alembic_version detected; stamping head.")
        command.stamp(cfg, "head")
    else:
        logger.info("Running Alembic upgrade head...")
        command.upgrade(cfg, "head")


def ensure_pgvector_schema() -> bool:
    """Enable pgvector extension & VECTOR(256) columns/indexes when running on PostgreSQL."""
    if not settings.database_url.startswith("postgresql"):
        return False
    schema_sql = BASE_DIR / "db" / "postgres_schema.sql"
    if not schema_sql.exists():
        return False
    try:
        with engine.begin() as conn:
            conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
            conn.execute(text("ALTER TABLE IF EXISTS rule_embeddings ADD COLUMN IF NOT EXISTS embedding VECTOR(256)"))
            conn.execute(text("ALTER TABLE IF EXISTS paragraph_embeddings ADD COLUMN IF NOT EXISTS embedding VECTOR(256)"))
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_rule_embeddings_vec "
                    "ON rule_embeddings USING ivfflat (embedding vector_cosine_ops) WITH (lists = 20)"
                )
            )
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_paragraph_embeddings_vec "
                    "ON paragraph_embeddings USING ivfflat (embedding vector_cosine_ops) WITH (lists = 20)"
                )
            )
            # Sync existing JSON vectors into pgvector VECTOR(256) columns where dimension == 256
            conn.execute(
                text(
                    "UPDATE rule_embeddings SET embedding = vector_json::vector "
                    "WHERE embedding IS NULL AND dimension = 256 AND vector_json IS NOT NULL"
                )
            )
        logger.info("pgvector extension and VECTOR(256) indexes ensured.")
        return True
    except Exception as exc:
        logger.warning("Skipping optional pgvector DDL setup: %s", exc)
        return False


def bootstrap(timeout_seconds: int = 45) -> None:
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    settings.validate_production_security()
    settings.ensure_dirs()
    wait_for_database(timeout_seconds=timeout_seconds)
    run_alembic_upgrade()
    with session_scope() as db:
        stats = seed_taxonomy_and_rules(db)
    pgvec = ensure_pgvector_schema()
    logger.info("Database bootstrap finished (pgvector=%s, seed_stats=%s)", pgvec, stats)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Bootstrap CompliCheck database & seed data.")
    parser.add_argument("--timeout", type=int, default=45, help="Seconds to wait for DB connectivity.")
    args = parser.parse_args()
    bootstrap(timeout_seconds=args.timeout)
