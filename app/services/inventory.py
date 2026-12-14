"""재고 알림과 발주 추천.

하루 평균 판매량 = 최근 window_days 동안 주문 수량 합 / window_days (취소 주문 제외)
남은 일수(days_of_cover) = 현재 재고 / 하루 평균 판매량
- 품절 임박: (재고 + 입고 예정)으로 버티는 일수 < 리드타임 + 안전일수
- 과재고: 현재 재고로 버티는 일수 > overstock_days
- 발주 추천 수량 = 평균 판매량 × (리드타임 + 안전일수) − 재고 − 입고 예정, 발주 단위로 올림
"""

import math
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Order, OrderItem, Product


@dataclass(frozen=True)
class StockReport:
    sku: str
    name: str
    stock: int
    incoming: int
    avg_daily_sales: float
    days_of_cover: float | None  # 판매가 0이면 None
    stockout_soon: bool
    overstock: bool
    reorder_qty: int


def daily_sales(session: Session, now: datetime, window_days: int) -> dict[str, float]:
    since = now - timedelta(days=window_days)
    rows = session.execute(
        select(OrderItem.sku, func.sum(OrderItem.quantity))
        .join(Order)
        .where(Order.ordered_at >= since, Order.ordered_at <= now, Order.status != "CANCELED")
        .group_by(OrderItem.sku)
    ).all()
    return {sku: total / window_days for sku, total in rows}


def stock_report(session: Session, now: datetime, window_days: int, safety_days: int, overstock_days: int) -> list[StockReport]:
    sales = daily_sales(session, now, window_days)
    out = []
    for p in session.scalars(select(Product).order_by(Product.sku)).all():
        avg = sales.get(p.sku, 0.0)
        cover = p.stock / avg if avg > 0 else None
        need_days = p.lead_time_days + safety_days
        available = p.stock + p.incoming
        stockout_soon = avg > 0 and available / avg < need_days
        overstock = (cover is not None and cover > overstock_days) or (avg == 0 and p.stock > 0)
        shortfall = avg * need_days - available
        reorder = math.ceil(shortfall / p.order_unit) * p.order_unit if shortfall > 0 else 0
        out.append(
            StockReport(
                p.sku,
                p.name,
                p.stock,
                p.incoming,
                round(avg, 2),
                round(cover, 1) if cover is not None else None,
                stockout_soon,
                overstock,
                reorder,
            )
        )
    return out
