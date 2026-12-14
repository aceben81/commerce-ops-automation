"""조회 함수 모음. FastAPI와 MCP 서버가 같은 함수를 쓴다."""

from dataclasses import asdict

from sqlalchemy.orm import Session

from app.config import Settings
from app.services.alerts import find_delayed, find_unshipped
from app.services.inventory import stock_report


def unshipped_orders(session: Session, settings: Settings, now) -> list[dict]:
    return [asdict(u) for u in find_unshipped(session, now, settings.unshipped_after_days)]


def delayed_shipments(session: Session, settings: Settings, now) -> list[dict]:
    return [asdict(d) for d in find_delayed(session, now, settings.stalled_after_days)]


def low_stock(session: Session, settings: Settings, now) -> list[dict]:
    return [
        asdict(s)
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
