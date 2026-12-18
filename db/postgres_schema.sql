-- CompliCheck Production PostgreSQL + pgvector Schema Reference
-- Core relational tables (18 tables) are managed via SQLAlchemy / Alembic (app/models.py & alembic/versions/).

CREATE EXTENSION IF NOT EXISTS vector;

-- Vector columns for pgvector cosine similarity (<=>) when running on PostgreSQL 16+
ALTER TABLE IF EXISTS rule_embeddings
    ADD COLUMN IF NOT EXISTS embedding VECTOR(256);

ALTER TABLE IF EXISTS paragraph_embeddings
    ADD COLUMN IF NOT EXISTS embedding VECTOR(256);

CREATE INDEX IF NOT EXISTS ix_rule_embeddings_vec
    ON rule_embeddings USING ivfflat (embedding vector_cosine_ops) WITH (lists = 20);

CREATE INDEX IF NOT EXISTS ix_paragraph_embeddings_vec
    ON paragraph_embeddings USING ivfflat (embedding vector_cosine_ops) WITH (lists = 20);
