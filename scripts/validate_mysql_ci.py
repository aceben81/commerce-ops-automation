"""T-016 MySQL 8.4 validation, exclusively on the empty GitHub-hosted CI service DB."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import Session

from app.models import Order
from app.services.invoices import InvoiceRow, match_invoices

# Public, disposable CI credentials; never accept a runtime DATABASE_URL.
CI_URL = "mysql+pymysql://app:ci-only-password@127.0.0.1:3306/commerce_ops?charset=utf8mb4"
ROOT = Path(__file__).resolve().parents[1]


def guard(env: Mapping[str, str]) -> str:
    required = {"CI": "true", "GITHUB_ACTIONS": "true", "RUNNER_ENVIRONMENT": "github-hosted", "T016_MYSQL_CI": "1"}
    if any(env.get(key) != value for key, value in required.items()):
        raise RuntimeError("MySQL validation requires the opted-in GitHub-hosted CI service")
    if env.get("T016_MYSQL_CI_URL") != CI_URL or env.get("DATABASE_URL"):
        raise RuntimeError("Only the fixed disposable CI URL is allowed; runtime DATABASE_URL must be absent")
    return CI_URL


def snapshot(engine):
    schema = {
        table: [(c["name"], str(c["type"]), c["nullable"]) for c in inspect(engine).get_columns(table)]
        for table in ("orders", "shipments")
    }
    with engine.connect() as connection:
        data = {table: connection.execute(text(f"SELECT * FROM {table} ORDER BY id")).all() for table in ("orders", "shipments")}
        revision = connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
    return schema, data, revision


def seed_legacy(engine):
    cases = [
        (1, "SHIPPED", None),
        (2, "SHIPPED", "집하"),
        (3, "DELIVERED", None),
        (4, "CANCELED", "배송출발"),
        (5, "DELIVERED", "집하"),
        (6, "DELIVERED", None),
    ]
    with engine.begin() as connection:
        for oid, status, label in cases:
            connection.execute(
                text(
                    "INSERT INTO orders (id, channel, channel_order_id, ordered_at, status, recipient_name, recipient_zipcode) "
                    "VALUES (:id, 'mock', :oid, '2026-12-01 09:00:00', :status, '테스트', '12345')"
                ),
                {"id": oid, "oid": str(oid), "status": status},
            )
            if oid != 6:
                connection.execute(
                    text(
                        "INSERT INTO shipments (order_id, carrier, tracking_no, registered_to_channel, register_attempts, "
                        "last_status, last_status_at, created_at) VALUES (:id, 'mock', :oid, 0, 0, "
                        ":label, :at, '2026-12-02 09:00:00')"
                    ),
                    {"id": oid, "oid": str(oid), "label": label, "at": "2026-12-03 09:00:00" if label else None},
                )


def verify_invalid_status(engine, config):
    with engine.begin() as connection:
        # Confirm the actual column collation folds case, not merely a mocked dialect.
        collation = connection.execute(
            text(
                "SELECT COLLATION_NAME FROM information_schema.COLUMNS "
                "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'orders' AND COLUMN_NAME = 'status'"
            )
        ).scalar_one()
        assert collation.lower().endswith("_ci"), "CI must test a case-insensitive status collation"
        connection.execute(
            text(
                "INSERT INTO orders (id, channel, channel_order_id, ordered_at, status, recipient_name, recipient_zipcode) "
                "VALUES (99, 'mock', 'invalid', '2026-12-01 09:00:00', 'canceled', '테스트', '12345')"
            )
        )
        assert connection.execute(text("SELECT COUNT(*) FROM orders WHERE status = 'CANCELED'")).scalar_one() == 2
    before = snapshot(engine)
    try:
        command.upgrade(config, "head")
    except RuntimeError as error:
        assert str(error) == "Unknown legacy order status; migration aborted"
    else:
        raise AssertionError("lowercase legacy status was accepted")
    assert snapshot(engine) == before, "failed preflight changed schema, rows, or revision"
    with engine.begin() as connection:
        connection.execute(text("DELETE FROM orders WHERE id = 99"))


def verify_migrated(engine):
    with engine.connect() as connection:
        assert connection.execute(text("SELECT stage FROM shipments ORDER BY order_id")).scalars().all() == [
            "INVOICED",
            "PICKED_UP",
            "DELIVERED",
            "IN_TRANSIT",
            "DELIVERED",
        ]
        assert connection.execute(text("SELECT status FROM orders ORDER BY id")).scalars().all() == [
            "NEW",
            "NEW",
            "NEW",
            "CANCELED",
            "NEW",
            "NEW",
        ]
        assert connection.execute(text("SELECT COUNT(*) FROM orders WHERE review_reason IS NOT NULL")).scalar_one() == 3


def verify_matching(engine):
    from datetime import datetime

    now = datetime(2026, 12, 18, 9)
    with Session(engine) as session:
        session.add_all(
            [
                Order(
                    channel="mock",
                    channel_order_id=oid,
                    ordered_at=now,
                    status="NEW",
                    recipient_name="테스트",
                    recipient_zipcode="12345",
                )
                for oid in ("a", "b", "c")
            ]
        )
        session.commit()
        rows = [
            InvoiceRow("mock", "a", "CJ", "batch"),
            InvoiceRow("mock", "a", "CJ", "batch"),
            InvoiceRow("mock", "a", "OTHER", "batch"),
            InvoiceRow("mock", "b", "CJ", "batch"),
            InvoiceRow("mock", "b", "OTHER", "batch"),
            InvoiceRow("mock", "c", "CJ", "after-conflict"),
        ]
        first = match_invoices(session, rows, now)
        assert (first.total, first.matched, first.duplicates, len(first.conflicts)) == (6, 3, 1, 2)
        assert first.total == first.matched + first.duplicates + len(first.conflicts)
        assert len(first.shipment_ids) == 3 and first.reprocess_rows == [3, 4]
        again = match_invoices(session, rows, now)
        assert (again.total, again.matched, again.duplicates, len(again.conflicts)) == (6, 0, 4, 2)
        assert again.shipment_ids == []
        assert session.execute(text("SELECT COUNT(*) FROM shipments")).scalar_one() == 8


def verify_sales_planning(engine):
    """CI 서비스 DB에서 실제 SUM 반환 타입과 추천 경계·일일 배치를 검사한다."""
    from datetime import datetime, timedelta
    from fractions import Fraction

    from app.config import Settings
    from app.jobs import run_daily
    from app.models import InboundSchedule, OrderItem, Product
    from app.notify.base import ConsoleNotifier
    from app.services.inventory import daily_sales, stock_report
    from app.tracking.mock import MockTrackingClient

    now = datetime(2026, 12, 23, 9)
    with Session(engine) as session:
        session.add(Product(sku="CI-EXACT", name="가상 경계 상품", stock=31, incoming=0, lead_time_days=30, order_unit=10))
        session.add(
            Order(
                channel="mock",
                channel_order_id="ci-exact",
                ordered_at=now,
                status="NEW",
                recipient_name="가상",
                recipient_zipcode="00000",
                items=[OrderItem(sku="CI-EXACT", quantity=31)],
            )
        )
        session.commit()
        assert daily_sales(session, now, 30)["CI-EXACT"] == Fraction(31, 30)
        assert stock_report(session, now, 30, 0, 90)[0].reorder_qty == 0
        session.add(
            InboundSchedule(
                sku="CI-EXACT",
                reference="CI-EXACT-IN",
                expected_date=(now + timedelta(days=30)).date(),
                quantity=20,
                received_quantity=0,
                canceled=False,
            )
        )
        session.commit()
        report = stock_report(session, now, 30, 0, 90)[0]
        assert report.deductible_incoming == 20 and report.reorder_qty == 0
        assert not report.intermediate_stockout and not report.stockout_soon
        settings = Settings(sales_window_days=30, safety_days=0, slack_webhook_url="")
        result = run_daily(session, {}, MockTrackingClient({}), ConsoleNotifier(), settings, now)
        assert result["stockout_soon"] == 0


def main() -> None:
    url = guard(os.environ)  # Must run before opening any database connection.
    engine = create_engine(url)
    try:
        with engine.connect() as connection:
            version, database = connection.execute(text("SELECT VERSION(), DATABASE()")).one()
            if not version.startswith("8.4.") or database != "commerce_ops":
                raise RuntimeError("requires disposable MySQL 8.4 service")
        tables = set(inspect(engine).get_table_names())
        if not tables <= {"alembic_version"}:
            raise RuntimeError("refusing nonempty or existing application database")
        if "alembic_version" in tables:
            with engine.connect() as connection:
                if connection.execute(text("SELECT COUNT(*) FROM alembic_version")).scalar_one() != 0:
                    raise RuntimeError("refusing a database with an existing Alembic revision")
        config = Config(str(ROOT / "alembic.ini"))
        previous = os.environ.get("DATABASE_URL")
        os.environ["DATABASE_URL"] = url
        try:
            command.upgrade(config, "0002")
            seed_legacy(engine)
            verify_invalid_status(engine, config)
            command.upgrade(config, "0003")
            verify_migrated(engine)
            command.upgrade(config, "head")
            command.check(config)
            command.downgrade(config, "0003")
            command.downgrade(config, "0002")
            with engine.connect() as connection:
                assert connection.execute(text("SELECT status FROM orders ORDER BY id")).scalars().all() == [
                    "SHIPPED",
                    "SHIPPED",
                    "DELIVERED",
                    "CANCELED",
                    "DELIVERED",
                    "DELIVERED",
                ]
            command.upgrade(config, "head")
            command.check(config)
            verify_matching(engine)
            verify_sales_planning(engine)
            command.downgrade(config, "base")
        finally:
            if previous is None:
                os.environ.pop("DATABASE_URL", None)
            else:
                os.environ["DATABASE_URL"] = previous
    finally:
        engine.dispose()
    print("MYSQL_CI_PASS")


if __name__ == "__main__":
    main()
