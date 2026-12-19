"""create research_jobs

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-19

Expand-only change: one new table, nothing in the existing tables changes, so the previous version
runs on this schema unchanged (rollback Path A is possible).

DATA LOSS: downgrade() drops the research_jobs table: which researches were started from the
screen, their progress and each fund's outcome. What the researches fetched and extracted
(documents, document_sources, runs, holdings) is kept, so running the same research again
rebuilds the outcome without asking KAP again for what is stored.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

# Values as of this revision; not imported from storage.models (db-migrations skill, rule 9).
JOB_STATE = ("queued", "running", "done", "failed")

BIG_ID = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")


def upgrade() -> None:
    op.create_table(
        "research_jobs",
        sa.Column("id", BIG_ID, nullable=False),
        sa.Column("fund_code", sa.String(6), nullable=False),
        sa.Column("as_of", sa.Date(), nullable=True),
        sa.Column(
            "state",
            sa.Enum(
                *JOB_STATE, name="job_state", native_enum=False, create_constraint=True, length=16
            ),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("progress", JSON, nullable=False),
        sa.Column("result", JSON, nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_research_jobs"),
    )
    op.create_index("ix_research_jobs_fund_code", "research_jobs", ["fund_code"])


def downgrade() -> None:
    op.drop_index("ix_research_jobs_fund_code", table_name="research_jobs")
    op.drop_table("research_jobs")
