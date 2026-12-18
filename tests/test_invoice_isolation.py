"""SQLite DB constraint tests, simulated missed prechecks, and real concurrent sessions are distinct."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.db import Base
from app.models import Order, Shipment
from app.services import invoices
from app.services.invoices import InvoiceRow, match_invoices
from app.services.orders import ingest_orders
from tests.conftest import NOW
from tests.test_orders_invoices import order


def row(oid, carrier="CJ", tracking="1"):
    return InvoiceRow("smartstore", oid, carrier, tracking)


def balanced(result):
    assert (
        result.total
        == (
            result.matched
            + result.duplicates
            + len(result.conflicts)
            + len(result.blocked_canceled)
            + len(result.manual_review)
            + len(result.unknown_orders)
        )
        == len(result.rows)
    )
    assert [r.row_number for r in result.rows] == list(range(1, result.total + 1))
    assert len(result.shipment_ids) == result.matched


def test_mixed_batch_isolates_conflicts_and_repeats(session):
    ingest_orders(session, [order(oid) for oid in ["a", "b", "c", "d", "cancel", "review"]])
    session.scalar(select(Order).where(Order.channel_order_id == "cancel")).status = "CANCELED"
    session.scalar(select(Order).where(Order.channel_order_id == "review")).review_reason = "MIGRATION_CONTRADICTION"
    session.commit()
    rows = [
        row("a"),
        row("a"),
        row("a", "OTHER"),
        row("a", tracking="2"),
        row("b"),
        row("b", "OTHER"),
        row("cancel"),
        row("review"),
        row("missing"),
        row("c", tracking="3"),
    ]
    result = match_invoices(session, rows, NOW)
    balanced(result)
    assert (result.matched, result.duplicates, len(result.conflicts)) == (3, 1, 3)
    assert [r.outcome for r in result.rows] == [
        "matched",
        "duplicate",
        "conflict",
        "conflict",
        "conflict",
        "matched",
        "canceled",
        "manual_review",
        "unknown_order",
        "matched",
    ]
    assert result.reprocess_rows == [3, 4, 5, 9]
    assert result.rows[6].action == "CANCELED_DO_NOT_RETRY"
    assert result.rows[7].action == "MANUAL_REVIEW_REQUIRED"
    assert session.scalar(select(func.count()).select_from(Shipment)) == 3
    a = session.scalar(select(Order).where(Order.channel_order_id == "a"))
    assert (a.shipment.carrier, a.shipment.tracking_no) == ("CJ", "1")
    again = match_invoices(session, rows, NOW)
    balanced(again)
    assert again.matched == 0 and again.duplicates == 4 and len(again.conflicts) == 3
    assert again.shipment_ids == []


@pytest.mark.parametrize("same_order", [False, True])
def test_actual_unique_violation_with_simulated_missed_precheck(session, monkeypatch, same_order):
    ingest_orders(session, [order(oid) for oid in ["a", "b", "c"]])
    match_invoices(session, [row("a")], NOW)
    original = invoices._existing_invoice
    missed = False

    def miss_once(session, order, row, **kwargs):
        nonlocal missed
        if not missed:
            missed = True
            return None
        return original(session, order, row, **kwargs)

    monkeypatch.setattr(invoices, "_existing_invoice", miss_once)
    # Real DB UNIQUE failure; only the initial precheck miss is simulated, not concurrency.
    result = match_invoices(session, [row("a" if same_order else "b"), row("c", tracking="3")], NOW)
    balanced(result)
    assert result.duplicates == int(same_order)
    assert len(result.conflicts) == int(not same_order)
    assert result.matched == 1
    assert session.scalar(select(func.count()).select_from(Shipment)) == 2


@pytest.mark.parametrize("failure", ["not_null", "unique_other", "system"])
def test_unrelated_failure_rolls_back_all_released_savepoints(tmp_path, failure):
    engine = create_engine(f"sqlite:///{tmp_path / 'rollback.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        ingest_orders(session, [order("a"), order("b")])

        def fail_on_second(session, context, instances):
            if any(isinstance(obj, Shipment) and obj.tracking_no == "2" for obj in session.new):
                if failure == "system":
                    raise RuntimeError("simulated storage failure")
                if failure == "unique_other":
                    import sqlite3

                    try:
                        session.connection().exec_driver_sql("CREATE TEMP TABLE other_unique (value INTEGER UNIQUE)")
                        session.connection().exec_driver_sql("INSERT INTO other_unique VALUES (1), (1)")
                    except IntegrityError as error:
                        assert isinstance(error.orig, sqlite3.IntegrityError)
                        raise
                else:
                    for obj in session.new:
                        if isinstance(obj, Shipment):
                            obj.carrier = None

        event.listen(session, "before_flush", fail_on_second)
        with pytest.raises(RuntimeError if failure == "system" else IntegrityError):
            match_invoices(session, [row("a"), row("b", tracking="2")], NOW)
        event.remove(session, "before_flush", fail_on_second)
        assert session.scalar(select(func.count()).select_from(Shipment)) == 0
    # Verify using a distinct connection: SQLite RELEASE must not have committed row a.
    with Session(engine) as observer:
        assert observer.scalar(select(func.count()).select_from(Shipment)) == 0
    engine.dispose()


def test_real_concurrent_sqlite_sessions_surface_lock_and_retry_safely(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'concurrent.db'}", connect_args={"check_same_thread": False, "timeout": 2})
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        ingest_orders(session, [order("a"), order("b")])
    barrier = Barrier(2)
    original = invoices._existing_invoice

    def synchronize(session, order, row, **kwargs):
        result = original(session, order, row, **kwargs)
        if not kwargs.get("current"):
            barrier.wait(timeout=5)
        return result

    monkeypatch.setattr(invoices, "_existing_invoice", synchronize)

    def worker(oid):
        with Session(engine) as session:
            try:
                return oid, match_invoices(session, [row(oid)], NOW)
            except OperationalError as error:
                assert "locked" in str(error.orig)
                return oid, None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(worker, ["a", "b"]))
    assert sum(result is not None and result.matched == 1 for _, result in results) == 1
    [loser] = [oid for oid, result in results if result is None]
    monkeypatch.setattr(invoices, "_existing_invoice", original)
    with Session(engine) as observer:
        assert observer.scalar(select(func.count()).select_from(Shipment)) == 1
        retried = match_invoices(observer, [row(loser)], NOW)
        balanced(retried)
        assert retried.matched == 0 and len(retried.conflicts) == 1
    engine.dispose()


def test_daily_exposes_row_outcomes_and_reprocessing_without_raw_values(session):
    from app.config import Settings
    from app.jobs import run_daily
    from app.notify.base import ConsoleNotifier
    from app.tracking.mock import MockTrackingClient

    ingest_orders(session, [order("a"), order("b"), order("cancel"), order("review")])
    session.scalar(select(Order).where(Order.channel_order_id == "cancel")).status = "CANCELED"
    session.scalar(select(Order).where(Order.channel_order_id == "review")).review_reason = "MIGRATION_CONTRADICTION"
    session.commit()
    notifier = ConsoleNotifier()
    output = run_daily(
        session,
        {},
        MockTrackingClient({}),
        notifier,
        Settings(),
        NOW,
        invoice_rows=[
            row("a", tracking="PRIVATE_TRACKING"),
            row("b", tracking="PRIVATE_TRACKING"),
            row("cancel"),
            row("review"),
            row("missing"),
        ],
    )
    assert output["invoices_matched"] == 1
    result = output["invoice_matching"]
    assert result["total"] == 5 and result["reprocess_rows"] == [2, 5]
    assert [r["outcome"] for r in result["rows"]] == ["matched", "conflict", "canceled", "manual_review", "unknown_order"]
    assert "PRIVATE_TRACKING" not in str(result)
    assert "TRACKING_IN_USE" in notifier.sent[0] and "재처리 제외" in notifier.sent[0]


@pytest.mark.parametrize(
    "code,message,expected",
    [
        (1062, "Duplicate entry 'redacted' for key 'shipments.uq_carrier_tracking'", True),
        (1062, "Duplicate entry 'redacted' for key 'shipments.order_id'", True),
        (1062, "Duplicate entry 'redacted' for key 'uq_carrier_tracking'", True),
        (1062, "Duplicate entry 'redacted' for key 'other.order_id'", False),
        (1062, "Duplicate entry 'redacted' for key 'PRIMARY'", False),
        (1452, "foreign key violation", False),
        (1213, "deadlock", False),
    ],
)
def test_mysql_error_classification_is_simulated_not_live_mysql(code, message, expected):
    from pymysql.err import IntegrityError as MySQLIntegrityError

    error = IntegrityError("redacted statement", {}, MySQLIntegrityError(code, message))
    assert invoices._shipment_unique_race(error) is expected


def test_existing_session_refreshes_cancellation_committed_by_another_session(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'cancel_concurrent.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        ingest_orders(session, [order("a")])
    with Session(engine, expire_on_commit=False) as stale:
        cached = stale.scalar(select(Order))
        assert cached.status == "NEW"
        with Session(engine) as canceling:
            canceled = canceling.scalar(select(Order))
            canceled.status = "CANCELED"
            canceling.commit()
        result = match_invoices(stale, [row("a")], NOW)
        balanced(result)
        assert result.blocked_canceled == ["smartstore:a"]
        assert result.matched == 0 and cached.status == "CANCELED"
    with Session(engine) as observer:
        assert observer.scalar(select(func.count()).select_from(Shipment)) == 0
    engine.dispose()
