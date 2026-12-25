"""Store byte counts above 2 GiB on PostgreSQL. SQLite INTEGER is already 64-bit."""

import sqlalchemy as sa
from alembic import op

revision = "002"
down_revision = "001"


def resize(before, after):
    if op.get_bind().dialect.name == "postgresql":
        for field in ("size", "done"):
            op.alter_column("downloads", field, existing_type=before, type_=after)


def upgrade():
    resize(sa.Integer(), sa.BigInteger())


def downgrade():
    resize(sa.BigInteger(), sa.Integer())
