"""create corrections

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-30

Expand-only change: one new table, nothing in the existing tables changes, so the previous version
runs on this schema unchanged (rollback Path A is possible).

DATA LOSS: downgrade() drops the corrections table with every field correction and resolution a
reviewer made. Extraction runs and their records are kept as extracted. Take a backup first
(db-migrations skill, step 0).
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

# Values as of this revision; not imported from storage.models (db-migrations skill, rule 9).
CORRECTION_FIELD = ("value", "weight", "isin", "held_fund_code", "asset_type")

BIG_ID = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def upgrade() -> None:
    op.create_table(
        "corrections",
        sa.Column("id", BIG_ID, nullable=False),
        sa.Column("extraction_run_id", sa.Uuid(), nullable=False),
        sa.Column("row_no", sa.Integer(), nullable=True),
        sa.Column(
            "field",
            sa.Enum(
                *CORRECTION_FIELD,
                name="correction_field",
                native_enum=False,
                create_constraint=True,
                length=32,
            ),
            nullable=True,
        ),
        sa.Column("old_value", sa.Text(), nullable=True),
        sa.Column("new_value", sa.Text(), nullable=True),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["extraction_run_id"],
            ["extraction_runs.id"],
            name="fk_corrections_extraction_run_id_extraction_runs",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_corrections"),
    )
    op.create_index("ix_corrections_extraction_run_id", "corrections", ["extraction_run_id"])


def downgrade() -> None:
    op.drop_index("ix_corrections_extraction_run_id", table_name="corrections")
    op.drop_table("corrections")
