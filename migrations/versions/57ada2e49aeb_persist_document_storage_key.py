"""persist document storage key

Revision ID: 57ada2e49aeb
Revises: f85077899ae7
Create Date: 2026-12-10 15:56:35.532825

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "57ada2e49aeb"
down_revision: str | Sequence[str] | None = "f85077899ae7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "documents",
        sa.Column("storage_key", sa.String(length=255), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("documents", "storage_key")
