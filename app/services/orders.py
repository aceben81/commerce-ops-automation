"""주문 수집: 어댑터에서 받은 공통 주문을 DB에 저장한다.

같은 주문을 여러 번 수집해도 (channel, channel_order_id)로 한 번만 저장한다(멱등).
"""

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Order, OrderItem
from app.schemas import CommonOrder


@dataclass
class IngestResult:
    created: int = 0
    skipped_duplicates: int = 0
    errors: list[str] = field(default_factory=list)


def ingest_orders(session: Session, orders: list[CommonOrder]) -> IngestResult:
    result = IngestResult()
    seen: set[tuple[str, str]] = set()
    for o in orders:
        key = (o.channel, o.channel_order_id)
        exists = key in seen or session.scalar(
            select(Order.id).where(Order.channel == o.channel, Order.channel_order_id == o.channel_order_id)
        )
        if exists:
            result.skipped_duplicates += 1
            continue
        seen.add(key)
        session.add(
            Order(
                channel=o.channel,
                channel_order_id=o.channel_order_id,
                ordered_at=o.ordered_at,
                recipient_name=o.recipient_name,
                recipient_zipcode=o.recipient_zipcode,
                items=[OrderItem(sku=i.sku, quantity=i.quantity) for i in o.items],
            )
        )
        result.created += 1
    session.commit()
    return result
