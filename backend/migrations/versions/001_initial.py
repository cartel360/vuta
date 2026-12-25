"""Initial private queue. Keep this schema independent from future ORM changes."""

import sqlalchemy as sa
from alembic import op

revision = "001"
down_revision = None


def upgrade():
    op.create_table(
        "downloads",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column("owner", sa.String(), nullable=False),
        sa.Column("source", sa.String(), nullable=False),
        sa.Column("media", sa.JSON(), nullable=False),
        sa.Column("status", sa.String()),
        sa.Column("created", sa.Float()),
        sa.Column("updated", sa.Float()),
        sa.Column("due", sa.Float()),
        sa.Column("attempts", sa.Integer()),
        sa.Column("retries", sa.Integer()),
        sa.Column("slots", sa.Integer()),
        sa.Column("size", sa.Integer()),
        sa.Column("done", sa.Integer()),
        sa.Column("speed", sa.Float()),
        sa.Column("validator", sa.String()),
        sa.Column("error", sa.String()),
    )
    for field in ("owner", "status"):
        op.create_index("ix_downloads_" + field, "downloads", [field])


def downgrade():
    op.drop_table("downloads")
