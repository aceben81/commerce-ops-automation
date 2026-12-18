from datetime import timedelta

import pytest
from sqlalchemy import select

from app import queries
from app.channels.smartstore_mock import SmartStoreMockAdapter
from app.config import Settings
from app.demo import SAMPLE
from app.models import Order
from app.services.alerts import find_delayed, find_unshipped, manual_reviews, refresh_tracking
from app.services.inventory import daily_sales
from app.services.invoices import InvoiceRow, match_invoices, register_pending_invoices
from app.services.orders import ingest_orders
from app.tracking.base import TrackingStatus
from app.tracking.mock import MockTrackingClient
from tests.conftest import NOW
from tests.test_orders_invoices import order


def prepare(session):
    ingest_orders(session, [order("x")])
    match_invoices(session, [InvoiceRow("smartstore", "x", "CJ", "1")], NOW - timedelta(days=5))
    return session.scalar(select(Order))


def event(session, label, at, delivered=False):
    return refresh_tracking(session, MockTrackingClient({"1": TrackingStatus(label, at, delivered)}))


@pytest.mark.parametrize("first", [None, "NEW"])
def test_cancel_reingestion_is_sticky_and_blocks_matching(session, first):
    original = order("x").model_copy(update={"status": first})
    cancel = original.model_copy(update={"status": "CANCELED"})
    ingest_orders(session, [original, cancel, original])
    ingest_orders(session, [original])
    o = session.scalar(select(Order))
    assert o.status == "CANCELED"
    assert match_invoices(session, [InvoiceRow("smartstore", "x", "CJ", "1")], NOW).blocked_canceled
    assert o.shipment is None
    assert not daily_sales(session, NOW, 28)
    assert not find_unshipped(session, NOW, 2)


def test_cancel_preserves_invoice_and_stops_retry(session):
    o = prepare(session)
    adapter = SmartStoreMockAdapter(SAMPLE / "smartstore_orders.json", fail_register_times=1)
    register_pending_invoices(session, {"smartstore": adapter})
    ingest_orders(session, [order("x").model_copy(update={"status": "CANCELED"})])
    attempts = o.shipment.register_attempts
    assert register_pending_invoices(session, {"smartstore": adapter}).registered == 0
    assert o.shipment.register_attempts == attempts == 1
    assert not adapter.registered
    assert o.shipment.stage == "INVOICED"
    assert not find_delayed(session, NOW, 1)
    assert event(session, "집하", NOW) == 1
    assert o.status == "CANCELED" and o.review_reason == "PICKUP_AFTER_CANCEL"
    assert manual_reviews(session)[0]["reason"] == "PICKUP_AFTER_CANCEL"
    assert event(session, "집하", NOW) == 0


def test_cancel_after_pickup_is_manual_and_not_automatic(session):
    o = prepare(session)
    event(session, "집하", NOW - timedelta(days=2))
    ingest_orders(session, [order("x").model_copy(update={"status": "CANCELED"})])
    assert o.status == "NEW" and o.review_reason == "CANCEL_AFTER_PICKUP"
    assert not find_delayed(session, NOW, 1)
    adapter = SmartStoreMockAdapter(SAMPLE / "smartstore_orders.json")
    register_pending_invoices(session, {"smartstore": adapter})
    assert not adapter.registered


def test_events_are_monotone_and_unknown_does_not_pick_up(session):
    o = prepare(session)
    assert event(session, "알수없음", NOW) == 0
    assert o.shipment.stage == "INVOICED"
    assert event(session, "배송출발", NOW - timedelta(days=2)) == 1
    assert o.shipment.stage == "IN_TRANSIT"
    assert event(session, "집하", NOW - timedelta(days=1)) == 0  # newer time, lower stage
    assert event(session, "배송완료", NOW - timedelta(days=3), True) == 0  # higher stage, old time
    assert event(session, "배송완료", NOW - timedelta(days=2), True) == 0  # same timestamp, ambiguous
    assert event(session, "배송완료", NOW, True) == 1
    assert event(session, "배송완료", NOW, True) == 0
    result = queries.find_order(session, "smartstore", "x")
    assert result["status"] == "DELIVERED" and result["order_status"] == "NEW"
    assert result["shipment"]["stage"] == "DELIVERED"
    assert not find_delayed(session, NOW + timedelta(days=10), 1)


def test_separate_delay_clocks_and_boundaries(session):
    o = prepare(session)
    assert not find_unshipped(session, NOW, 2)  # NEW alone is insufficient
    assert not find_delayed(session, NOW - timedelta(microseconds=1), 1, 5)
    [d] = find_delayed(session, NOW, 1, 5)
    assert d.delay_kind == "AWAITING_PICKUP" and d.since == o.shipment.created_at
    event(session, "송장발급", NOW - timedelta(days=1))
    assert find_delayed(session, NOW, 1, 5)[0].since == o.shipment.created_at
    event(session, "집하", NOW)
    assert event(session, "집하", NOW + timedelta(days=1)) == 0
    assert not find_delayed(session, NOW + timedelta(days=3, microseconds=-1), 3, 5)
    [d] = find_delayed(session, NOW + timedelta(days=3), 3, 5)
    assert d.delay_kind == "IN_TRANSIT" and d.since == NOW
    assert queries.delayed_shipments(session, Settings(stalled_after_days=3, pickup_after_days=5), NOW) == []


def test_daily_refreshes_pickup_before_processing_cancellation(session):
    from app.jobs import run_daily
    from app.notify.base import ConsoleNotifier

    o = prepare(session)

    class CancelAdapter(SmartStoreMockAdapter):
        def fetch_orders(self, since):
            return [order("x").model_copy(update={"status": "CANCELED"})]

    adapter = CancelAdapter(SAMPLE / "smartstore_orders.json")
    run_daily(
        session,
        {"smartstore": adapter},
        MockTrackingClient({"1": TrackingStatus("집하", NOW - timedelta(days=1), False)}),
        ConsoleNotifier(),
        Settings(),
        NOW,
    )
    assert o.status == "NEW" and o.review_reason == "CANCEL_AFTER_PICKUP"
    assert adapter.registered == {}


@pytest.mark.parametrize("channel", ["smartstore", "coupang"])
def test_adapter_does_not_filter_old_cancellations(tmp_path, channel):
    import json

    from app.channels.coupang_mock import CoupangMockAdapter

    if channel == "smartstore":
        data = {
            "data": {
                "contents": [
                    {
                        "productOrderId": "old",
                        "order": {"orderDate": "2020-01-01T09:00:00"},
                        "productOrder": {
                            "status": "CANCELED",
                            "shippingAddress": {"name": "테스트", "zipCode": "12345"},
                            "sellerProductCode": "X",
                            "quantity": 1,
                        },
                    }
                ]
            }
        }
        adapter_cls = SmartStoreMockAdapter
    else:
        data = {
            "data": [
                {
                    "orderId": "old",
                    "orderedAt": "2020-01-01T09:00:00",
                    "status": "CANCELED",
                    "receiver": {"name": "테스트", "postCode": "12345"},
                    "orderItems": [{"externalVendorSkuCode": "X", "shippingCount": 1}],
                }
            ]
        }
        adapter_cls = CoupangMockAdapter
    path = tmp_path / "orders.json"
    path.write_text(json.dumps(data))
    [canceled] = adapter_cls(path).fetch_orders(NOW)
    assert canceled.status == "CANCELED"


def test_daily_tracking_calls_once_per_pending_or_new_and_never_completed(session):
    from collections import Counter

    from app.jobs import run_daily
    from app.notify.base import ConsoleNotifier

    ingest_orders(session, [order(oid) for oid in ["pending", "done", "canceled", "new"]])
    match_invoices(session, [InvoiceRow("smartstore", oid, "CJ", oid) for oid in ["pending", "done", "canceled"]], NOW)
    done = session.scalar(select(Order).where(Order.channel_order_id == "done"))
    done.shipment.stage = "DELIVERED"
    ingest_orders(session, [order("canceled").model_copy(update={"status": "CANCELED"})])

    class CountingClient(MockTrackingClient):
        def __init__(self):
            super().__init__({oid: TrackingStatus("집하", NOW, False) for oid in ["pending", "canceled", "new"]})
            self.calls = []

        def latest(self, carrier, tracking_no):
            self.calls.append(tracking_no)
            return super().latest(carrier, tracking_no)

    client = CountingClient()
    run_daily(
        session,
        {},
        client,
        ConsoleNotifier(),
        Settings(),
        NOW,
        invoice_rows=[InvoiceRow("smartstore", oid, "CJ", oid) for oid in ["pending", "new"]],
    )
    assert Counter(client.calls) == {"pending": 1, "canceled": 1, "new": 1}
    canceled = session.scalar(select(Order).where(Order.channel_order_id == "canceled"))
    assert canceled.status == "CANCELED" and canceled.review_reason == "PICKUP_AFTER_CANCEL"
    assert canceled.shipment.stage == "PICKED_UP"
    assert done.shipment.stage == "DELIVERED"
    client.calls.clear()
    assert refresh_tracking(session, client, shipment_ids=[]) == 0
    assert client.calls == []


@pytest.mark.parametrize("picked_up", [False, True])
def test_cancel_counts_only_real_transitions_and_preserves_migration_reason(session, picked_up):
    o = prepare(session)
    if picked_up:
        event(session, "집하", NOW)
    o.review_reason = "MIGRATION_CONTRADICTION"
    session.commit()
    cancel = order("x").model_copy(update={"status": "CANCELED"})
    first = ingest_orders(session, [cancel])
    assert first.skipped_duplicates == 0
    assert first.canceled == (0 if picked_up else 1)
    assert first.manual_review == (["smartstore:x"] if picked_up else [])
    reason = o.review_reason
    assert "MIGRATION_CONTRADICTION" in reason
    if picked_up:
        assert reason.split("|") == ["MIGRATION_CONTRADICTION", "CANCEL_AFTER_PICKUP"]
    again = ingest_orders(session, [cancel, cancel, order("x")])
    assert (again.canceled, again.manual_review, again.skipped_duplicates) == (0, [], 3)
    assert o.review_reason == reason


def test_pickup_after_cancel_keeps_existing_migration_review_reason(session):
    o = prepare(session)
    o.review_reason = "MIGRATION_CONTRADICTION"
    ingest_orders(session, [order("x").model_copy(update={"status": "CANCELED"})])
    assert event(session, "집하", NOW) == 1
    assert o.review_reason.split("|") == ["MIGRATION_CONTRADICTION", "PICKUP_AFTER_CANCEL"]
