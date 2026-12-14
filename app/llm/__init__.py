"""LLM 공급자 선택.

`LLM_PROVIDER=anthropic|bedrock|fake`
- 값이 없으면 fake(가짜 응답기) — 키가 있어도 live 로 가려면 anthropic 을 적어야 한다. NO_KEY_NOTICE 를 로그에 남긴다
- anthropic 인데 `ANTHROPIC_API_KEY` 가 없으면 fake 로 떨어지고 NO_KEY_NOTICE 를 로그에 남긴다
- 그 밖의 값은 설정 실수로 보고 ValueError
고른 공급자는 로그 한 줄로 남긴다(키 값은 남기지 않는다).
"""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping

from app.llm.base import DEMO_NOTICE, REFUSAL_MESSAGE, LLMError, LLMProvider, LLMResult, ToolCall, Usage
from app.llm.fake_provider import FakeProvider

logger = logging.getLogger(__name__)

NO_KEY_NOTICE = "API 키가 연결되지 않아 데모 모드로 답합니다"
PROVIDERS = ("anthropic", "bedrock", "fake")

__all__ = [
    "DEMO_NOTICE",
    "NO_KEY_NOTICE",
    "REFUSAL_MESSAGE",
    "LLMError",
    "LLMProvider",
    "LLMResult",
    "ToolCall",
    "Usage",
    "get_provider",
]


def get_provider(env: Mapping[str, str] | None = None) -> LLMProvider:
    env = os.environ if env is None else env
    choice = (env.get("LLM_PROVIDER") or "fake").strip().lower()
    if choice not in PROVIDERS:
        raise ValueError(f"LLM_PROVIDER 값이 잘못됐습니다: {choice!r} (가능: {', '.join(PROVIDERS)})")

    if choice == "anthropic":
        key = env.get("ANTHROPIC_API_KEY") or ""
        if key.strip():
            from app.llm.anthropic_provider import AnthropicProvider

            provider: LLMProvider = AnthropicProvider(
                api_key=key.strip(), model=env.get("LLM_MODEL") or None, effort=env.get("LLM_EFFORT") or None
            )
            logger.info("LLM 공급자: anthropic (mode=live, model=%s, effort=%s)", provider.model, provider.effort)
            return provider
        logger.warning("LLM 공급자: fake (mode=demo) — %s", NO_KEY_NOTICE)
        return FakeProvider()

    if choice == "bedrock":
        from app.llm.bedrock_provider import BedrockProvider

        logger.info("LLM 공급자: bedrock (틀만 — 호출하면 not_implemented)")
        return BedrockProvider()

    if env.get("LLM_PROVIDER"):
        logger.info("LLM 공급자: fake (mode=demo)")
    else:
        logger.warning("LLM 공급자: fake (mode=demo, LLM_PROVIDER 미설정) — %s", NO_KEY_NOTICE)
    return FakeProvider()
