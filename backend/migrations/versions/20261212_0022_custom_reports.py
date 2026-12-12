"""custom reports: saved ways of reading a standard report

A custom report keeps some of a standard report's columns or rows, or counts and totals
them. Runs and schedules can name the custom report they came from. A schedule's link
has no ON DELETE action, so a custom report can't be deleted while a schedule runs it.

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-12 21:11:03.903895
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '0022'
down_revision: str | None = '0021'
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


def upgrade() -> None:
    op.create_table(
        'custom_reports',
        sa.Column('name', sa.String(length=120), nullable=False),
        sa.Column('description', sa.Text(), nullable=True),
        sa.Column('report_key', sa.String(length=40), nullable=False,
                  comment='The standard report it reads'),
        sa.Column('spec', postgresql.JSONB(astext_type=sa.Text()), nullable=False,
                  comment='Columns, filters, sorting and grouping'),
        sa.Column('params', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('shared', sa.Boolean(), nullable=False),
        sa.Column('owner_user_id', sa.UUID(), nullable=True),
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('organisation_id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'),
                  nullable=False),
        sa.ForeignKeyConstraint(['organisation_id'], ['organisations.id'],
                                name=op.f('fk_custom_reports_organisation_id_organisations'),
                                ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['owner_user_id'], ['users.id'],
                                name=op.f('fk_custom_reports_owner_user_id_users'),
                                ondelete='SET NULL'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_custom_reports')),
        sa.UniqueConstraint('organisation_id', 'name', name='uq_custom_reports_org_name'),
    )
    op.create_index(op.f('ix_custom_reports_organisation_id'), 'custom_reports',
                    ['organisation_id'], unique=False)
    op.create_index(op.f('ix_custom_reports_owner_user_id'), 'custom_reports',
                    ['owner_user_id'], unique=False)
    _enable_rls('custom_reports')
    op.add_column('report_runs', sa.Column('custom_report_id', sa.UUID(), nullable=True))
    op.create_index(op.f('ix_report_runs_custom_report_id'), 'report_runs',
                    ['custom_report_id'], unique=False)
    op.create_foreign_key(op.f('fk_report_runs_custom_report_id_custom_reports'),
                          'report_runs', 'custom_reports', ['custom_report_id'], ['id'],
                          ondelete='SET NULL')
    op.add_column('report_schedules', sa.Column(
        'custom_report_id', sa.UUID(), nullable=True,
        comment="A custom report can't be deleted while a schedule runs it"))
    op.create_index(op.f('ix_report_schedules_custom_report_id'), 'report_schedules',
                    ['custom_report_id'], unique=False)
    op.create_foreign_key(op.f('fk_report_schedules_custom_report_id_custom_reports'),
                          'report_schedules', 'custom_reports', ['custom_report_id'], ['id'])


def downgrade() -> None:
    op.drop_constraint(op.f('fk_report_schedules_custom_report_id_custom_reports'),
                       'report_schedules', type_='foreignkey')
    op.drop_index(op.f('ix_report_schedules_custom_report_id'), table_name='report_schedules')
    op.drop_column('report_schedules', 'custom_report_id')
    op.drop_constraint(op.f('fk_report_runs_custom_report_id_custom_reports'), 'report_runs',
                       type_='foreignkey')
    op.drop_index(op.f('ix_report_runs_custom_report_id'), table_name='report_runs')
    op.drop_column('report_runs', 'custom_report_id')
    op.execute("DROP POLICY IF EXISTS tenant_isolation ON custom_reports")
    op.drop_index(op.f('ix_custom_reports_owner_user_id'), table_name='custom_reports')
    op.drop_index(op.f('ix_custom_reports_organisation_id'), table_name='custom_reports')
    op.drop_table('custom_reports')
