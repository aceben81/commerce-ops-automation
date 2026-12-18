"""주문 수집: 어댑터에서 받은 공통 주문을 DB에 저장한다.

같은 주문을 여러 번 수집해도 (channel, channel_order_id)로 한 번만 저장한다(멱등).
"""

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Order, OrderItem
from app.schemas import CommonOrder
from app.shipping import add_review_reason


@dataclass
class IngestResult:
    created: int = 0
    skipped_duplicates: int = 0
    canceled: int = 0
    manual_review: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def ingest_orders(session: Session, orders: list[CommonOrder]) -> IngestResult:
    result = IngestResult()
    seen: dict[tuple[str, str], Order] = {}
    for o in orders:
        key = (o.channel, o.channel_order_id)
        existing = seen.get(key) or session.scalar(
            select(Order).where(Order.channel == o.channel, Order.channel_order_id == o.channel_order_id)
        )
        if existing is not None:
            if o.status == "CANCELED" and existing.status != "CANCELED":
                if existing.shipment and existing.shipment.stage != "INVOICED":
                    if add_review_reason(existing, "CANCEL_AFTER_PICKUP"):
                        result.manual_review.append(f"{o.channel}:{o.channel_order_id}")
                        continue
                else:
                    existing.status = "CANCELED"
                    result.canceled += 1
                    continue
            result.skipped_duplicates += 1
            continue
        new_order = Order(
            status=o.status or "NEW",
            channel=o.channel,
            channel_order_id=o.channel_order_id,
            ordered_at=o.ordered_at,
            recipient_name=o.recipient_name,
            recipient_zipcode=o.recipient_zipcode,
            items=[OrderItem(sku=i.sku, quantity=i.quantity) for i in o.items],
        )
        session.add(new_order)
        seen[key] = new_order
        result.created += 1
    session.commit()
    return result
