"""챗봇이 부를 수 있는 도구 — 모두 읽기 전용 조회. 쓰기(취소 · 상태 변경 · 발주 · 발송) 도구는 두지 않는다.

이름은 MCP 서버(`mcp_server/server.py`)와 같다. 결과는 `redact()` 를 거친 JSON 문자열로만 LLM 에 넘긴다.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from app import queries
from app.assistant.redact import redact
from app.config import Settings

logger = logging.getLogger(__name__)

MAX_ROWS = 50  # 목록은 앞에서 50건까지만 넘기고 전체 건수(total)를 같이 준다


def _no_input() -> dict[str, Any]:
    return {"type": "object", "properties": {}, "required": [], "additionalProperties": False}


TOOL_SPECS: list[dict[str, Any]] = [
    {
        "name": "unshipped_orders",
        "description": "미출고 주문 목록. 주문 후 기준일이 지났는데 송장이 없는 주문(채널 · 주문번호 · 주문 시각 · 기다린 일수).",
        "input_schema": _no_input(),
        "strict": True,
    },
    {
        "name": "delayed_shipments",
        "description": (
            "배송 지연 목록. 미집하(PICKUP_AFTER_DAYS)와 집하 이후 지연(STALLED_AFTER_DAYS)을 "
            "delay_kind와 shipment_stage로 구분. 취소·수동 확인 제외. 오래 멈춘 순."
        ),
        "input_schema": _no_input(),
        "strict": True,
    },
    {
        "name": "low_stock_products",
        "description": "품절 임박 상품. 재고+입고예정으로 버틸 일수가 리드타임+안전일수보다 짧은 상품.",
        "input_schema": _no_input(),
        "strict": True,
    },
    {
        "name": "reorder_suggestions",
        "description": "발주 추천 수량(최근 판매량 기준, 발주 단위로 올림). 추천일 뿐 발주는 하지 않는다.",
        "input_schema": _no_input(),
        "strict": True,
    },
    {
        "name": "find_order",
        "description": "채널과 채널 주문번호로 주문 한 건 조회(상태 · 품목 · 송장). 수령인 이름은 가려져 있다.",
        "input_schema": {
            "type": "object",
            "properties": {
                "channel": {"type": "string", "description": "판매채널 이름. 예: smartstore, coupang"},
                "channel_order_id": {"type": "string", "description": "채널의 주문번호"},
            },
            "required": ["channel", "channel_order_id"],
            "additionalProperties": False,
        },
        "strict": True,
    },
]
TOOL_NAMES = frozenset(t["name"] for t in TOOL_SPECS)


@dataclass(frozen=True)
class ToolOutput:
    content: str  # LLM 에 넘길 JSON 문자열(가림 뒤)
    is_error: bool = False


def _rows(rows: list[dict]) -> dict:
    return {"total": len(rows), "rows": rows[:MAX_ROWS]}


def _list_tool(fn: Callable[[Session, Settings, datetime], list[dict]]):
    return lambda session, settings, now, _input: _rows(fn(session, settings, now))


def _find_order(session: Session, settings: Settings, now: datetime, data: dict[str, Any]) -> dict:
    channel, order_id = data.get("channel"), data.get("channel_order_id")
    if not isinstance(channel, str) or not isinstance(order_id, str) or not channel or not order_id:
        raise ValueError("channel 과 channel_order_id 는 빈 값이 아닌 문자열이어야 합니다")
    order = queries.find_order(session, channel, order_id)
    return {"found": False} if order is None else {"found": True, "order": order}


HANDLERS: dict[str, Callable[[Session, Settings, datetime, dict[str, Any]], dict]] = {
    "unshipped_orders": _list_tool(queries.unshipped_orders),
    "delayed_shipments": _list_tool(queries.delayed_shipments),
    "low_stock_products": _list_tool(queries.low_stock),
    "reorder_suggestions": _list_tool(queries.reorder_suggestions),
    "find_order": _find_order,
}


def _dump(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


def run_tool(name: str, data: dict[str, Any], session: Session, settings: Settings, now: datetime) -> ToolOutput:
    """도구 하나 실행. 없는 도구 · 잘못된 입력 · 실행 오류는 예외 대신 is_error 결과로 돌려준다."""
    handler = HANDLERS.get(name)
    if handler is None:
        return ToolOutput(_dump({"error": f"없는 도구입니다: {name}. 이 챗봇은 읽기 전용 조회만 합니다."}), True)
    try:
        result = handler(session, settings, now, data or {})
    except ValueError as e:
        return ToolOutput(_dump({"error": str(e)}), True)
    except Exception as e:  # 내부 오류 내용은 LLM 에 넘기지 않는다
        logger.exception("도구 실행 실패: %s (%s)", name, type(e).__name__)
        return ToolOutput(_dump({"error": "도구 실행 중 오류가 났습니다"}), True)
    return ToolOutput(_dump(redact(result)))
