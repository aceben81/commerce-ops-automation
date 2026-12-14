"""송장 매칭: 주문번호 ↔ 운송장번호를 연결하고 판매채널에 송장을 등록한다.

- 입력은 출고 담당자가 받는 "주문번호, 택배사, 운송장번호" 목록(CSV/시트 행)
- 채널 등록 실패는 재시도 가능한 오류만 다음 실행에서 다시 시도하고, max_attempts를 넘으면 사람에게 넘긴다
"""

import csv
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.channels.base import ChannelAdapter, ChannelError
from app.models import Order, Shipment


@dataclass
class InvoiceRow:
    channel: str
    channel_order_id: str
    carrier: str
    tracking_no: str


@dataclass
class MatchResult:
    matched: int = 0
    unknown_orders: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)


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


def match_invoices(session: Session, rows: list[InvoiceRow], now: datetime) -> MatchResult:
    result = MatchResult()
    for row in rows:
        order = session.scalar(select(Order).where(Order.channel == row.channel, Order.channel_order_id == row.channel_order_id))
        if order is None:
            result.unknown_orders.append(f"{row.channel}:{row.channel_order_id}")
            continue
        if order.shipment is not None:
            if order.shipment.tracking_no != row.tracking_no:
                # 이미 다른 송장이 붙어 있으면 덮어쓰지 않고 사람이 확인하게 한다
                result.conflicts.append(
                    f"{row.channel}:{row.channel_order_id} 기존 {order.shipment.tracking_no} / 새 {row.tracking_no}"
                )
            continue
        order.shipment = Shipment(carrier=row.carrier, tracking_no=row.tracking_no, created_at=now)
        order.status = "SHIPPED"
        result.matched += 1
    session.commit()
    return result


def register_pending_invoices(session: Session, adapters: dict[str, ChannelAdapter], max_attempts: int = 3) -> RegisterResult:
    result = RegisterResult()
    pending = session.scalars(
        select(Shipment).where(Shipment.registered_to_channel.is_(False), Shipment.register_attempts < max_attempts)
    ).all()
    for sh in pending:
        order = sh.order
        label = f"{order.channel}:{order.channel_order_id}"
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
