"""Only temporary SQLite databases; never use runtime DATABASE_URL."""

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, inspect, text


@pytest.mark.parametrize("repeat", [False, True])
def test_legacy_upgrade_and_rollback(tmp_path, monkeypatch, repeat):
    url = f"sqlite:///{tmp_path / 'migration.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    command.upgrade(config, "0002")
    engine = create_engine(url)
    with engine.begin() as c:
        for oid, status, label in [
            (1, "SHIPPED", None),
            (2, "SHIPPED", "집하"),
            (3, "DELIVERED", None),
            (4, "CANCELED", "배송출발"),
            (5, "DELIVERED", "집하"),
            (6, "DELIVERED", None),
        ]:
            c.execute(
                text(
                    "INSERT INTO orders (id, channel, channel_order_id, ordered_at, status, "
                    "recipient_name, recipient_zipcode) VALUES (:id, 'mock', :oid, "
                    "'2026-12-01 09:00:00', :status, '테스트', '12345')"
                ),
                {"id": oid, "oid": str(oid), "status": status},
            )
            if oid != 6:
                c.execute(
                    text(
                        "INSERT INTO shipments (order_id, carrier, tracking_no, registered_to_channel, register_attempts, "
                        "last_status, last_status_at, created_at) VALUES (:id, 'mock', :oid, 0, 0, "
                        ":label, :at, '2026-12-02 09:00:00')"
                    ),
                    {"id": oid, "oid": str(oid), "label": label, "at": "2026-12-03 09:00:00" if label else None},
                )
    command.upgrade(config, "0003")
    command.upgrade(config, "head")
    command.check(config)
    with engine.connect() as c:
        assert c.execute(text("SELECT stage FROM shipments ORDER BY order_id")).scalars().all() == [
            "INVOICED",
            "PICKED_UP",
            "DELIVERED",
            "IN_TRANSIT",
            "DELIVERED",
        ]
        assert c.execute(text("SELECT status FROM orders ORDER BY id")).scalars().all() == [
            "NEW",
            "NEW",
            "NEW",
            "CANCELED",
            "NEW",
            "NEW",
        ]
        assert c.execute(text("SELECT count(*) FROM orders WHERE review_reason IS NOT NULL")).scalar() == 3
    command.downgrade(config, "0003")
    command.downgrade(config, "0002")
    with engine.connect() as c:
        assert c.execute(text("SELECT status FROM orders ORDER BY id")).scalars().all() == [
            "SHIPPED",
            "SHIPPED",
            "DELIVERED",
            "CANCELED",
            "DELIVERED",
            "DELIVERED",
        ]
    assert "stage" not in {col["name"] for col in inspect(engine).get_columns("shipments")}
    if repeat:
        command.upgrade(config, "0003")
        command.upgrade(config, "head")
        command.check(config)


@pytest.mark.parametrize("invalid_status", ["UNKNOWN", "canceled", "Canceled", "new", "delivered", "NEW ", " NEW", "CANCELED "])
def test_unknown_status_aborts_before_any_schema_or_data_change(tmp_path, monkeypatch, invalid_status):
    url = f"sqlite:///{tmp_path / 'invalid.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    command.upgrade(config, "0002")
    engine = create_engine(url)
    with engine.begin() as c:
        for oid, status in [(1, "SHIPPED"), (2, "CANCELED"), (3, invalid_status)]:
            c.execute(
                text(
                    "INSERT INTO orders (id, channel, channel_order_id, ordered_at, status, recipient_name, "
                    "recipient_zipcode) VALUES (:id, 'mock', :oid, '2026-12-01', :status, '테스트', '12345')"
                ),
                {"id": oid, "oid": str(oid), "status": status},
            )
    before_schema = {table: inspect(engine).get_columns(table) for table in ["orders", "shipments"]}
    with engine.connect() as c:
        before_orders = c.execute(text("SELECT * FROM orders ORDER BY id")).all()
    statements = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement.strip().split()[0].upper())

    # Includes Alembic's separate engine: even on nontransactional DDL no write may start.
    from sqlalchemy.engine import Engine

    event.listen(Engine, "before_cursor_execute", capture)
    try:
        with pytest.raises(RuntimeError, match="Unknown legacy order status"):
            command.upgrade(config, "0003")
    finally:
        event.remove(Engine, "before_cursor_execute", capture)
    assert not {"ALTER", "CREATE", "DROP", "UPDATE", "INSERT", "DELETE"}.intersection(statements)
    for table, columns in before_schema.items():
        assert [col["name"] for col in inspect(engine).get_columns(table)] == [col["name"] for col in columns]
    with engine.connect() as c:
        assert c.execute(text("SELECT * FROM orders ORDER BY id")).all() == before_orders
        assert c.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "0002"


@pytest.mark.parametrize("legacy_status", ["SHIPPED", "DELIVERED"])
def test_missing_shipment_cancel_is_not_resurrected_by_downgrade(tmp_path, monkeypatch, legacy_status):
    from sqlalchemy.orm import Session

    from app import queries
    from app.models import Order
    from app.services.orders import ingest_orders
    from tests.test_orders_invoices import order

    url = f"sqlite:///{tmp_path / 'cancel.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    command.upgrade(config, "0002")
    engine = create_engine(url)
    with engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO orders (channel, channel_order_id, ordered_at, status, recipient_name, recipient_zipcode) "
                "VALUES ('smartstore', 'x', '2026-12-01 09:00:00', :status, '테스트', '12345')"
            ),
            {"status": legacy_status},
        )
    command.upgrade(config, "0003")
    with Session(engine) as session:
        result = ingest_orders(session, [order("x").model_copy(update={"status": "CANCELED"})])
        o = session.query(Order).one()
        assert result.canceled == 1 and result.skipped_duplicates == 0
        assert o.review_reason == f"MIGRATION_MISSING_{legacy_status}_SHIPMENT"
        assert queries.find_order(session, "smartstore", "x")["status"] == "CANCELED"
    command.downgrade(config, "0003")
    command.downgrade(config, "0002")
    with engine.connect() as c:
        assert c.execute(text("SELECT status FROM orders")).scalar_one() == "CANCELED"
    command.upgrade(config, "0003")
    command.upgrade(config, "head")
    command.check(config)
    with engine.connect() as c:
        assert c.execute(text("SELECT status FROM orders")).scalar_one() == "CANCELED"


def test_streaming_option_is_scoped_to_preflight_select(tmp_path, monkeypatch):
    from sqlalchemy.engine import Engine

    url = f"sqlite:///{tmp_path / 'streaming.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    command.upgrade(config, "0002")
    seen = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        seen.append((statement.strip(), bool(context.execution_options.get("stream_results"))))
        assert not conn.get_execution_options().get("stream_results"), "streaming leaked into connection options"

    event.listen(Engine, "before_cursor_execute", capture)
    try:
        command.upgrade(config, "0003")
        command.upgrade(config, "head")
        command.check(config)
    finally:
        event.remove(Engine, "before_cursor_execute", capture)
    assert [statement for statement, streaming in seen if streaming] == ["SELECT status FROM orders"]
    assert any(statement.startswith("ALTER TABLE") and not streaming for statement, streaming in seen)
