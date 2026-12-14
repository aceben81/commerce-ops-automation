"""미출고·배송지연 감지.

- 미출고: 주문 후 unshipped_after_days 이상 지났는데 송장이 없음
- 지연: 송장은 있고 배송완료가 아닌데, 마지막 상태 변화 후 stalled_after_days 이상 지남
  (상태 조회 결과가 아예 없으면 송장 등록 시각을 기준으로 본다 = 집하 자체가 안 된 경우)
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Order, Shipment
from app.tracking.base import TrackingClient


@dataclass(frozen=True)
class UnshippedOrder:
    channel: str
    channel_order_id: str
    ordered_at: datetime
    days_waiting: int


@dataclass(frozen=True)
class DelayedShipment:
    channel: str
    channel_order_id: str
    carrier: str
    tracking_no: str
    last_status: str
    days_stalled: int


def find_unshipped(session: Session, now: datetime, after_days: int) -> list[UnshippedOrder]:
    cutoff = now - timedelta(days=after_days)
    rows = session.scalars(
        select(Order)
        .outerjoin(Shipment)
        .where(Shipment.id.is_(None), Order.status == "NEW", Order.ordered_at <= cutoff)
        .order_by(Order.ordered_at)
    ).all()
    return [UnshippedOrder(o.channel, o.channel_order_id, o.ordered_at, (now - o.ordered_at).days) for o in rows]


def refresh_tracking(session: Session, client: TrackingClient) -> int:
    """배송완료 전인 송장의 최신 상태를 받아 저장한다. 변경된 건수를 돌려준다."""
    changed = 0
    for sh in session.scalars(select(Shipment).join(Order).where(Order.status == "SHIPPED")).all():
        st = client.latest(sh.carrier, sh.tracking_no)
        if st is None or (sh.last_status == st.status and sh.last_status_at == st.changed_at):
            continue
        sh.last_status, sh.last_status_at = st.status, st.changed_at
        if st.delivered:
            sh.order.status = "DELIVERED"
        changed += 1
    session.commit()
    return changed


def find_delayed(session: Session, now: datetime, after_days: int) -> list[DelayedShipment]:
    result = []
    for sh in session.scalars(select(Shipment).join(Order).where(Order.status == "SHIPPED")).all():
        since = sh.last_status_at or sh.created_at
        days = (now - since).days
        if days >= after_days:
            o = sh.order
            result.append(
                DelayedShipment(
                    o.channel, o.channel_order_id, sh.carrier, sh.tracking_no, sh.last_status or "조회 결과 없음", days
                )
            )
    return sorted(result, key=lambda d: -d.days_stalled)
