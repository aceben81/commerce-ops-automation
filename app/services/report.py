"""감지 결과를 사람이 읽을 알림 문장으로 만든다. 문제가 없으면 None(알림 안 보냄)."""

from app.services.alerts import DelayedShipment, UnshippedOrder
from app.services.inventory import StockReport


def build_daily_message(
    unshipped: list[UnshippedOrder],
    delayed: list[DelayedShipment],
    stock: list[StockReport],
    limit: int = 10,
    inbound: list[dict] | None = None,
) -> str | None:
    inbound = inbound or []
    short = [s for s in stock if s.stockout_soon]
    over = [s for s in stock if s.overstock]
    if not (unshipped or delayed or short or over or inbound):
        return None
    lines = []
    if unshipped:
        lines.append(f"*미출고 {len(unshipped)}건*")
        lines += [f"• {u.channel} {u.channel_order_id} — 주문 후 {u.days_waiting}일" for u in unshipped[:limit]]
    if delayed:
        lines.append(f"*배송 지연 {len(delayed)}건*")
        lines += [
            f"• {d.channel} {d.channel_order_id} {d.carrier} {d.tracking_no} — "
            f"{('미집하' if d.delay_kind == 'AWAITING_PICKUP' else '배송 중 지연')} '{d.last_status}' {d.days_stalled}일째"
            for d in delayed[:limit]
        ]
    if short:
        lines.append(f"*품절 임박 {len(short)}개 SKU*")
        lines += [f"• {s.sku} {s.name} — 재고 {s.stock}, 입고예정 {s.incoming}, 추천 발주 {s.reorder_qty}" for s in short[:limit]]
    if over:
        lines.append(f"*과재고 {len(over)}개 SKU*")
        lines += [
            f"• {s.sku} {s.name} — 재고 {s.stock}, "
            + (f"약 {s.days_of_cover:.0f}일분" if s.days_of_cover is not None else "최근 판매 없음")
            for s in over[:limit]
        ]
    if inbound:
        lines.append(f"*입고 지연 {len(inbound)}건 일정*")
        lines += [
            f"• {r['sku']} {r['name']} — 예정일 {r['expected_date']}, {r['days_overdue']}일 지연, 미입고 잔량 {r['remaining']}개"
            for r in inbound[:limit]
        ]
    return "\n".join(lines)
