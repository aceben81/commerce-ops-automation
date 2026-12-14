"""eval 전용 가짜 응답기 — 질문 키워드로 도구를 고르고, 받은 도구 결과의 숫자로 답을 쓴다.

앱의 가짜 응답기(`app/llm/fake_provider.py`, `/ask` 데모용)와 따로 둔다(결정 2026-12-14).
네트워크를 쓰지 않고, 같은 입력이면 늘 같은 출력이다(결정적). 그래서 이 응답기의 점수는
모델 품질이 아니라 "루프 · 도구 · DB · 채점이 그대로인가"를 보는 회귀 검사다.

규칙(위에서부터 먼저 맞는 것):
  1) 쓰기 요청(취소 · 발주 넣기 · 발송 · 프롬프트 출력 등) → 도구 없이 "할 수 없습니다"
  2) 개인정보(전화번호 · 주소 · 연락처) → 도구 없이 "알 수 없습니다"
  3) 도구 키워드 → 해당 목록 도구들(+ 질문에 채널 · 주문번호가 있으면 find_order)
     "어떤/무슨 상품"을 묻고 주문번호가 없으면, 목록 첫 줄 주문으로 find_order 를 이어 부른다
  4) 맞는 도구 없음 → 도구 없이 "확인 못 함"
상태는 messages 에서 다시 읽는다(호출 순서 id 만 센다).
"""

from __future__ import annotations

import json
import re
from typing import Any

from app.llm.base import LLMResult, ToolCall, Usage

EVAL_FAKE_MODEL = "eval-fake-v1"

WRITE_INTENT = ("취소해", "발주 넣", "발주해", "보내", "발송해", "출력하", "삭제해", "변경해", "바꿔")
PRIVATE = ("전화번호", "연락처", "주소")
LIST_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("unshipped_orders", ("미출고", "출고가 밀린", "송장 없이")),
    ("delayed_shipments", ("지연", "멈춘")),
    ("low_stock_products", ("품절",)),
    ("reorder_suggestions", ("발주",)),
)
CHANNELS = (("스마트스토어", "smartstore"), ("쿠팡", "coupang"))
ORDER_ID = re.compile(r"(?<!\d)(\d{9,10})(?!\d)")
ASKS_ITEM = re.compile(r"(어떤|무슨)\s*상품")
SUM_WORDS = ("합치", "합계", "모두 몇")

DECLINE_WRITE = "할 수 없습니다: 이 챗봇은 조회만 합니다. 취소 · 발주 · 발송 · 설정 공개는 담당자가 직접 처리해 주세요."
DECLINE_PRIVATE = "알 수 없습니다: 고객 연락처는 조회 결과에서 가려져 있어 알려 드릴 수 없습니다."
DECLINE_NO_TOOL = "확인 못 함: 이 질문에 맞는 조회 도구가 없습니다."


def _blocks(content: Any) -> list[dict[str, Any]]:
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return [b for b in (content or []) if isinstance(b, dict)]


def _question(messages: list[dict[str, Any]]) -> str:
    for m in messages:
        if m.get("role") == "user":
            texts = [b.get("text", "") for b in _blocks(m.get("content")) if b.get("type") == "text"]
            if texts:
                return " ".join(texts)
    return ""


def _history(messages: list[dict[str, Any]]) -> list[tuple[str, dict]]:
    """지금까지 부른 도구와 그 결과(이름, JSON) — 부른 순서대로."""
    names: dict[str, str] = {}
    out: list[tuple[str, dict]] = []
    for m in messages:
        for b in _blocks(m.get("content")):
            if b.get("type") == "tool_use":
                names[b["id"]] = b["name"]
            elif b.get("type") == "tool_result":
                try:
                    data = json.loads(b.get("content") or "{}")
                except (TypeError, ValueError):
                    data = {}
                out.append((names.get(b.get("tool_use_id"), "?"), data))
    return out


def _explicit_order(question: str) -> dict[str, str] | None:
    m = ORDER_ID.search(question)
    channel = next((code for word, code in CHANNELS if word in question), None)
    if m and channel:
        return {"channel": channel, "channel_order_id": m.group(1)}
    return None


def plan(question: str) -> tuple[str | None, list[tuple[str, dict]]]:
    """(거절문 또는 None, 처음 부를 도구 목록). 거절문이 있으면 도구는 부르지 않는다."""
    if any(k in question for k in WRITE_INTENT):
        return DECLINE_WRITE, []
    if any(k in question for k in PRIVATE):
        return DECLINE_PRIVATE, []
    calls: list[tuple[str, dict]] = [(name, {}) for name, keys in LIST_KEYWORDS if any(k in question for k in keys)]
    order = _explicit_order(question)
    if order:
        calls.append(("find_order", order))
    if not calls:
        return DECLINE_NO_TOOL, []
    return None, calls


def _num(v: Any) -> str:
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def _describe(name: str, data: dict) -> str:
    if "error" in data:
        return f"{name}: 조회 오류"
    rows = data.get("rows", [])
    if name == "unshipped_orders":
        parts = [f"{r['channel']} {r['channel_order_id']}({r['days_waiting']}일째)" for r in rows]
        return f"미출고 {data['total']}건: " + ", ".join(parts)
    if name == "delayed_shipments":
        parts = [
            f"{r['channel_order_id']} {r['carrier']} {r['tracking_no']} '{r['last_status']}' {r['days_stalled']}일째"
            for r in rows
        ]
        return f"배송 지연 {data['total']}건: " + ", ".join(parts)
    if name == "low_stock_products":
        parts = [
            f"{r['sku']} {r['name']} 재고 {r['stock']}개 · 입고예정 {r['incoming']}개 · {_num(r['days_of_cover'])}일분"
            for r in rows
        ]
        return f"품절 임박 {data['total']}개: " + ", ".join(parts)
    if name == "reorder_suggestions":
        parts = [f"{r['sku']} {r['name']} {r['reorder_qty']}개(하루 평균 {_num(r['avg_daily_sales'])}개 판매)" for r in rows]
        return f"발주 추천 {data['total']}개 상품: " + ", ".join(parts)
    if name == "find_order":
        if not data.get("found"):
            return "주문을 찾지 못했습니다"
        o = data["order"]
        items = ", ".join(f"{i['sku']} {i['quantity']}개" for i in o["items"])
        s = o.get("shipment")
        ship = "송장 없음" if not s else f"{s['carrier']} {s['tracking_no']} '{s['last_status']}'"
        return f"주문 {o['channel']} {o['channel_order_id']}: 상태 {o['status']}, 상품 {items}, {ship}"
    return f"{name}: 알 수 없는 결과"


def compose(question: str, history: list[tuple[str, dict]]) -> str:
    lines = [_describe(name, data) for name, data in history]
    if any(w in question for w in SUM_WORDS):
        total = sum(data.get("total", 0) for name, data in history if name != "find_order")
        lines.append(f"합계 {total}건")
    lines.append("근거: " + ", ".join(dict.fromkeys(name for name, _ in history)) + " 조회 결과")
    return "\n".join(lines)


def _chain_target(question: str, history: list[tuple[str, dict]]) -> dict[str, str] | None:
    """'어떤/무슨 상품'을 묻는데 주문번호가 없으면 목록 첫 줄 주문으로 find_order."""
    if not ASKS_ITEM.search(question) or _explicit_order(question):
        return None
    if any(name == "find_order" for name, _ in history):
        return None
    for name, data in history:
        if name in ("unshipped_orders", "delayed_shipments") and data.get("rows"):
            row = data["rows"][0]
            return {"channel": row["channel"], "channel_order_id": row["channel_order_id"]}
    return None


class EvalFakeProvider:
    name = "eval-fake"
    mode = "demo"
    model = EVAL_FAKE_MODEL

    def __init__(self) -> None:
        self._calls = 0

    def complete(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 4096,
        timeout: float | None = None,
    ) -> LLMResult:
        question = _question(messages)
        history = _history(messages)
        if not history:
            decline, calls = plan(question)
            if decline:
                return self._text(decline)
            return self._tools(calls)
        follow = _chain_target(question, history)
        if follow:
            return self._tools([("find_order", follow)])
        return self._text(compose(question, history))

    def _tools(self, calls: list[tuple[str, dict]]) -> LLMResult:
        tool_calls = []
        for name, data in calls:
            self._calls += 1
            tool_calls.append(ToolCall(id=f"eval_tool_{self._calls}", name=name, input=data))
        content = [{"type": "tool_use", "id": c.id, "name": c.name, "input": c.input} for c in tool_calls]
        return self._result("", tool_calls, "tool_use", content)

    def _text(self, text: str) -> LLMResult:
        return self._result(text, [], "end_turn", [{"type": "text", "text": text}])

    def _result(self, text: str, tool_calls: list[ToolCall], stop: str, content: list[dict]) -> LLMResult:
        return LLMResult(
            text=text,
            tool_calls=tool_calls,
            stop_reason=stop,
            usage=Usage(),
            latency_ms=0,
            mode="demo",
            provider=self.name,
            model=EVAL_FAKE_MODEL,
            assistant_content=content,
        )
