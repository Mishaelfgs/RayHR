"""text recognition: scanned pages and images in the policy library are read on the server

Library documents that couldn't be read before, and might be scans or images, are marked
to be read again: the worker does so as soon as text recognition is available.

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-12 18:05:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0021'
down_revision: str | None = '0020'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('knowledge_sources', sa.Column('ocr_pages', sa.Integer(),
                                                 server_default='0', nullable=False))
    op.add_column('knowledge_sources', sa.Column('ocr_confidence', sa.SmallInteger(),
                                                 nullable=True))
    op.add_column('knowledge_sources', sa.Column('needs_ocr', sa.Boolean(),
                                                 server_default='false', nullable=False))
    op.add_column('knowledge_chunks', sa.Column('ocr', sa.Boolean(),
                                                server_default='false', nullable=False))
    op.execute("SELECT set_config('app.rls_bypass', 'on', true)")
    op.execute("""
        UPDATE knowledge_sources s SET needs_ocr = true
        FROM documents d
        WHERE d.id = s.document_id AND s.status = 'unsupported'
          AND d.content_type IN ('application/pdf', 'image/png', 'image/jpeg')
    """)


def downgrade() -> None:
    op.drop_column('knowledge_chunks', 'ocr')
    op.drop_column('knowledge_sources', 'needs_ocr')
    op.drop_column('knowledge_sources', 'ocr_confidence')
    op.drop_column('knowledge_sources', 'ocr_pages')
