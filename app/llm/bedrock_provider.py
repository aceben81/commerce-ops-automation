"""AWS Bedrock 공급자 — 틀만 있다(결정: 구현은 뒤로 미룸).

연결할 때(구현 시 공식 문서로 다시 확인):
- 클라이언트: `from anthropic import AnthropicBedrockMantle` → `AnthropicBedrockMantle(aws_region="...")`
  (Messages API 형태 그대로 `client.messages.create(...)` 를 쓴다. 자격 증명은 AWS 기본 체인: 환경변수 · 프로필 · 역할)
- 모델 ID 에 `anthropic.` 접두어: 예 `anthropic.claude-sonnet-5-5`
- 환경변수 안: `LLM_PROVIDER=bedrock`, `AWS_REGION`, `LLM_MODEL=anthropic.claude-sonnet-5-5`
- 응답 변환은 `app.llm.anthropic_provider.to_result()` 를 그대로 쓸 수 있다(같은 Message 형태).
- 서버 측 fallback 은 Bedrock 에 없다. 결정대로 refusal 은 고정 안내문으로만 처리한다.
"""

from __future__ import annotations

from typing import Any

from app.llm.base import LLMError, LLMResult


class BedrockProvider:
    name = "bedrock"
    mode = "live"

    def __init__(self, **_: Any):
        pass

    def complete(
        self,
        *,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]] | None = None,
        max_tokens: int = 4096,
        timeout: float | None = None,
    ) -> LLMResult:
        raise LLMError("not_implemented", "Bedrock 공급자는 아직 구현하지 않았습니다(T-002: 틀만)")
