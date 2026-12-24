"""입고 계획의 날짜 경계·기존 호환·수량 제약 및 이관 회귀."""

from datetime import UTC, timedelta
from decimal import Decimal

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import InboundSchedule, Order, OrderItem, Product
from app.services.inventory import inbound_plan, inbound_rows, stock_report
from tests.conftest import NOW


def schedule(day, qty=10, received=0, canceled=False, ref="ref"):
    return InboundSchedule(
        sku="SKU",
        reference=ref,
        expected_date=NOW.date() + timedelta(days=day),
        quantity=qty,
        received_quantity=received,
        canceled=canceled,
    )


def product(stock=10):
    return Product(sku="SKU", name="테스트 상품", stock=stock, incoming=999, lead_time_days=5, order_unit=4)


@pytest.mark.parametrize("day,expected", [(0, 10), (1, 10), (2, 0), (-1, 0), (6, 0)])
def test_arrival_boundary(day, expected):
    p = inbound_plan(product(), [schedule(day)], 10, NOW, 5)
    assert p["deductible_incoming"] == expected
    assert p["overdue_incoming"] == (10 if day < 0 else 0)
    assert p["intermediate_stockout"] is True


def test_multiple_partial_and_horizon():
    rows = [schedule(1, 30, 10), schedule(3, 20), schedule(5, 100), schedule(6, 100)]
    p = inbound_plan(product(), rows, 10, NOW, 5)
    assert p["remaining"] == 240
    assert p["deductible_incoming"] == 140
    assert p["depletion_at"] == (NOW + timedelta(days=25)).isoformat()
    assert not p["intermediate_stockout"]


@pytest.mark.parametrize("rows", [[schedule(0, 10, 10)], [schedule(0, canceled=True)]])
def test_history_disables_legacy_even_when_closed(rows):
    p = inbound_plan(product(), rows, 10, NOW, 5)
    assert p["schedule_known"] and p["remaining"] == p["deductible_incoming"] == 0


def test_no_sales_and_today_before_sales():
    assert inbound_plan(product(0), [schedule(0)], 10, NOW, 1)["deductible_incoming"] == 10
    p = inbound_plan(product(), [schedule(2)], 0, NOW, 5)
    assert p["depletion_at"] is None and not p["intermediate_stockout"]


def test_legacy_unknown_and_no_display_rounding(session):
    session.add(product(stock=0))
    session.add(
        Order(
            channel="mock",
            channel_order_id="sale",
            ordered_at=NOW,
            status="NEW",
            recipient_name="가상",
            recipient_zipcode="00000",
            items=[OrderItem(sku="SKU", quantity=1)],
        )
    )
    session.add(
        Order(
            channel="mock",
            channel_order_id="cancel",
            ordered_at=NOW,
            status="CANCELED",
            recipient_name="가상",
            recipient_zipcode="00000",
            items=[OrderItem(sku="SKU", quantity=999)],
        )
    )
    session.commit()
    legacy = stock_report(session, NOW, 30, 2, 90)[0]
    assert not legacy.schedule_known and legacy.incoming == 999 and legacy.reorder_qty == 0
    session.add(schedule(1, 1, 1))
    session.commit()
    planned = stock_report(session, NOW, 30, 2, 90)[0]
    assert planned.incoming == 0 and planned.reorder_qty == 4 and planned.intermediate_stockout
    assert planned == stock_report(session, NOW, 30, 2, 90)[0]
    assert session.get(Product, "SKU").stock == 0


def test_states_delay_kst_and_read_only(session):
    session.add(product())
    session.flush()
    session.add_all(
        [
            schedule(-1, ref="late"),
            schedule(0, received=3, ref="today"),
            schedule(-1, received=10, ref="done"),
            schedule(-1, canceled=True, ref="canceled"),
        ]
    )
    session.commit()
    rows = inbound_rows(session, NOW)
    assert {r["state"] for r in rows} == {"PLANNED", "PARTIAL", "COMPLETED", "CANCELED"}
    assert [r["reference"] for r in inbound_rows(session, NOW, True)] == ["late"]
    assert inbound_rows(session, NOW) == rows
    from datetime import datetime

    assert len(inbound_rows(session, datetime(2026, 12, 13, 16, tzinfo=UTC), True)) == 1
    assert session.get(Product, "SKU").stock == 10


@pytest.mark.parametrize("qty,received", [(-1, 0), (10, -1), (10, 11)])
def test_database_quantity_constraints(session, qty, received):
    session.add(product())
    session.flush()
    session.add(schedule(0, qty, received))
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


def test_duplicate_reference(session):
    session.add(product())
    session.flush()
    session.add_all([schedule(0), schedule(1)])
    with pytest.raises(IntegrityError):
        session.flush()
    session.rollback()


def test_migration_existing_product_round_trip(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'migration.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    cfg = Config()
    cfg.set_main_option("script_location", "migrations")
    engine = create_engine(url)
    command.upgrade(cfg, "0003")
    with engine.begin() as c:
        c.execute(text("INSERT INTO products VALUES ('SKU', 'fake', 10, 25, 5, 4)"))
    command.upgrade(cfg, "0004")
    command.check(cfg)
    with Session(engine) as s:
        p = s.get(Product, "SKU")
        assert p.incoming == 25
        assert not stock_report(s, NOW, 30, 2, 90)[0].schedule_known
        s.add(schedule(1))
        s.commit()
    command.downgrade(cfg, "0003")
    assert "inbound_schedules" not in inspect(engine).get_table_names()
    command.upgrade(cfg, "head")
    command.check(cfg)
    with Session(engine) as s:
        assert s.get(Product, "SKU").incoming == 25
        assert inbound_rows(s, NOW) == []  # downgrade loses schedule detail, never rewrites stock/incoming
    engine.dispose()


def test_negative_stock_and_late_gap():
    p = inbound_plan(product(-5), [schedule(0)], 10, NOW, 1)
    assert p["depletion_at"] == (NOW + timedelta(days=0.5)).isoformat()
    p = inbound_plan(product(10), [schedule(2, 1000)], 10, NOW, 5)
    assert p["deductible_incoming"] == 0 and p["intermediate_stockout"]
    assert p["depletion_at"] == (NOW + timedelta(days=1)).isoformat()


@pytest.mark.parametrize("incoming", [False, True])
def test_review_exact_31_over_30(session, incoming):
    p = product(31)
    p.incoming = 0
    p.lead_time_days = 30
    p.order_unit = 10
    session.add(p)
    session.add(
        Order(
            channel="mock",
            channel_order_id="boundary",
            ordered_at=NOW,
            status="NEW",
            recipient_name="가상",
            recipient_zipcode="00000",
            items=[OrderItem(sku="SKU", quantity=31)],
        )
    )
    if incoming:
        session.add(schedule(30, 20))
    session.commit()
    report = stock_report(session, NOW, 30, 0, 90)[0]
    assert report.reorder_qty == 0
    assert report.deductible_incoming == (20 if incoming else 0)
    assert not report.stockout_soon and not report.intermediate_stockout
    if incoming:
        assert report.depletion_at > (NOW + timedelta(days=30)).isoformat()


@pytest.mark.parametrize("stock,unit,expected", [(30, 10, 10), (21, 10, 10), (11, 10, 20), (31, 10, 0)])
def test_exact_shortfall_units(session, stock, unit, expected):
    p = product(stock)
    p.incoming = 0
    p.lead_time_days = 30
    p.order_unit = unit
    session.add(p)
    session.add(
        Order(
            channel="mock",
            channel_order_id="units",
            ordered_at=NOW,
            status="NEW",
            recipient_name="가상",
            recipient_zipcode="00000",
            items=[OrderItem(sku="SKU", quantity=31)],
        )
    )
    session.commit()
    assert stock_report(session, NOW, 30, 0, 90)[0].reorder_qty == expected


def test_fraction_multiple_boundary_arrivals():
    from fractions import Fraction

    p = product(31)
    plan = inbound_plan(p, [schedule(30, 31), schedule(60, 31)], Fraction(31, 30), NOW, 90)
    assert plan["deductible_incoming"] == 62
    assert not plan["intermediate_stockout"]
    assert plan["depletion_at"] == (NOW + timedelta(days=90)).isoformat()


def test_inbound_notification_only_and_closed_excluded(session):
    from app.services.report import build_daily_message

    session.add(product())
    session.flush()
    session.add_all(
        [schedule(-2, 10, 3, ref="late"), schedule(-3, 10, 10, ref="done"), schedule(-4, canceled=True, ref="cancel")]
    )
    session.commit()
    message = build_daily_message([], [], [], inbound=inbound_rows(session, NOW, True))
    assert "입고 지연 1건 일정" in message and "2일 지연" in message and "미입고 잔량 7개" in message
    assert build_daily_message([], [], []) is None


def test_review_depletion_overflow():
    from fractions import Fraction

    result = inbound_plan(product(100000), [], Fraction(1, 30), NOW, 30)
    assert result["depletion_at"] is None
    assert result["depletion_reason"] == "OUT_OF_RANGE"


@pytest.mark.parametrize("stock,quantity", [(100000, 0), (1, 100000)])
def test_large_stock_or_inbound_keeps_exact_decisions(stock, quantity):
    from fractions import Fraction

    p = product(stock)
    rows = [schedule(0, quantity)] if quantity else []
    result = inbound_plan(p, rows, Fraction(1, 30), NOW, 30)
    assert result["depletion_at"] is None and result["depletion_reason"] == "OUT_OF_RANGE"
    assert not result["intermediate_stockout"]
    assert inbound_plan(p, rows, Fraction(0), NOW, 30)["depletion_reason"] == "NO_SALES"


def test_inbound_demo_new_database_only(tmp_path):
    from app.demo_inbound import create_demo

    path = tmp_path / "demo.db"
    with pytest.raises(ValueError):
        create_demo(path, False)
    assert not path.exists()
    create_demo(path, True)
    before = path.read_bytes()
    with pytest.raises(FileExistsError):
        create_demo(path, True)
    assert path.read_bytes() == before


@pytest.mark.parametrize("total", [31, Decimal("31")])
def test_daily_sales_exact_database_types(total):
    from fractions import Fraction

    from app.services.inventory import daily_sales

    class Result:
        def all(self):
            return [("SKU", total)]

    class AggregateSession:
        def execute(self, statement):
            return Result()

    assert daily_sales(AggregateSession(), NOW, 30) == {"SKU": Fraction(31, 30)}
