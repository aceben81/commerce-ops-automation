"""조회 함수 모음. FastAPI와 MCP 서버가 같은 함수를 쓴다."""

from dataclasses import asdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import Order
from app.services.alerts import find_delayed, find_unshipped
from app.services.inventory import stock_report
from app.shipping import legacy_status


def unshipped_orders(session: Session, settings: Settings, now) -> list[dict]:
    return [asdict(u) for u in find_unshipped(session, now, settings.unshipped_after_days)]


def delayed_shipments(session: Session, settings: Settings, now) -> list[dict]:
    return [asdict(d) for d in find_delayed(session, now, settings.stalled_after_days, settings.pickup_after_days)]


def low_stock(session: Session, settings: Settings, now) -> list[dict]:
    return [
        {
            key: getattr(s, key)
            for key in (
                "sku",
                "name",
                "stock",
                "incoming",
                "avg_daily_sales",
                "days_of_cover",
                "stockout_soon",
                "overstock",
                "reorder_qty",
            )
        }
        for s in stock_report(session, now, settings.sales_window_days, settings.safety_days, settings.overstock_days)
        if s.stockout_soon
    ]


def reorder_suggestions(session: Session, settings: Settings, now) -> list[dict]:
    return [
        {
            "sku": s.sku,
            "name": s.name,
            "reorder_qty": s.reorder_qty,
            "avg_daily_sales": s.avg_daily_sales,
            "stock": s.stock,
            "incoming": s.incoming,
        }
        for s in stock_report(session, now, settings.sales_window_days, settings.safety_days, settings.overstock_days)
        if s.reorder_qty > 0
    ]


def find_order(session: Session, channel: str, channel_order_id: str) -> dict | None:
    """채널 + 채널 주문번호로 주문 한 건. 없으면 None. 우편번호는 내보내지 않는다(조회에 필요 없음)."""
    order = session.scalars(
        select(Order).where(Order.channel == channel, Order.channel_order_id == channel_order_id)
    ).one_or_none()
    if order is None:
        return None
    s = order.shipment
    return {
        "channel": order.channel,
        "channel_order_id": order.channel_order_id,
        "ordered_at": order.ordered_at.isoformat(),
        "status": legacy_status(order),
        "order_status": order.status,
        "review_reason": order.review_reason,
        "recipient_name": order.recipient_name,
        "items": [{"sku": i.sku, "quantity": i.quantity} for i in order.items],
        "shipment": None
        if s is None
        else {
            "stage": s.stage,
            "stage_changed_at": s.stage_changed_at.isoformat() if s.stage_changed_at else None,
            "carrier": s.carrier,
            "tracking_no": s.tracking_no,
            "last_status": s.last_status,
            "last_status_at": s.last_status_at.isoformat() if s.last_status_at else None,
        },
    }
