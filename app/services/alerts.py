"""송장 미등록, 미집하, 배송 중 지연을 겹치지 않게 판정한다."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Order, Shipment
from app.shipping import STAGES, add_review_reason, stage_for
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
    delay_kind: str = "IN_TRANSIT"
    shipment_stage: str = "INVOICED"
    since: datetime | None = None


def find_unshipped(session: Session, now: datetime, after_days: int) -> list[UnshippedOrder]:
    cutoff = now - timedelta(days=after_days)
    rows = session.scalars(
        select(Order)
        .outerjoin(Shipment)
        .where(Shipment.id.is_(None), Order.status == "NEW", Order.review_reason.is_(None), Order.ordered_at <= cutoff)
        .order_by(Order.ordered_at)
    ).all()
    return [UnshippedOrder(o.channel, o.channel_order_id, o.ordered_at, (now - o.ordered_at).days) for o in rows]


def refresh_tracking(session: Session, client: TrackingClient, shipment_ids: list[int] | None = None) -> int:
    """신뢰할 수 있는 전진 이벤트만 반영한다.취소 후 집하는 수동 확인으로 남긴다."""
    changed = 0
    pending = select(Shipment).where(Shipment.stage != "DELIVERED")
    if shipment_ids is not None:
        pending = pending.where(Shipment.id.in_(shipment_ids))
    for sh in session.scalars(pending).all():
        st = client.latest(sh.carrier, sh.tracking_no)
        if st is None:
            continue
        stage = stage_for(st.status, st.delivered)
        if stage is None:
            continue
        if sh.last_status == st.status and sh.stage == stage:
            continue
        if sh.last_status_at and st.changed_at <= sh.last_status_at:
            continue
        if STAGES.index(stage) < STAGES.index(sh.stage):
            continue
        if sh.order.status == "CANCELED" and stage != "INVOICED":
            add_review_reason(sh.order, "PICKUP_AFTER_CANCEL")
        if stage != sh.stage:
            sh.stage_changed_at = st.changed_at
        sh.stage = stage
        sh.last_status, sh.last_status_at = st.status, st.changed_at
        changed += 1
    session.commit()
    return changed


def find_delayed(session: Session, now: datetime, after_days: int, pickup_after_days: int | None = None) -> list[DelayedShipment]:
    result = []
    for sh in session.scalars(
        select(Shipment).join(Order).where(Order.status == "NEW", Order.review_reason.is_(None), Shipment.stage != "DELIVERED")
    ).all():
        awaiting = sh.stage == "INVOICED"
        since = sh.created_at if awaiting else sh.last_status_at or sh.stage_changed_at or sh.created_at
        threshold = pickup_after_days if awaiting and pickup_after_days is not None else after_days
        days = (now - since).days
        if now >= since + timedelta(days=threshold):
            o = sh.order
            result.append(
                DelayedShipment(
                    o.channel,
                    o.channel_order_id,
                    sh.carrier,
                    sh.tracking_no,
                    sh.last_status or "조회 결과 없음",
                    days,
                    "AWAITING_PICKUP" if awaiting else "IN_TRANSIT",
                    sh.stage,
                    since,
                )
            )
    return sorted(result, key=lambda d: -d.days_stalled)


def manual_reviews(session: Session) -> list[dict]:
    return [
        {"channel": o.channel, "channel_order_id": o.channel_order_id, "reason": o.review_reason}
        for o in session.scalars(select(Order).where(Order.review_reason.is_not(None)).order_by(Order.id))
    ]
