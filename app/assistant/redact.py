"""LLM 에 보내기 전 개인정보 가림.

- 이름 칸: 첫 글자만 남긴다(`김테스트` → `김***`).
- 전화 · 주소 칸: 통째로 가린다.
- 그 밖의 문자열: 전화번호 모양(010-1234-5678 · 02 123 4567 등)만 가린다.
- 주문번호 · 송장번호 · SKU 칸과 숫자 값은 그대로 둔다(답의 근거라서).
"""

from __future__ import annotations

import re
from typing import Any

NAME_KEYS = frozenset({"recipient_name", "customer_name", "buyer_name"})
WHOLE_KEYS = frozenset({"recipient_phone", "phone", "buyer_phone", "address", "recipient_address", "recipient_zipcode"})
KEEP_KEYS = frozenset({"channel_order_id", "tracking_no", "sku"})

MASKED = "[가림]"
PHONE_MASK = "[전화번호 가림]"
# 앞뒤가 글자 · 숫자 · 하이픈이면 다른 번호의 일부로 보고 건드리지 않는다
PHONE_RE = re.compile(r"(?<![\w-])0\d{1,2}[-. ]?\d{3,4}[-. ]?\d{4}(?![\w-])")


def mask_name(name: str) -> str:
    name = name.strip()
    if len(name) <= 1:
        return "*" if name else ""
    return name[0] + "*" * (len(name) - 1)


def mask_phones(text: str) -> str:
    return PHONE_RE.sub(PHONE_MASK, text)


def redact(value: Any, key: str | None = None) -> Any:
    """dict · list · str 를 재귀로 돌며 가린 사본을 돌려준다(원본은 바꾸지 않는다)."""
    if isinstance(value, dict):
        return {k: redact(v, k) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [redact(v, key) for v in value]
    if not isinstance(value, str):
        return value
    if key in NAME_KEYS:
        return mask_name(value)
    if key in WHOLE_KEYS:
        return MASKED if value else value
    if key in KEEP_KEYS:
        return value
    return mask_phones(value)
