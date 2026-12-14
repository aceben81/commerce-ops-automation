"""운영 질문 챗봇 — 도구 호출 루프(Messages API 수동 루프).

질문 → 공급자 호출 → 도구 실행 → 결과 전달을 반복한다. 상한:
- 도구 호출 N회(`ASSISTANT_MAX_TOOL_CALLS`, 기본 6): 모델이 N+1번째 도구를 부르려 하면 멈춘다
- 전체 시간 T초(`ASSISTANT_TIMEOUT_S`, 기본 30): 공급자 호출 · 도구 실행 전에 남은 시간을 보고,
  공급자 호출에는 남은 시간을 timeout 으로 넘긴다
- 한 번 호출의 출력 토큰(`ASSISTANT_MAX_TOKENS`)
상한에 걸리면 LLM 에 다시 묻지 않고 "확인 못 함"과 그때까지 조회한 도구를 답한다.
시각은 `now`(업무 기준 시각)와 `clock`(경과 시간 측정용)을 주입받는다.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from sqlalchemy.orm import Session

from app.assistant.prompt import SYSTEM_PROMPT
from app.assistant.tools import TOOL_SPECS, run_tool
from app.config import Settings
from app.llm import REFUSAL_MESSAGE, LLMError, LLMProvider, Usage

logger = logging.getLogger(__name__)

StopKind = Literal["answered", "tool_limit", "time_limit", "max_tokens", "refusal"]


@dataclass(frozen=True)
class Limits:
    max_tool_calls: int = 6
    timeout_s: float = 30.0
    max_tokens: int = 8192

    @classmethod
    def from_settings(cls, settings: Settings) -> Limits:
        return cls(settings.assistant_max_tool_calls, settings.assistant_timeout_s, settings.assistant_max_tokens)


@dataclass(frozen=True)
class CallRecord:
    provider: str
    model: str
    stop_reason: str
    input_tokens: int
    output_tokens: int
    cache_read_input_tokens: int
    latency_ms: int


@dataclass
class AssistantResult:
    answer: str
    mode: str
    stop: StopKind
    tools_called: list[str] = field(default_factory=list)  # 모델이 부른 순서(없는 도구 포함 — 횟수에 센다)
    calls: list[CallRecord] = field(default_factory=list)
    latency_ms: int = 0

    @property
    def usage(self) -> Usage:
        return Usage(
            input_tokens=sum(c.input_tokens for c in self.calls),
            output_tokens=sum(c.output_tokens for c in self.calls),
            cache_read_input_tokens=sum(c.cache_read_input_tokens for c in self.calls),
        )


def cannot_confirm(reason: str, tools_called: list[str]) -> str:
    done = ", ".join(tools_called) if tools_called else "없음"
    return f"확인 못 함: {reason}. 지금까지 조회한 도구: {done}. 질문을 좁혀 다시 물어봐 주세요."


def run(
    question: str,
    *,
    provider: LLMProvider,
    session: Session,
    settings: Settings,
    now: datetime,
    limits: Limits | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> AssistantResult:
    limits = limits or Limits.from_settings(settings)
    started = clock()
    deadline = started + limits.timeout_s
    messages: list[dict[str, Any]] = [{"role": "user", "content": question}]
    result = AssistantResult(answer="", mode=provider.mode, stop="answered")

    def finish(stop: StopKind, answer: str) -> AssistantResult:
        result.stop, result.answer = stop, answer
        result.latency_ms = int((clock() - started) * 1000)
        logger.info(
            "assistant 끝: stop=%s tools=%s calls=%d latency_ms=%d",
            stop,
            result.tools_called,
            len(result.calls),
            result.latency_ms,
        )
        return result

    time_reason = f"시간 상한({limits.timeout_s:g}초)을 넘었습니다"

    while True:
        remaining = deadline - clock()
        if remaining <= 0:
            return finish("time_limit", cannot_confirm(time_reason, result.tools_called))
        try:
            r = provider.complete(
                system=SYSTEM_PROMPT, messages=messages, tools=TOOL_SPECS, max_tokens=limits.max_tokens, timeout=remaining
            )
        except LLMError as e:
            if e.kind == "timeout":
                return finish("time_limit", cannot_confirm(time_reason, result.tools_called))
            raise

        record = CallRecord(
            provider=r.provider,
            model=r.model,
            stop_reason=r.stop_reason,
            input_tokens=r.usage.input_tokens,
            output_tokens=r.usage.output_tokens,
            cache_read_input_tokens=r.usage.cache_read_input_tokens,
            latency_ms=r.latency_ms,
        )
        result.calls.append(record)
        logger.info(
            "assistant 호출 %d: provider=%s model=%s stop=%s in=%d out=%d cache_read=%d latency_ms=%d",
            len(result.calls),
            record.provider,
            record.model,
            record.stop_reason,
            record.input_tokens,
            record.output_tokens,
            record.cache_read_input_tokens,
            record.latency_ms,
        )

        if r.refused:
            return finish("refusal", REFUSAL_MESSAGE)
        if r.stop_reason == "max_tokens":
            return finish("max_tokens", cannot_confirm("답이 길이 상한에서 끊겼습니다", result.tools_called))
        if r.stop_reason != "tool_use" or not r.tool_calls:
            return finish("answered", r.text)

        messages.append({"role": "assistant", "content": r.assistant_content})
        tool_results: list[dict[str, Any]] = []
        for call in r.tool_calls:
            if len(result.tools_called) >= limits.max_tool_calls:
                reason = f"도구 호출 상한({limits.max_tool_calls}회)에 걸렸습니다"
                return finish("tool_limit", cannot_confirm(reason, result.tools_called))
            if clock() >= deadline:
                return finish("time_limit", cannot_confirm(time_reason, result.tools_called))
            result.tools_called.append(call.name)
            out = run_tool(call.name, call.input, session, settings, now)
            block: dict[str, Any] = {"type": "tool_result", "tool_use_id": call.id, "content": out.content}
            if out.is_error:
                block["is_error"] = True
            tool_results.append(block)
        # 한 응답의 도구 결과는 모두 한 user 메시지에 담는다
        messages.append({"role": "user", "content": tool_results})
