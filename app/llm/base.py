"""LLM 공급자 공통 인터페이스.

공급자(Anthropic · Bedrock · 가짜 응답기)는 모두 `LLMProvider.complete()` 하나를 구현하고,
결과는 SDK 객체가 아닌 `LLMResult` 로만 내보낸다. 밖에서는 어떤 공급자인지 몰라도 된다.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

Mode = Literal["live", "demo"]

# 화면 · 응답에 붙이는 데모 표시(결정: 키 없이 가짜 응답기로 돌 때)
DEMO_NOTICE = "데모 모드 — 실제 AI 아님(API 키 미연결)"
# refusal(안전 분류기가 거절)일 때 사용자에게 보여 줄 고정 안내문
REFUSAL_MESSAGE = "이 요청에는 답할 수 없습니다. 질문을 바꿔 다시 물어봐 주세요."


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    input: dict[str, Any]


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_input_tokens: int = 0


@dataclass(frozen=True)
class LLMResult:
    text: str
    tool_calls: list[ToolCall]
    stop_reason: str
    usage: Usage
    latency_ms: int
    mode: Mode
    provider: str
    model: str
    # 다음 턴에 assistant 메시지로 그대로 돌려보낼 내용(dict 목록). thinking 블록도 바꾸지 않고 담는다.
    assistant_content: list[dict[str, Any]] = field(default_factory=list)
    # stop_reason == "refusal" 일 때만 값이 있다(예: "cyber"). 카테고리 없이 거절되면 "unknown".
    refusal_category: str | None = None

    @property
    def refused(self) -> bool:
        return self.stop_reason == "refusal"


ErrorKind = Literal["auth", "rate_limit", "connection", "timeout", "bad_request", "server", "api", "not_implemented"]


class LLMError(Exception):
    """공급자 호출 실패. SDK 예외를 이 하나로 바꿔 밖으로 낸다(키 · 응답 본문은 담지 않는다)."""

    def __init__(self, kind: ErrorKind, message: str, *, status_code: int | None = None):
        super().__init__(message)
        self.kind = kind
        self.status_code = status_code


class LLMProvider(Protocol):
    name: str
    mode: Mode

    def complete(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 4096,
        timeout: float | None = None,  # 이 호출에 쓸 수 있는 초. 넘으면 LLMError(kind="timeout")
    ) -> LLMResult: ...
