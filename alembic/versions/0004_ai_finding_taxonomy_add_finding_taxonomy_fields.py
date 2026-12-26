"""add_ai_finding_taxonomy_fields

Revision ID: 0004_ai_finding_taxonomy
Revises: 0003_hybrid_rrf_trace
Create Date: 2026-12-26 15:45:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = '0004_ai_finding_taxonomy'
down_revision = '0003_hybrid_rrf_trace'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column('evaluation_results', sa.Column('finding_kind', sa.String(length=48), nullable=False, server_default='UNCERTAIN'))
    op.add_column('evaluation_results', sa.Column('missing_items_json', sa.Text(), nullable=False, server_default='[]'))
    op.add_column('evaluation_results', sa.Column('review_reasons_json', sa.Text(), nullable=False, server_default='[]'))


def downgrade() -> None:
    op.drop_column('evaluation_results', 'review_reasons_json')
    op.drop_column('evaluation_results', 'missing_items_json')
    op.drop_column('evaluation_results', 'finding_kind')
