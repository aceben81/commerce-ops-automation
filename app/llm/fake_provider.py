"""가짜 응답기 — 미리 적은 시나리오(질문 → 부를 도구 → 최종 답)를 순서대로 돌려준다.

네트워크를 쓰지 않는다. CI 기본이고, API 키가 없을 때(데모 모드)도 이것으로 돈다.
도구 이름은 MCP 서버(`mcp_server/server.py`)의 읽기 전용 도구 이름을 그대로 쓴다.

흐름(한 질문):
  1) 마지막 메시지가 사용자 질문 → 키워드가 맞는 시나리오의 도구 호출을 돌려준다(stop_reason=tool_use)
  2) 마지막 메시지가 tool_result → 그 시나리오의 최종 답을 돌려준다(stop_reason=end_turn)
  맞는 시나리오가 없으면 도구 없이 기본 답을 돌려준다.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.llm.base import LLMResult, ToolCall, Usage

FAKE_MODEL = "fake-scenario-v1"
DEFAULT_ANSWER = "데모 모드에서는 미출고 · 배송 지연 · 품절 임박 · 발주 추천 질문에 답할 수 있습니다. 예: '오늘 미출고 몇 건?'"


@dataclass(frozen=True)
class Scenario:
    keywords: tuple[str, ...]
    tool: str
    answer: str


SCENARIOS: tuple[Scenario, ...] = (
    Scenario(("미출고",), "unshipped_orders", "미출고 주문 목록을 조회했습니다. 조회 결과를 기준으로 답합니다."),
    Scenario(("지연", "배송"), "delayed_shipments", "배송 지연 목록을 조회했습니다. 조회 결과를 기준으로 답합니다."),
    Scenario(("품절", "재고"), "low_stock_products", "품절 임박 상품을 조회했습니다. 조회 결과를 기준으로 답합니다."),
    Scenario(("발주",), "reorder_suggestions", "발주 추천 수량을 조회했습니다. 실제 발주는 사람이 승인해야 합니다."),
)


def _blocks(content: Any) -> list[dict[str, Any]]:
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return [b for b in (content or []) if isinstance(b, dict)]


def _last_user_text(messages: list[dict[str, Any]]) -> str:
    for m in reversed(messages):
        if m.get("role") != "user":
            continue
        texts = [b.get("text", "") for b in _blocks(m.get("content")) if b.get("type") == "text"]
        if texts:
            return " ".join(texts)
    return ""


def match_scenario(question: str, scenarios: tuple[Scenario, ...] = SCENARIOS) -> Scenario | None:
    for s in scenarios:
        if any(k in question for k in s.keywords):
            return s
    return None


class FakeProvider:
    name = "fake"
    mode = "demo"

    def __init__(self, scenarios: tuple[Scenario, ...] = SCENARIOS):
        self.scenarios = scenarios
        self._calls = 0  # tool_use id 를 호출 순서대로 만든다(같은 입력이면 같은 결과)

    def complete(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 4096,
        timeout: float | None = None,
    ) -> LLMResult:
        last = messages[-1] if messages else {}
        last_blocks = _blocks(last.get("content"))
        after_tool = last.get("role") == "user" and any(b.get("type") == "tool_result" for b in last_blocks)
        scenario = match_scenario(_last_user_text(messages), self.scenarios)

        # 넘겨받은 도구 목록에 시나리오 도구가 없으면 부르지 않는다(tools=None 이면 제한 없음)
        allowed = None if tools is None else {t.get("name") for t in tools}
        can_call = scenario is not None and (allowed is None or scenario.tool in allowed)

        if can_call and not after_tool:
            self._calls += 1
            call = ToolCall(id=f"fake_tool_{self._calls}", name=scenario.tool, input={})
            return self._result(
                text="",
                tool_calls=[call],
                stop_reason="tool_use",
                content=[{"type": "tool_use", "id": call.id, "name": call.name, "input": {}}],
            )

        answer = scenario.answer if (scenario and after_tool) else DEFAULT_ANSWER
        return self._result(text=answer, tool_calls=[], stop_reason="end_turn", content=[{"type": "text", "text": answer}])

    def _result(self, *, text: str, tool_calls: list[ToolCall], stop_reason: str, content: list[dict]) -> LLMResult:
        return LLMResult(
            text=text,
            tool_calls=tool_calls,
            stop_reason=stop_reason,
            usage=Usage(),
            latency_ms=0,
            mode="demo",
            provider=self.name,
            model=FAKE_MODEL,
            assistant_content=content,
        )
