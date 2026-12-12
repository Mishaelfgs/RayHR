"""policy versions: policies group library documents, which replace one another on their dates

Each document already in the library becomes the only version of a policy named after it,
so search finds exactly what it found before. Versions already in effect are marked as
noted; scheduled ones are announced by the daily job when their date comes.

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-12 17:03:10.781963
"""
import uuid
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0020'
down_revision: str | None = '0019'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _enable_rls(table: str) -> None:
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
    op.execute(
        f"""
        CREATE POLICY tenant_isolation ON {table}
        USING (
            current_setting('app.rls_bypass', true) = 'on'
            OR organisation_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid
        )
        WITH CHECK (
            current_setting('app.rls_bypass', true) = 'on'
            OR organisation_id = NULLIF(current_setting('app.current_org_id', true), '')::uuid
        )
        """
    )


def _one_policy_per_document() -> None:
    conn = op.get_bind()
    conn.execute(sa.text("SELECT set_config('app.rls_bypass', 'on', true)"))
    rows = conn.execute(sa.text(
        "SELECT s.id, s.organisation_id, d.title FROM knowledge_sources s "
        "JOIN documents d ON d.id = s.document_id ORDER BY s.organisation_id, s.created_at"
    )).all()
    taken: dict[uuid.UUID, set[str]] = {}
    for source_id, org_id, title in rows:
        base = " ".join((title or "").split())[:190] or "Policy"
        names = taken.setdefault(org_id, set())
        name, n = base, 2
        while name.lower() in names:  # two documents with the same title
            name, n = f"{base} ({n})", n + 1
        names.add(name.lower())
        policy_id = uuid.uuid4()
        conn.execute(sa.text(
            "INSERT INTO knowledge_policies (id, organisation_id, name) VALUES (:id, :org, :name)"
        ), {"id": policy_id, "org": org_id, "name": name})
        conn.execute(sa.text("UPDATE knowledge_sources SET policy_id = :p WHERE id = :s"),
                     {"p": policy_id, "s": source_id})
    conn.execute(sa.text(
        "UPDATE knowledge_sources SET effect_noted_at = now() "
        "WHERE effective_from IS NULL OR effective_from <= current_date"))


def upgrade() -> None:
    op.create_table(
        'knowledge_policies',
        sa.Column('name', sa.String(length=200), nullable=False),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('organisation_id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.ForeignKeyConstraint(['organisation_id'], ['organisations.id'],
                                name=op.f('fk_knowledge_policies_organisation_id_organisations'),
                                ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_knowledge_policies')),
        sa.UniqueConstraint('organisation_id', 'name', name='uq_knowledge_policies_name'),
    )
    op.create_index(op.f('ix_knowledge_policies_organisation_id'), 'knowledge_policies',
                    ['organisation_id'], unique=False)
    _enable_rls('knowledge_policies')
    op.add_column('knowledge_sources', sa.Column('policy_id', sa.UUID(), nullable=True))
    op.add_column('knowledge_sources',
                  sa.Column('effect_noted_at', sa.DateTime(timezone=True), nullable=True))
    _one_policy_per_document()
    op.alter_column('knowledge_sources', 'policy_id', nullable=False)
    op.create_index(op.f('ix_knowledge_sources_policy_id'), 'knowledge_sources', ['policy_id'],
                    unique=False)
    op.create_unique_constraint('uq_knowledge_sources_version', 'knowledge_sources',
                                ['policy_id', 'effective_from'],
                                postgresql_nulls_not_distinct=True)
    op.create_foreign_key(op.f('fk_knowledge_sources_policy_id_knowledge_policies'),
                          'knowledge_sources', 'knowledge_policies', ['policy_id'], ['id'],
                          ondelete='CASCADE')


def downgrade() -> None:
    op.drop_constraint(op.f('fk_knowledge_sources_policy_id_knowledge_policies'),
                       'knowledge_sources', type_='foreignkey')
    op.drop_constraint('uq_knowledge_sources_version', 'knowledge_sources', type_='unique')
    op.drop_index(op.f('ix_knowledge_sources_policy_id'), table_name='knowledge_sources')
    op.drop_column('knowledge_sources', 'effect_noted_at')
    op.drop_column('knowledge_sources', 'policy_id')
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON knowledge_policies")
    op.drop_index(op.f('ix_knowledge_policies_organisation_id'), table_name='knowledge_policies')
    op.drop_table('knowledge_policies')
