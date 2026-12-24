"""송장 매칭: 주문번호 ↔ 운송장번호를 연결하고 판매채널에 송장을 등록한다.

- 입력은 출고 담당자가 받는 "주문번호, 택배사, 운송장번호" 목록(CSV/시트 행)
- 채널 등록 실패는 재시도 가능한 오류만 다음 실행에서 다시 시도하고, max_attempts를 넘으면 사람에게 넘긴다
"""

import csv
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.channels.base import ChannelAdapter, ChannelError
from app.models import Order, Shipment


@dataclass
class InvoiceRow:
    channel: str
    channel_order_id: str
    carrier: str
    tracking_no: str


@dataclass(frozen=True)
class MatchRowResult:
    row_number: int
    channel: str
    channel_order_id: str
    outcome: str
    reason: str
    action: str


@dataclass
class MatchResult:
    matched: int = 0
    shipment_ids: list[int] = field(default_factory=list)
    blocked_canceled: list[str] = field(default_factory=list)
    unknown_orders: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)
    duplicates: int = 0
    manual_review: list[str] = field(default_factory=list)
    total: int = 0
    reprocess_rows: list[int] = field(default_factory=list)
    rows: list[MatchRowResult] = field(default_factory=list)

    def record(self, number: int, row: InvoiceRow, outcome: str, reason: str) -> None:
        action = {
            "matched": "NONE",
            "duplicate": "NONE",
            "conflict": "FIX_INPUT_THEN_REPROCESS",
            "unknown_order": "FIX_INPUT_THEN_REPROCESS",
            "canceled": "CANCELED_DO_NOT_RETRY",
            "manual_review": "MANUAL_REVIEW_REQUIRED",
        }[outcome]
        self.rows.append(MatchRowResult(number, row.channel, row.channel_order_id, outcome, reason, action))
        if action == "FIX_INPUT_THEN_REPROCESS":
            self.reprocess_rows.append(number)
        label = f"{row.channel}:{row.channel_order_id}"
        if outcome == "matched":
            self.matched += 1
        elif outcome == "duplicate":
            self.duplicates += 1
        elif outcome == "conflict":
            self.conflicts.append(f"{label} ({reason})")
        elif outcome == "canceled":
            self.blocked_canceled.append(label)
        elif outcome == "manual_review":
            self.manual_review.append(label)
        else:
            self.unknown_orders.append(label)


@dataclass
class RegisterResult:
    registered: int = 0
    failed: list[str] = field(default_factory=list)
    gave_up: list[str] = field(default_factory=list)


def read_invoices_csv(path: Path) -> list[InvoiceRow]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        return [
            InvoiceRow(r["채널"].strip(), r["주문번호"].strip(), r["택배사"].strip(), r["운송장번호"].strip())
            for r in csv.DictReader(f)
        ]


def _shipment_unique_race(error: IntegrityError) -> bool:
    """Only the two shipment business keys, never other integrity/system errors."""
    orig = error.orig
    if isinstance(orig, sqlite3.IntegrityError):
        return getattr(orig, "sqlite_errorcode", None) == sqlite3.SQLITE_CONSTRAINT_UNIQUE and str(orig) in {
            "UNIQUE constraint failed: shipments.order_id",
            "UNIQUE constraint failed: shipments.carrier, shipments.tracking_no",
        }
    args = getattr(orig, "args", ())
    if not args or args[0] != 1062:
        return False
    key = re.search(r"for key ['`](?:shipments\.)?(uq_carrier_tracking|order_id)['`]", str(args[1]))
    return key is not None


def _existing_invoice(session: Session, order: Order, row: InvoiceRow, *, current: bool = False) -> tuple[str, str] | None:
    # Locking reads also see a competing commit under MySQL REPEATABLE READ.
    existing = session.scalar(
        select(Shipment).where(Shipment.order_id == order.id).with_for_update().execution_options(populate_existing=True)
    )
    if existing is not None:
        if (existing.carrier, existing.tracking_no) == (row.carrier, row.tracking_no):
            return "duplicate", "SAME_INVOICE"
        return "conflict", "ORDER_ALREADY_INVOICED"
    query = select(Shipment.id).where(Shipment.carrier == row.carrier, Shipment.tracking_no == row.tracking_no)
    taken = session.scalar(query.with_for_update() if current else query)
    if taken is not None:
        return "conflict", "TRACKING_IN_USE"
    return None


def match_invoices(session: Session, rows: list[InvoiceRow], now: datetime) -> MatchResult:
    result = MatchResult(total=len(rows))
    try:
        connection = session.connection()
        # Python sqlite legacy transaction mode does not BEGIN for SELECT/SAVEPOINT.
        # Otherwise releasing the first savepoint could commit before the batch ends.
        if connection.dialect.name == "sqlite" and not connection.connection.driver_connection.in_transaction:
            connection.exec_driver_sql("BEGIN")
        session.flush()  # Pending caller changes belong to the same outer transaction.
        for number, row in enumerate(rows, 1):
            order = session.scalar(
                select(Order)
                .where(Order.channel == row.channel, Order.channel_order_id == row.channel_order_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
            if order is None:
                result.record(number, row, "unknown_order", "ORDER_NOT_FOUND")
                continue
            if order.status == "CANCELED":
                result.record(number, row, "canceled", "ORDER_CANCELED")
                continue
            if order.review_reason:
                result.record(number, row, "manual_review", "ORDER_REQUIRES_REVIEW")
                continue
            existing = _existing_invoice(session, order, row)
            if existing:
                result.record(number, row, *existing)
                continue
            try:
                with session.begin_nested():
                    shipment = Shipment(order_id=order.id, carrier=row.carrier, tracking_no=row.tracking_no, created_at=now)
                    session.add(shipment)
                    session.flush()
            except IntegrityError as error:
                if not _shipment_unique_race(error):
                    raise
                # Fresh current reads after savepoint rollback classify the winner.
                session.expire(order, ["shipment"])
                existing = _existing_invoice(session, order, row, current=True)
                if existing is None:
                    raise  # An unidentified constraint race must not be hidden.
                result.record(number, row, *existing)
                continue
            session.expire(order, ["shipment"])
            result.shipment_ids.append(shipment.id)
            result.record(number, row, "matched", "MATCHED")
        session.commit()
    except Exception:
        session.rollback()
        raise
    return result


def register_pending_invoices(session: Session, adapters: dict[str, ChannelAdapter], max_attempts: int = 3) -> RegisterResult:
    result = RegisterResult()
    pending = session.scalars(
        select(Shipment).where(Shipment.registered_to_channel.is_(False), Shipment.register_attempts < max_attempts)
    ).all()
    for sh in pending:
        order = sh.order
        label = f"{order.channel}:{order.channel_order_id}"
        if order.status == "CANCELED" or order.review_reason:
            continue
        adapter = adapters.get(order.channel)
        if adapter is None:
            result.failed.append(f"{label} (어댑터 없음)")
            continue
        sh.register_attempts += 1
        try:
            adapter.register_invoice(order.channel_order_id, sh.carrier, sh.tracking_no)
        except ChannelError as e:
            if not e.retryable:
                sh.register_attempts = max_attempts
            (result.gave_up if sh.register_attempts >= max_attempts else result.failed).append(f"{label} ({e})")
            continue
        sh.registered_to_channel = True
        result.registered += 1
    session.commit()
    return result
