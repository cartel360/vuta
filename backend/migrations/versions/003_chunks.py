"""Persistent checksums and source identities for completed byte ranges."""

import sqlalchemy as sa
from alembic import op

revision = "003"
down_revision = "002"


def upgrade():
    op.create_table(
        "download_chunks",
        sa.Column(
            "job_id",
            sa.String(),
            sa.ForeignKey("downloads.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("track", sa.String(8), primary_key=True),
        sa.Column("start", sa.BigInteger(), primary_key=True),
        sa.Column("length", sa.Integer(), nullable=False),
        sa.Column("total", sa.BigInteger(), nullable=False),
        sa.Column("identity", sa.String(64), nullable=False),
        sa.Column("validator", sa.String()),
        sa.Column("checksum", sa.String(64), nullable=False),
    )


def downgrade():
    op.drop_table("download_chunks")
