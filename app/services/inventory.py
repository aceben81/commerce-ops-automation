"""재고 알림과 발주 추천.

하루 평균 판매량 = 최근 window_days 동안 주문 수량 합 / window_days (취소 주문 제외)
남은 일수(days_of_cover) = 현재 재고 / 하루 평균 판매량
- 품절 임박: (재고 + 입고 예정)으로 버티는 일수 < 리드타임 + 안전일수
- 과재고: 현재 재고로 버티는 일수 > overstock_days
- 발주 추천 수량 = 평균 판매량 × (리드타임 + 안전일수) − 재고 − 입고 예정, 발주 단위로 올림
"""

import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from fractions import Fraction

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import InboundSchedule, Order, OrderItem, Product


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
    schedule_known: bool = False
    deductible_incoming: int = 0
    overdue_incoming: int = 0
    next_expected_date: str | None = None
    depletion_at: str | None = None
    intermediate_stockout: bool = False
    depletion_reason: str | None = None
    need_days: int = 0
    order_unit: int = 1
    demand_quantity: float = 0


def daily_sales(session: Session, now: datetime, window_days: int) -> dict[str, Fraction]:
    since = now - timedelta(days=window_days)
    rows = session.execute(
        select(OrderItem.sku, func.sum(OrderItem.quantity))
        .join(Order)
        .where(Order.ordered_at >= since, Order.ordered_at <= now, Order.status != "CANCELED")
        .group_by(OrderItem.sku)
    ).all()
    return {sku: Fraction(total) / window_days for sku, total in rows}


def stock_report(session: Session, now: datetime, window_days: int, safety_days: int, overstock_days: int) -> list[StockReport]:
    now = kst_now(now)
    sales = daily_sales(session, now, window_days)
    schedules = {}
    for row in session.scalars(select(InboundSchedule).order_by(InboundSchedule.expected_date, InboundSchedule.id)):
        schedules.setdefault(row.sku, []).append(row)
    out = []
    for p in session.scalars(select(Product).order_by(Product.sku)).all():
        avg = sales.get(p.sku, Fraction(0))
        cover = p.stock / avg if avg > 0 else None
        need_days = p.lead_time_days + safety_days
        plan = inbound_plan(p, schedules.get(p.sku, []), avg, now, need_days)
        available = p.stock + plan["deductible_incoming"]
        stockout_soon = avg > 0 and available / avg < need_days
        overstock = (cover is not None and cover > overstock_days) or (avg == 0 and p.stock > 0)
        shortfall = avg * need_days - available
        reorder = math.ceil(shortfall / p.order_unit) * p.order_unit if shortfall > 0 else 0
        out.append(
            StockReport(
                p.sku,
                p.name,
                p.stock,
                plan["remaining"],
                round(float(avg), 2),
                round(float(cover), 1) if cover is not None else None,
                stockout_soon,
                overstock,
                reorder,
                plan["schedule_known"],
                plan["deductible_incoming"],
                plan["overdue_incoming"],
                plan["next_expected_date"],
                plan["depletion_at"],
                plan["intermediate_stockout"],
                plan["depletion_reason"],
                need_days,
                p.order_unit,
                float(avg * need_days),
            )
        )
    return out


def kst_now(now: datetime) -> datetime:
    """naive 입력은 기존 서비스와 같이 KST, aware 입력은 KST로 변환한다."""
    return now.astimezone(timezone(timedelta(hours=9))).replace(tzinfo=None) if now.tzinfo else now


def inbound_rows(session: Session, now: datetime, delayed_only: bool = False) -> list[dict]:
    today = kst_now(now).date()
    result = []
    for row in session.scalars(select(InboundSchedule).order_by(InboundSchedule.expected_date, InboundSchedule.id)):
        remaining = 0 if row.canceled else row.quantity - row.received_quantity
        state = (
            "CANCELED" if row.canceled else ("COMPLETED" if remaining == 0 else "PARTIAL" if row.received_quantity else "PLANNED")
        )
        overdue = remaining > 0 and row.expected_date < today
        if not delayed_only or overdue:
            result.append(
                dict(
                    reference=row.reference,
                    name=session.get(Product, row.sku).name,
                    days_overdue=max(0, (today - row.expected_date).days),
                    sku=row.sku,
                    expected_date=row.expected_date.isoformat(),
                    quantity=row.quantity,
                    received_quantity=row.received_quantity,
                    remaining=remaining,
                    state=state,
                    overdue=overdue,
                )
            )
    return result


def inbound_plan(product: Product, rows: list[InboundSchedule], avg: Fraction, now: datetime, horizon: int) -> dict:
    """KST 오늘 입고는 즉시 판매 전에 반영한다. 이후 입고는 날짜 차이만큼
    24시간 판매 후 반영한다(예: 내일=기준시각+1일). 정확히 소진되는 시점의
    입고는 허용한다. 늦게 도착하는 물량은 소진일을 연장하지 않는다.
    현재고는 이미 입고된 물량을 포함하므로 received_quantity는 더하지 않는다.
    """
    now = kst_now(now)
    avg = Fraction(avg)
    known = bool(rows)
    active = [r for r in rows if not r.canceled and r.quantity > r.received_quantity]
    future = sorted((r for r in active if r.expected_date >= now.date()), key=lambda r: r.expected_date)
    depletion = product.stock / avg if avg > 0 else None
    deductible = 0
    for row in future:
        day = (row.expected_date - now.date()).days
        if day == 0 or depletion is None or day <= depletion:
            qty = row.quantity - row.received_quantity
            if depletion is not None:
                depletion += qty / avg
            if day <= horizon:
                deductible += qty
    if not known:
        deductible = product.incoming
        depletion = (product.stock + product.incoming) / avg if avg > 0 else None
    depletion_at = None
    depletion_reason = "NO_SALES" if depletion is None else None
    if depletion is not None:
        micros = round(max(0, depletion) * 86_400_000_000)
        room = datetime.max - now
        max_micros = (room.days * 86400 + room.seconds) * 1_000_000 + room.microseconds
        if micros > max_micros:
            depletion_reason = "OUT_OF_RANGE"
        else:
            depletion_at = (now + timedelta(microseconds=micros)).isoformat()
    return dict(
        schedule_known=known,
        remaining=sum(r.quantity - r.received_quantity for r in active) if known else product.incoming,
        deductible_incoming=deductible,
        overdue_incoming=sum(r.quantity - r.received_quantity for r in active if r.expected_date < now.date()),
        next_expected_date=future[0].expected_date.isoformat() if future else None,
        depletion_at=depletion_at,
        depletion_reason=depletion_reason,
        intermediate_stockout=known and depletion is not None and depletion < horizon,
    )
