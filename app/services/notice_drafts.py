"""배송 지연 고객 안내 문구 초안(LLM) — 만들어 "승인 대기"로 저장하는 데까지만.

이 모듈에는 초안을 고객에게 보내거나 상태를 바꾸는 함수가 없다(CLAUDE.md 6번 · T-005 결정).
보내는 기능은 사람이 승인하는 단계와 함께 따로 만든다.

- 주문 하나에 초안 하나. 이미 있으면 다시 만들지도 덮어쓰지도 않는다(멱등).
- LLM 에는 고객 이름 · 전화 · 주소를 보내지 않는다. 보내는 값도 redact() 를 거친다(ops_llm.ask_text).
- 답에 연락처 모양(전화 · 이메일 · URL)이 있거나, 주문번호가 빠졌거나, 고객 이름이 들어 있으면 저장하지 않는다.
- LLM 호출이 실패하면 그 자리에서 멈춘다(같은 장애로 남은 건도 실패할 것이므로). 알림은 그대로 나간다.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assistant.redact import PHONE_RE
from app.llm import LLMProvider
from app.models import NoticeDraft, Order
from app.services.alerts import DelayedShipment
from app.services.ops_llm import ask_text, with_demo_notice

logger = logging.getLogger(__name__)

TASK = "delay_notice"
PENDING_APPROVAL = "PENDING_APPROVAL"  # 승인 대기 — 이 저장소의 코드가 쓰는 유일한 상태

# 사람이 정한 형식(T-005 결정). 고객 이름 대신 "고객님".
TEMPLATE = (
    "안녕하세요, 고객님. {shop_name}입니다.\n"
    "주문하신 상품(주문번호 {channel_order_id})이 택배사 사정으로 배송이 지연되고 있습니다.\n"
    "현재 {carrier}에서 '{current_status}' 단계이며, 빠르게 받아 보실 수 있도록 확인하고 있습니다.\n"
    "불편을 드려 죄송합니다."
)

SYSTEM_PROMPT = f"""너는 온라인 쇼핑몰의 배송 지연 고객 안내 문구 초안을 쓰는 도우미다. 초안은 사람이 검토한 뒤 보낸다.
입력은 JSON 하나다(shop_name · channel_order_id · carrier · current_status).
아래 형식을 그대로 따르고 중괄호 자리만 입력 값으로 채운다. 문장을 더하거나 빼지 않는다.
---
{TEMPLATE}
---
규칙:
- 고객 이름을 쓰지 않고 "고객님"으로 부른다.
- 전화번호 · 이메일 · 웹 주소 · 도착 예정일 · 보상 약속을 넣지 않는다.
- 초안 본문만 답한다(설명 · 따옴표 · 마크다운 없이)."""

EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
URL_RE = re.compile(r"(?i)\b(?:https?://|www\.)\S+|\b[\w-]+\.(?:com|net|kr|co\.kr|io)\b")


@dataclass(frozen=True)
class DraftRunResult:
    created: int = 0
    existing: int = 0  # 이미 초안이 있어 건너뜀
    rejected: int = 0  # 검사에 걸려 저장하지 않음
    failed: bool = False  # LLM 호출 실패로 중간에 멈춤


def has_contact(text: str) -> bool:
    """실제처럼 보이는 연락처(전화 · 이메일 · URL)가 있으면 True."""
    return bool(PHONE_RE.search(text) or EMAIL_RE.search(text) or URL_RE.search(text))


def draft_problem(text: str, *, channel_order_id: str, recipient_name: str | None) -> str | None:
    """저장하면 안 되는 이유. 없으면 None."""
    if has_contact(text):
        return "연락처 모양"
    if channel_order_id not in text:
        return "주문번호 빠짐"
    if "고객님" not in text:
        return "호칭 빠짐"
    if recipient_name and recipient_name.strip() and recipient_name.strip() in text:
        return "고객 이름 들어감"
    return None


def create_delay_drafts(
    session: Session,
    provider: LLMProvider,
    delayed: list[DelayedShipment],
    now: datetime,
    *,
    shop_name: str,
    timeout: float,
    limit: int,
) -> DraftRunResult:
    existing_keys = {tuple(r) for r in session.execute(select(NoticeDraft.channel, NoticeDraft.channel_order_id))}
    created = existing = rejected = 0
    failed = False
    for d in delayed:
        if (d.channel, d.channel_order_id) in existing_keys:
            existing += 1
            continue
        if created + rejected >= limit:
            break
        payload = {
            "task": TASK,
            "shop_name": shop_name,
            "channel_order_id": d.channel_order_id,
            "carrier": d.carrier,
            "current_status": d.last_status,
        }
        text = ask_text(provider, system=SYSTEM_PROMPT, payload=payload, timeout=timeout)
        if text is None:
            failed = True
            break
        name = session.scalar(
            select(Order.recipient_name).where(Order.channel == d.channel, Order.channel_order_id == d.channel_order_id)
        )
        problem = draft_problem(text, channel_order_id=d.channel_order_id, recipient_name=name)
        if problem:
            logger.warning("안내 초안 버림(%s): %s %s", problem, d.channel, d.channel_order_id)
            rejected += 1
            continue
        session.add(
            NoticeDraft(
                channel=d.channel,
                channel_order_id=d.channel_order_id,
                tracking_no=d.tracking_no,
                body=with_demo_notice(provider, text),
                status=PENDING_APPROVAL,
                mode=provider.mode,
                model=getattr(provider, "model", provider.name),
                created_at=now,
            )
        )
        existing_keys.add((d.channel, d.channel_order_id))
        created += 1
    session.commit()
    return DraftRunResult(created=created, existing=existing, rejected=rejected, failed=failed)
