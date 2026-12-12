"""policy library: knowledge sources and chunks, cited answers

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-12 11:05:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision: str = '0017'
down_revision: str | None = '0016'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("knowledge_sources", "knowledge_chunks")


def _require_pgvector() -> None:
    # Extensions belong to a superuser; RayHR's own role can't create one. The Docker
    # database's first start creates it (infrastructure/docker/postgres).
    conn = op.get_bind()
    if conn.scalar(sa.text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")):
        return
    try:
        with conn.begin_nested():
            conn.execute(sa.text("CREATE EXTENSION vector"))
    except sa.exc.DBAPIError:
        raise RuntimeError(
            "The pgvector extension is missing from this database. As a PostgreSQL "
            "superuser, run: CREATE EXTENSION vector;  (it ships with the "
            "pgvector/pgvector Docker image and most managed PostgreSQL services)") from None


def upgrade() -> None:
    _require_pgvector()
    op.create_table(
        'knowledge_sources',
        sa.Column('document_id', sa.UUID(), nullable=False),
        sa.Column('effective_from', sa.Date(), nullable=True),
        sa.Column('status', sa.Enum('queued', 'ready', 'unsupported', 'failed',
                                    name='knowledge_status', native_enum=False,
                                    create_constraint=True, length=32), nullable=False),
        sa.Column('detail', sa.Text(), nullable=True),
        sa.Column('chunk_count', sa.Integer(), nullable=False),
        sa.Column('page_count', sa.Integer(), nullable=True),
        sa.Column('embedding_model', sa.String(length=120), nullable=True),
        sa.Column('embedding_error', sa.Text(), nullable=True),
        sa.Column('attempts', sa.Integer(), nullable=False),
        sa.Column('next_attempt_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('indexed_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('added_by_user_id', sa.UUID(), nullable=True),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('organisation_id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.ForeignKeyConstraint(['added_by_user_id'], ['users.id'],
                                name=op.f('fk_knowledge_sources_added_by_user_id_users'),
                                ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['document_id'], ['documents.id'],
                                name=op.f('fk_knowledge_sources_document_id_documents'),
                                ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['organisation_id'], ['organisations.id'],
                                name=op.f('fk_knowledge_sources_organisation_id_organisations'),
                                ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_knowledge_sources')),
        sa.UniqueConstraint('organisation_id', 'document_id',
                            name='uq_knowledge_sources_document'),
    )
    op.create_index(op.f('ix_knowledge_sources_organisation_id'), 'knowledge_sources',
                    ['organisation_id'])
    op.create_index('ix_knowledge_sources_status', 'knowledge_sources',
                    ['status', 'next_attempt_at'])

    op.create_table(
        'knowledge_chunks',
        sa.Column('source_id', sa.UUID(), nullable=False),
        sa.Column('ordinal', sa.Integer(), nullable=False),
        sa.Column('heading', sa.String(length=300), nullable=True),
        sa.Column('page', sa.Integer(), nullable=True),
        sa.Column('text', sa.Text(), nullable=False),
        sa.Column('search', postgresql.TSVECTOR(), sa.Computed(
            "to_tsvector('english', coalesce(heading, '') || ' ' || text)", persisted=True),
            nullable=True),
        sa.Column('embedding', Vector(), nullable=True),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('organisation_id', sa.UUID(), nullable=False),
        sa.CheckConstraint('char_length(text) > 0', name=op.f('ck_knowledge_chunks_text_not_empty')),
        sa.ForeignKeyConstraint(['organisation_id'], ['organisations.id'],
                                name=op.f('fk_knowledge_chunks_organisation_id_organisations'),
                                ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['source_id'], ['knowledge_sources.id'],
                                name=op.f('fk_knowledge_chunks_source_id_knowledge_sources'),
                                ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_knowledge_chunks')),
        sa.UniqueConstraint('source_id', 'ordinal', name='uq_knowledge_chunks_ordinal'),
    )
    op.create_index(op.f('ix_knowledge_chunks_organisation_id'), 'knowledge_chunks',
                    ['organisation_id'])
    op.create_index(op.f('ix_knowledge_chunks_source_id'), 'knowledge_chunks', ['source_id'])
    op.create_index('ix_knowledge_chunks_search', 'knowledge_chunks', ['search'],
                    postgresql_using='gin')

    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(f"""
            CREATE POLICY tenant_isolation ON {table}
            USING (
                current_setting('app.rls_bypass', true) = 'on'
                OR organisation_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid
            )
            WITH CHECK (
                current_setting('app.rls_bypass', true) = 'on'
                OR organisation_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid
            )
        """)

    op.add_column('agent_runs', sa.Column(
        'citations', postgresql.JSONB(astext_type=sa.Text()),
        server_default=sa.text("'[]'::jsonb"), nullable=False))


def downgrade() -> None:
    op.drop_column('agent_runs', 'citations')
    for table in reversed(TABLES):
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
        op.drop_table(table)
    # The extension stays: it belongs to a superuser, and other databases' copies of it
    # are unaffected anyway.
