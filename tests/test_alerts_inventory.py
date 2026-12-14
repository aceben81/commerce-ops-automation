from datetime import timedelta

from app.models import Product
from app.services.alerts import find_delayed, find_unshipped, refresh_tracking
from app.services.inventory import stock_report
from app.services.invoices import InvoiceRow, match_invoices
from app.services.orders import ingest_orders
from app.services.report import build_daily_message
from app.tracking.base import TrackingStatus
from app.tracking.mock import MockTrackingClient
from tests.conftest import NOW
from tests.test_orders_invoices import order


def test_unshipped_boundary(session):
    ingest_orders(session, [order("old", days_ago=2), order("new", days_ago=1), order("shipped", days_ago=5)])
    match_invoices(session, [InvoiceRow("smartstore", "shipped", "CJ대한통운", "111")], NOW)
    result = find_unshipped(session, NOW, after_days=2)
    assert [u.channel_order_id for u in result] == ["old"]


def test_delayed_uses_last_status_change(session):
    ingest_orders(session, [order("a", days_ago=6), order("b", days_ago=6), order("c", days_ago=6)])
    match_invoices(
        session,
        [
            InvoiceRow("smartstore", "a", "CJ", "A1"),
            InvoiceRow("smartstore", "b", "CJ", "B1"),
            InvoiceRow("smartstore", "c", "CJ", "C1"),
        ],
        NOW - timedelta(days=5),
    )
    client = MockTrackingClient(
        {
            "A1": TrackingStatus("집하", NOW - timedelta(days=4), False),  # 멈춤 → 지연
            "B1": TrackingStatus("배송출발", NOW - timedelta(hours=3), False),  # 정상
            "C1": TrackingStatus("배송완료", NOW - timedelta(days=4), True),  # 완료 → 제외
        }
    )
    assert refresh_tracking(session, client) == 3
    assert refresh_tracking(session, client) == 0  # 상태 변화 없으면 갱신 없음
    delayed = find_delayed(session, NOW, after_days=3)
    assert [(d.channel_order_id, d.last_status, d.days_stalled) for d in delayed] == [("a", "집하", 4)]


def test_delayed_without_any_tracking_result_uses_invoice_time(session):
    ingest_orders(session, [order("a", days_ago=6)])
    match_invoices(session, [InvoiceRow("smartstore", "a", "CJ", "A1")], NOW - timedelta(days=3))
    refresh_tracking(session, MockTrackingClient({}))
    [d] = find_delayed(session, NOW, after_days=3)
    assert d.last_status == "조회 결과 없음"


def test_stock_report_flags_and_reorder_rounding(session):
    session.add_all(
        [
            Product(sku="FAST", name="잘 팔림", stock=10, incoming=0, lead_time_days=14, order_unit=5),
            Product(sku="SLOW", name="안 팔림", stock=50, incoming=0, lead_time_days=14, order_unit=1),
            Product(sku="OK", name="적정", stock=100, incoming=0, lead_time_days=14, order_unit=1),
            Product(sku="INCOMING", name="입고 예정", stock=5, incoming=100, lead_time_days=14, order_unit=1),
        ]
    )
    session.commit()
    # 28일 동안 FAST 56개(하루 2개), OK 28개(하루 1개), INCOMING 28개(하루 1개)
    orders = []
    for d in range(28):
        orders += [
            order(f"f{d}", days_ago=d, sku="FAST", qty=2),
            order(f"o{d}", days_ago=d, sku="OK"),
            order(f"i{d}", days_ago=d, sku="INCOMING"),
        ]
    orders.append(order("too-old", days_ago=40, sku="SLOW", qty=100))  # 집계 기간 밖
    ingest_orders(session, orders)

    r = {s.sku: s for s in stock_report(session, NOW, window_days=28, safety_days=7, overstock_days=120)}
    assert r["FAST"].avg_daily_sales == 2.0 and r["FAST"].stockout_soon
    assert r["FAST"].reorder_qty == 35  # 2 × 21 − 10 = 32 → 5개 단위 올림
    assert r["SLOW"].overstock and r["SLOW"].days_of_cover is None
    assert not r["OK"].stockout_soon and not r["OK"].overstock and r["OK"].reorder_qty == 0
    assert not r["INCOMING"].stockout_soon  # 입고 예정분을 포함하면 충분


def test_canceled_orders_not_counted_as_sales(session):
    session.add(Product(sku="X", name="x", stock=1, lead_time_days=14))
    session.commit()
    ingest_orders(session, [order("c", sku="X", qty=50)])
    from app.models import Order

    session.query(Order).update({"status": "CANCELED"})
    session.commit()
    [r] = stock_report(session, NOW, 28, 7, 120)
    assert r.avg_daily_sales == 0


def test_no_message_when_nothing_to_report():
    assert build_daily_message([], [], []) is None
