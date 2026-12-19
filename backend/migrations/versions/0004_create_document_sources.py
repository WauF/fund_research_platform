"""create document_sources, add extraction_runs.text_source

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-16

Expand-only change: one new table and one nullable column, so the previous version runs on this
schema unchanged (rollback Path A is possible).

DATA LOSS: downgrade() drops where each PDF was published on KAP (decision 0015) and the text
source of each run. Documents, runs, holdings and corrections are kept. Running
scripts.research_fund again rebuilds the sources only of reports KAP still lists (one year), and
until then a report KAP has corrected counts as valid again. Take a backup first (db-migrations
skill, step 0) and restore this table from it after upgrading again.
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

# Values as of this revision; not imported from storage.models (db-migrations skill, rule 9).
REPORT_KIND = ("monthly", "weekly")
REVISION = ("original", "superseded", "correction")

BIG_ID = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def _enum(values: tuple[str, ...], name: str) -> sa.Enum:
    return sa.Enum(*values, name=name, native_enum=False, create_constraint=True, length=16)


def upgrade() -> None:
    op.create_table(
        "document_sources",
        sa.Column("id", BIG_ID, nullable=False),
        sa.Column("document_id", sa.Integer(), nullable=False),
        sa.Column("fund_code", sa.String(6), nullable=False),
        sa.Column("file_id", sa.String(64), nullable=False),
        sa.Column("url", sa.String(255), nullable=False),
        sa.Column("disclosure_index", sa.BigInteger(), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("report_kind", _enum(REPORT_KIND, "report_kind"), nullable=False),
        sa.Column("revision", _enum(REVISION, "revision"), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "fetched_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["document_id"],
            ["documents.id"],
            name="fk_document_sources_document_id_documents",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_document_sources"),
        sa.UniqueConstraint("disclosure_index", name="uq_document_sources_disclosure_index"),
    )
    for column in ("document_id", "fund_code", "file_id"):
        op.create_index(f"ix_document_sources_{column}", "document_sources", [column])
    with op.batch_alter_table("extraction_runs") as batch:
        batch.add_column(sa.Column("text_source", sa.String(128), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("extraction_runs") as batch:
        batch.drop_column("text_source")
    for column in ("file_id", "fund_code", "document_id"):
        op.drop_index(f"ix_document_sources_{column}", table_name="document_sources")
    op.drop_table("document_sources")
