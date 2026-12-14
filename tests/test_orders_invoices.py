from datetime import timedelta

from sqlalchemy import func, select

from app.channels.base import ChannelError
from app.channels.smartstore_mock import SmartStoreMockAdapter
from app.demo import SAMPLE
from app.models import Order, Shipment
from app.schemas import CommonOrder
from app.services.invoices import InvoiceRow, match_invoices, read_invoices_csv, register_pending_invoices
from app.services.orders import ingest_orders
from tests.conftest import NOW


def order(oid, channel="smartstore", days_ago=3, sku="DESK-1200", qty=1):
    return CommonOrder(
        channel=channel,
        channel_order_id=oid,
        ordered_at=NOW - timedelta(days=days_ago),
        recipient_name="김테스트",
        recipient_zipcode="12345",
        items=[{"sku": sku, "quantity": qty}],
    )


def test_ingest_is_idempotent(session):
    r1 = ingest_orders(session, [order("1"), order("2"), order("2")])
    r2 = ingest_orders(session, [order("1"), order("3")])
    assert (r1.created, r1.skipped_duplicates) == (2, 1)
    assert (r2.created, r2.skipped_duplicates) == (1, 1)
    assert session.scalar(select(func.count()).select_from(Order)) == 3


def test_same_order_id_on_different_channels_is_not_duplicate(session):
    r = ingest_orders(session, [order("1", "smartstore"), order("1", "coupang")])
    assert r.created == 2


def test_match_invoices_handles_unknown_and_conflict(session):
    ingest_orders(session, [order("1"), order("2")])
    r1 = match_invoices(
        session, [InvoiceRow("smartstore", "1", "CJ대한통운", "111"), InvoiceRow("smartstore", "404", "CJ대한통운", "222")], NOW
    )
    assert r1.matched == 1 and r1.unknown_orders == ["smartstore:404"]
    # 같은 송장 재입력은 무시, 다른 송장은 덮어쓰지 않고 충돌로 보고
    r2 = match_invoices(
        session, [InvoiceRow("smartstore", "1", "CJ대한통운", "111"), InvoiceRow("smartstore", "1", "CJ대한통운", "333")], NOW
    )
    assert r2.matched == 0 and len(r2.conflicts) == 1
    assert session.scalar(select(Shipment.tracking_no)) == "111"
    assert session.scalar(select(Order.status).where(Order.channel_order_id == "1")) == "SHIPPED"


def test_register_retries_then_succeeds(session):
    adapter = SmartStoreMockAdapter(SAMPLE / "smartstore_orders.json", fail_register_times=1)
    ingest_orders(session, [order("1")])
    match_invoices(session, [InvoiceRow("smartstore", "1", "CJ대한통운", "111")], NOW)

    first = register_pending_invoices(session, {"smartstore": adapter})
    assert first.registered == 0 and len(first.failed) == 1
    second = register_pending_invoices(session, {"smartstore": adapter})
    assert second.registered == 1
    assert adapter.registered == {"1": ("CJ대한통운", "111")}
    # 이미 등록된 건은 다시 보내지 않는다
    assert register_pending_invoices(session, {"smartstore": adapter}).registered == 0


def test_register_gives_up_after_max_attempts(session):
    adapter = SmartStoreMockAdapter(SAMPLE / "smartstore_orders.json", fail_register_times=99)
    ingest_orders(session, [order("1")])
    match_invoices(session, [InvoiceRow("smartstore", "1", "CJ대한통운", "111")], NOW)
    results = [register_pending_invoices(session, {"smartstore": adapter}, max_attempts=2) for _ in range(3)]
    assert len(results[0].failed) == 1
    assert len(results[1].gave_up) == 1
    assert results[2].failed == [] and results[2].gave_up == []  # 포기한 건은 더 시도하지 않음


def test_non_retryable_error_gives_up_immediately(session):
    class Rejecting(SmartStoreMockAdapter):
        def register_invoice(self, *a):
            raise ChannelError("이미 취소된 주문", retryable=False)

    ingest_orders(session, [order("1")])
    match_invoices(session, [InvoiceRow("smartstore", "1", "CJ대한통운", "111")], NOW)
    r = register_pending_invoices(session, {"smartstore": Rejecting(SAMPLE / "smartstore_orders.json")})
    assert len(r.gave_up) == 1


def test_read_invoices_csv_strips_bom_and_spaces(tmp_path):
    f = tmp_path / "inv.csv"
    f.write_text("﻿채널,주문번호,택배사,운송장번호\nsmartstore , 1 ,CJ대한통운, 111 \n", encoding="utf-8")
    assert read_invoices_csv(f) == [InvoiceRow("smartstore", "1", "CJ대한통운", "111")]
