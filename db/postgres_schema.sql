-- CompliCheck Production PostgreSQL + pgvector Schema Reference (Role 5 + Role 7 Kathan)
-- Vector embedding columns support semantic rule retrieval across paragraphs and rules.

CREATE EXTENSION IF NOT EXISTS vector;

-- Note: Core relational tables are managed via SQLAlchemy / Alembic (app/models.py).
-- When Kathan activates pgvector semantic search, add VECTOR(1536) columns/indexes:
-- ALTER TABLE document_paragraphs ADD COLUMN IF NOT EXISTS embedding VECTOR(1536);
-- ALTER TABLE compliance_rules ADD COLUMN IF NOT EXISTS embedding VECTOR(1536);
-- CREATE INDEX IF NOT EXISTS ix_rules_embedding ON compliance_rules USING ivfflat (embedding vector_cosine_ops) WITH (lists = 20);
