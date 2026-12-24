"""История экспериментов с недельными результатами."""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "experiments",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("owner", sa.String(128), nullable=False),
        sa.Column("model", sa.String(20), nullable=False),
        sa.Column("weeks", sa.Integer, nullable=False),
        sa.Column("fee_bps", sa.Integer, nullable=False),
        sa.Column("slippage_bps", sa.Integer, nullable=False),
        sa.Column("start", sa.Date, nullable=False),
        sa.Column("end", sa.Date, nullable=False),
        sa.Column("metrics", sa.JSON, nullable=False),
        sa.Column("benchmark", sa.JSON, nullable=False),
        sa.Column("weekly", sa.JSON, nullable=False),
        sqlite_autoincrement=True,
    )
    op.create_index(
        "ix_experiments_owner_model_id", "experiments", ["owner", "model", "id"]
    )


def downgrade():
    op.drop_table("experiments")
