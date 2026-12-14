"""업무 자동화(요약 · 안내 초안)가 LLM 을 한 번 부르는 공통 함수.

실패하면 예외를 밖으로 내지 않고 None 을 돌려준다 — 매일 알림이 LLM 때문에 멈추면 안 되므로.
실패: LLMError(오류 · 시간 초과 · not_implemented) · 그 밖의 모든 예외(SDK 가 LLMError 로 바꾸지 않은 것 등)
· refusal · end_turn 이 아닌 끝(max_tokens 등 잘린 답) · 빈 답.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from app.assistant.redact import redact
from app.llm import DEMO_NOTICE, LLMError, LLMProvider

logger = logging.getLogger(__name__)


def ask_text(
    provider: LLMProvider, *, system: str, payload: dict[str, Any], timeout: float, max_tokens: int = 1024
) -> str | None:
    """payload 를 가린 뒤(redact) JSON 한 덩어리로 보내고 답 텍스트를 돌려준다. 실패면 None."""
    content = json.dumps(redact(payload), ensure_ascii=False, sort_keys=True)
    try:
        r = provider.complete(
            system=system, messages=[{"role": "user", "content": content}], max_tokens=max_tokens, timeout=timeout
        )
    except LLMError as e:
        logger.warning("업무 자동화 LLM 호출 실패(kind=%s) — 기존 알림만 보낸다", e.kind)
        return None
    except Exception as e:  # 예상 밖 예외도 알림을 멈추면 안 된다. 메시지에는 보낸 값이 섞일 수 있어 종류만 남긴다.
        logger.warning("업무 자동화 LLM 호출 중 예상 밖 오류(%s) — 기존 알림만 보낸다", type(e).__name__)
        return None
    if r.refused:
        logger.warning("업무 자동화 LLM 거절(category=%s) — 기존 알림만 보낸다", r.refusal_category)
        return None
    if r.stop_reason != "end_turn":
        logger.warning("업무 자동화 LLM 답이 끝나지 않음(stop_reason=%s) — 버린다", r.stop_reason)
        return None
    text = r.text.strip()
    return text or None


def with_demo_notice(provider: LLMProvider, text: str) -> str:
    """키 없이 가짜 응답기로 돌 때(mode=demo)는 맨 앞에 데모 표시를 붙인다."""
    return f"{DEMO_NOTICE}\n{text}" if provider.mode == "demo" else text
