"""입고 일정. downgrade는 일정 상세를 삭제하며 legacy incoming으로 합산하지 않는다.

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "inbound_schedules",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("sku", sa.String(40), sa.ForeignKey("products.sku"), nullable=False),
        sa.Column("reference", sa.String(100), nullable=False),
        sa.Column("expected_date", sa.Date(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("received_quantity", sa.Integer(), nullable=False),
        sa.Column("canceled", sa.Boolean(), nullable=False),
        sa.UniqueConstraint("reference", name="uq_inbound_reference"),
        sa.CheckConstraint("quantity >= 0", name="ck_inbound_quantity"),
        sa.CheckConstraint("received_quantity >= 0 AND received_quantity <= quantity", name="ck_inbound_received"),
    )


def downgrade():
    op.drop_table("inbound_schedules")
