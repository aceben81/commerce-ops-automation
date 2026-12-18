"""Separate order cancellation and shipment progress.

Revision ID: 0003
Revises: 0002
"""

import logging

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

# Freeze conversion rules: future application changes must not alter old migrations.
STAGES = {"INVOICED", "PICKED_UP", "IN_TRANSIT", "DELIVERED"}
LABELS = {"집하": "PICKED_UP", "간선상차": "IN_TRANSIT", "간선하차": "IN_TRANSIT", "배송출발": "IN_TRANSIT", "배송완료": "DELIVERED"}


def upgrade():
    # MySQL DDL commits implicitly: validate every legacy status before any DDL/DML.
    bind = op.get_bind()
    # Do not use DISTINCT/NOT IN: MySQL collations may fold case or trailing spaces.
    with bind.execution_options(stream_results=True).execute(sa.text("SELECT status FROM orders")) as statuses:
        for status in statuses.scalars():
            if status not in {"NEW", "CANCELED", "SHIPPED", "DELIVERED"}:
                raise RuntimeError("Unknown legacy order status; migration aborted")
    op.add_column("orders", sa.Column("review_reason", sa.String(100), nullable=True))
    op.add_column("shipments", sa.Column("stage", sa.String(20), nullable=True))
    op.add_column("shipments", sa.Column("stage_changed_at", sa.DateTime(), nullable=True))
    bind = op.get_bind()
    orders = sa.table("orders", sa.column("id", sa.Integer()), sa.column("status", sa.String()), sa.column("review_reason", sa.String()))
    shipments = sa.table("shipments", sa.column("id", sa.Integer()), sa.column("order_id", sa.Integer()),
                         sa.column("stage", sa.String()), sa.column("stage_changed_at", sa.DateTime()),
                         sa.column("last_status", sa.String()), sa.column("last_status_at", sa.DateTime()))
    contradictions = 0
    for order in bind.execute(sa.select(orders)).mappings().all():
        sh = bind.execute(sa.select(shipments).where(shipments.c.order_id == order["id"])).mappings().first()
        reason = None
        if sh:
            evidence = sh["last_status"] if sh["last_status"] in STAGES else LABELS.get(sh["last_status"])
            stage = "DELIVERED" if order["status"] == "DELIVERED" else evidence or "INVOICED"
            if ((order["status"] == "CANCELED" and stage != "INVOICED")
                    or (order["status"] == "DELIVERED" and evidence not in {None, "DELIVERED"})
                    or (evidence not in {None, "INVOICED"} and sh["last_status_at"] is None)):
                reason = "MIGRATION_CONTRADICTION"
            bind.execute(shipments.update().where(shipments.c.id == sh["id"]).values(
                stage=stage, stage_changed_at=sh["last_status_at"] if stage != "INVOICED" else None))
        elif order["status"] in {"SHIPPED", "DELIVERED"}:
            reason = "MIGRATION_MISSING_" + order["status"] + "_SHIPMENT"
        if reason:
            contradictions += 1
        bind.execute(orders.update().where(orders.c.id == order["id"]).values(
            status="CANCELED" if order["status"] == "CANCELED" else "NEW", review_reason=reason))
    with op.batch_alter_table("shipments") as batch:
        batch.alter_column("stage", existing_type=sa.String(20), nullable=False)
    logging.getLogger("alembic.runtime.migration").warning("Shipment migration manual-review rows: %d", contradictions)


def downgrade():
    op.execute("UPDATE orders SET status = 'DELIVERED' WHERE status = 'NEW' AND review_reason = 'MIGRATION_MISSING_DELIVERED_SHIPMENT'")
    op.execute("UPDATE orders SET status = 'SHIPPED' WHERE status = 'NEW' AND review_reason = 'MIGRATION_MISSING_SHIPPED_SHIPMENT'")
    # Legacy cannot represent pickup stages or manual-review reasons; shipment history stays.
    op.execute("UPDATE orders SET status = 'DELIVERED' WHERE status != 'CANCELED' AND id IN (SELECT order_id FROM shipments WHERE stage = 'DELIVERED')")
    op.execute("UPDATE orders SET status = 'SHIPPED' WHERE status = 'NEW' AND id IN (SELECT order_id FROM shipments)")
    with op.batch_alter_table("shipments") as batch:
        batch.drop_column("stage_changed_at")
        batch.drop_column("stage")
    op.drop_column("orders", "review_reason")
