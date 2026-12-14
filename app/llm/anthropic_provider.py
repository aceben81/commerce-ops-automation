"""Anthropic API 공급자(공식 SDK `anthropic` 2.x).

- 키는 환경변수 `ANTHROPIC_API_KEY` 로만 받는다. 코드 · 로그에 값을 남기지 않는다.
- 모델 `LLM_MODEL`(기본 claude-sonnet-5-5), effort `LLM_EFFORT`(기본 low — 대화형은 low부터 시험).
- thinking 은 보내지 않는다(Sonnet 5.5 는 `disabled` 가 400, 생략하면 adaptive).
- tool_choice 도 보내지 않는다(기본 auto. Sonnet 5.5 에서 any/tool 강제는 400).
- temperature · top_p · top_k 는 보내지 않는다(SDK 2.x 가 쓰는 API 버전 2026-10-21 에서 400).
- 서버 측 fallback 은 쓰지 않는다(결정). refusal 은 고정 안내문으로 바꾼다.
- `timeout`(초)을 받으면 그 호출만 그 시간으로 자르고 재시도하지 않는다(SDK 는 timeout 도 재시도해서
  실제 시간이 timeout×(재시도+1) 까지 늘어나므로). 넘으면 LLMError(kind="timeout").
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from typing import Any

import anthropic

from app.llm.base import REFUSAL_MESSAGE, LLMError, LLMResult, ToolCall, Usage

DEFAULT_MODEL = "claude-sonnet-5-5"
DEFAULT_EFFORT = "low"
EFFORTS = {"low", "medium", "high", "xhigh", "max"}


class AnthropicProvider:
    name = "anthropic"
    mode = "live"

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str | None = None,
        effort: str | None = None,
        client: Any | None = None,
        clock: Callable[[], float] = time.perf_counter,
    ):
        self.model = model or os.getenv("LLM_MODEL") or DEFAULT_MODEL
        self.effort = (effort or os.getenv("LLM_EFFORT") or DEFAULT_EFFORT).lower()
        if self.effort not in EFFORTS:
            raise ValueError(f"LLM_EFFORT 값이 잘못됐습니다: {self.effort!r} (가능: {sorted(EFFORTS)})")
        self._clock = clock
        if client is not None:
            self._client = client  # 시험에서 가짜 클라이언트를 넣는다
        else:
            key = api_key or os.getenv("ANTHROPIC_API_KEY")
            if not key:
                raise LLMError("auth", "ANTHROPIC_API_KEY 가 없습니다")
            # 인증 정보는 하나만 넘긴다(2.x: 둘 이상이면 ValueError)
            self._client = anthropic.Anthropic(api_key=key)

    def complete(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 4096,
        timeout: float | None = None,
    ) -> LLMResult:
        params: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": messages,
            "output_config": {"effort": self.effort},
        }
        if tools:
            params["tools"] = tools

        client = self._client if timeout is None else self._client.with_options(timeout=timeout, max_retries=0)
        started = self._clock()
        try:
            response = client.messages.create(**params)
        except anthropic.AuthenticationError as e:
            raise LLMError("auth", "API 키 인증 실패", status_code=e.status_code) from e
        except anthropic.PermissionDeniedError as e:
            raise LLMError("auth", "API 키 권한 없음", status_code=e.status_code) from e
        except anthropic.RateLimitError as e:
            raise LLMError("rate_limit", "요청 한도 초과(재시도 후)", status_code=e.status_code) from e
        except anthropic.BadRequestError as e:
            raise LLMError("bad_request", f"잘못된 요청: {e.message}", status_code=e.status_code) from e
        except anthropic.InternalServerError as e:
            raise LLMError("server", "Anthropic 서버 오류", status_code=e.status_code) from e
        except anthropic.APIStatusError as e:
            raise LLMError("api", f"API 오류: {e.message}", status_code=e.status_code) from e
        except anthropic.APITimeoutError as e:  # APIConnectionError 의 하위 클래스라 먼저 잡는다
            raise LLMError("timeout", "Anthropic API 호출이 시간 상한을 넘었습니다") from e
        except anthropic.APIConnectionError as e:
            raise LLMError("connection", "Anthropic API 에 연결하지 못했습니다") from e
        latency_ms = int((self._clock() - started) * 1000)
        return to_result(response, latency_ms=latency_ms, provider=self.name)

    def count_tokens(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
    ) -> int:
        """이 모델로 보냈을 때의 입력 토큰 수(`messages.count_tokens`, 과금 없음). eval 예상 비용 계산용."""
        params: dict[str, Any] = {"model": self.model, "system": system, "messages": messages}
        if tools:
            params["tools"] = tools
        try:
            return self._client.messages.count_tokens(**params).input_tokens
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as e:
            raise LLMError("auth", "API 키 인증 실패", status_code=e.status_code) from e
        except anthropic.APIStatusError as e:
            raise LLMError("api", f"토큰 세기 실패: {e.message}", status_code=e.status_code) from e
        except anthropic.APIConnectionError as e:
            raise LLMError("connection", "Anthropic API 에 연결하지 못했습니다") from e


def to_result(response: Any, *, latency_ms: int, provider: str) -> LLMResult:
    """SDK 응답(Message)을 LLMResult 로 바꾼다. SDK 객체는 밖으로 내보내지 않는다."""
    texts: list[str] = []
    tool_calls: list[ToolCall] = []
    for block in response.content:
        if block.type == "text":
            texts.append(block.text)
        elif block.type == "tool_use":
            tool_calls.append(ToolCall(id=block.id, name=block.name, input=dict(block.input)))

    refusal_category = None
    text = "".join(texts)
    if response.stop_reason == "refusal":
        details = getattr(response, "stop_details", None)
        refusal_category = (getattr(details, "category", None) if details else None) or "unknown"
        text = REFUSAL_MESSAGE
        tool_calls = []  # 거절된 응답의 도구 호출은 실행하지 않는다

    u = response.usage
    usage = Usage(
        input_tokens=u.input_tokens or 0,
        output_tokens=u.output_tokens or 0,
        cache_read_input_tokens=getattr(u, "cache_read_input_tokens", None) or 0,
    )
    return LLMResult(
        text=text,
        tool_calls=tool_calls,
        stop_reason=response.stop_reason or "",
        usage=usage,
        latency_ms=latency_ms,
        mode="live",
        provider=provider,
        model=response.model,
        assistant_content=[block.to_dict(mode="json") for block in response.content],
        refusal_category=refusal_category,
    )
