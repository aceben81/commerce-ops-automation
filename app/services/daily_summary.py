"""매일 알림 맨 위에 붙이는 한 단락 요약(LLM).

- 입력은 이미 계산된 숫자(건수 · 일수)만. 주문번호 · 이름 · 상품명은 보내지 않는다.
- 요약 안의 숫자가 모두 입력 숫자 집합에 있어야 쓴다. 하나라도 없으면(지어낸 숫자) 요약을 버린다.
- 실패 · 거절 · 숫자 검사 실패면 None — 부르는 쪽은 원래 알림만 보낸다.
"""

from __future__ import annotations

import logging
import re

from app.llm import LLMProvider
from app.services.alerts import DelayedShipment, UnshippedOrder
from app.services.inventory import StockReport
from app.services.ops_llm import ask_text, with_demo_notice

logger = logging.getLogger(__name__)

TASK = "daily_summary"

SYSTEM_PROMPT = """너는 온라인 쇼핑몰 운영 담당자에게 오늘의 출고 · 배송 · 재고 알림을 한 단락으로 요약해 주는 도우미다.
입력은 JSON 하나다. numbers 의 값만 근거로 쓴다.
규칙:
- 한국어 존댓말, 2~3문장, 한 단락. 목록 · 제목 · 마크다운을 쓰지 않는다.
- 숫자는 numbers 에 있는 값만 아라비아 숫자로 그대로 쓴다. 더하기 · 빼기 · 비율 · 날짜 등 새 숫자를 만들지 않는다.
- 0 인 항목은 말하지 않아도 된다. 가장 급한 것(미출고 · 배송 지연 · 송장 문제)을 먼저 말한다.
- 실제 발주 · 고객 연락을 했다고 말하지 않는다. 할 일을 권하는 데서 멈춘다."""

# 1,234 · 12 · 3.5 모양을 모두 숫자로 본다
NUMBER_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")


def summary_numbers(
    unshipped: list[UnshippedOrder],
    delayed: list[DelayedShipment],
    stock: list[StockReport],
    *,
    register_failed: int = 0,
    unknown_orders: int = 0,
    invoice_conflicts: int = 0,
) -> dict[str, int]:
    return {
        "unshipped": len(unshipped),
        "unshipped_max_days": max((u.days_waiting for u in unshipped), default=0),
        "delayed": len(delayed),
        "delayed_max_days": max((d.days_stalled for d in delayed), default=0),
        "stockout_soon_skus": sum(1 for s in stock if s.stockout_soon),
        "overstock_skus": sum(1 for s in stock if s.overstock),
        "invoice_register_failed": register_failed,
        "invoice_unknown_orders": unknown_orders,
        "invoice_conflicts": invoice_conflicts,
    }


def numbers_in(text: str) -> list[float]:
    return [float(m.replace(",", "")) for m in NUMBER_RE.findall(text)]


def unknown_numbers(text: str, allowed: dict[str, int]) -> list[float]:
    """요약에 나왔지만 입력에 없는 숫자 목록. 비어 있어야 통과."""
    ok = {float(v) for v in allowed.values()}
    return [n for n in numbers_in(text) if n not in ok]


def make_daily_summary(provider: LLMProvider, numbers: dict[str, int], timeout: float) -> str | None:
    text = ask_text(provider, system=SYSTEM_PROMPT, payload={"task": TASK, "numbers": numbers}, timeout=timeout)
    if text is None:
        return None
    bad = unknown_numbers(text, numbers)
    if bad:
        logger.warning("요약에 입력에 없는 숫자 %s — 요약을 빼고 원래 알림만 보낸다", bad)
        return None
    return with_demo_notice(provider, text)
