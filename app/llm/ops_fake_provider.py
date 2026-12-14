"""업무 자동화(T-005) 전용 가짜 응답기 — 키가 없을 때(데모 모드) 요약 · 안내 초안을 만든다.

챗봇용 `FakeProvider` 는 질문 낱말("미출고" · "지연")을 보고 도구를 부르게 되어 있어 요약 요청에는 맞지 않는다.
그것을 고치면 T-004 eval 이 흔들리므로 따로 둔다. 네트워크를 쓰지 않고, 받은 JSON 의 값만으로 고정 문장을 만든다.
"""

from __future__ import annotations

import json
from typing import Any

from app.llm.base import LLMResult, Usage
from app.services.notice_drafts import TEMPLATE

OPS_FAKE_MODEL = "fake-ops-v1"


def _payload(messages: list[dict[str, Any]]) -> dict[str, Any]:
    content = messages[-1].get("content") if messages else None
    if isinstance(content, list):
        content = " ".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    try:
        data = json.loads(content or "{}")
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def fake_summary(n: dict[str, Any]) -> str:
    parts = []
    if n.get("unshipped"):
        parts.append(f"미출고 {n['unshipped']}건(가장 오래된 건 {n.get('unshipped_max_days', 0)}일)")
    if n.get("delayed"):
        parts.append(f"배송 지연 {n['delayed']}건(최장 {n.get('delayed_max_days', 0)}일째 변화 없음)")
    invoice = (n.get("invoice_register_failed") or 0) + (n.get("invoice_unknown_orders") or 0)
    if invoice or n.get("invoice_conflicts"):
        parts.append("송장 확인이 필요한 건")
    if n.get("stockout_soon_skus"):
        parts.append(f"품절 임박 {n['stockout_soon_skus']}개 SKU")
    if n.get("overstock_skus"):
        parts.append(f"과재고 {n['overstock_skus']}개 SKU")
    if not parts:
        return "오늘은 확인이 필요한 출고 · 배송 · 재고 항목이 없습니다."
    return "오늘 확인할 항목은 " + ", ".join(parts) + "입니다. 미출고 · 배송 지연 건부터 먼저 확인해 주세요."


def fake_notice(p: dict[str, Any]) -> str:
    return TEMPLATE.format(
        shop_name=p.get("shop_name", ""),
        channel_order_id=p.get("channel_order_id", ""),
        carrier=p.get("carrier", ""),
        current_status=p.get("current_status", ""),
    )


class OpsFakeProvider:
    name = "fake"
    mode = "demo"
    model = OPS_FAKE_MODEL

    def complete(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 4096,
        timeout: float | None = None,
    ) -> LLMResult:
        p = _payload(messages)
        task = p.get("task")
        if task == "daily_summary":
            text = fake_summary(p.get("numbers") or {})
        elif task == "delay_notice":
            text = fake_notice(p)
        else:
            text = ""
        return LLMResult(
            text=text,
            tool_calls=[],
            stop_reason="end_turn",
            usage=Usage(),
            latency_ms=0,
            mode="demo",
            provider=self.name,
            model=OPS_FAKE_MODEL,
            assistant_content=[{"type": "text", "text": text}],
        )
