"""add corrections.issue_codes and corrections.outcome

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-19

Expand-only change: two nullable columns. The previous version doesn't read them and treats every
resolution as clearing all of its row's issues, as before (rollback Path A is possible).

DATA LOSS: downgrade() drops which issues each resolution was about and the outcome the reviewer
chose (#71). The decisions themselves stay; read by the previous version, each resolution then
clears every issue of its row or report again.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

# Values as of this revision; not imported from storage.models (db-migrations skill, rule 9).
CORRECTION_OUTCOME = ("value_fixed", "pdf_wrong", "row_missing", "checked")

JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    with op.batch_alter_table("corrections") as batch:
        batch.add_column(sa.Column("issue_codes", JSON, nullable=True))
        batch.add_column(
            sa.Column(
                "outcome",
                sa.Enum(
                    *CORRECTION_OUTCOME,
                    name="correction_outcome",
                    native_enum=False,
                    create_constraint=True,
                    length=16,
                ),
                nullable=True,
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("corrections") as batch:
        # The naming convention makes this ck_corrections_correction_outcome; SQLite's batch copy
        # would otherwise keep the CHECK on a column it no longer has.
        batch.drop_constraint("correction_outcome", type_="check")
        batch.drop_column("outcome")
        batch.drop_column("issue_codes")
