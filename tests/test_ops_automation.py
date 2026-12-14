"""T-005 업무 자동화 — 매일 알림 요약 · 배송 지연 안내 초안. 모두 가짜 응답기로 돈다(네트워크 없음)."""

from __future__ import annotations

import inspect
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import select

from app.config import Settings
from app.db import Base, make_engine, make_session_factory
from app.demo import SAMPLE, demo_adapters, demo_tracking, seed_products
from app.jobs import ops_provider, run_daily
from app.llm import DEMO_NOTICE, LLMError, LLMResult, Usage
from app.llm.ops_fake_provider import OpsFakeProvider
from app.models import NoticeDraft, Order
from app.notify.base import ConsoleNotifier
from app.services import notice_drafts
from app.services.alerts import DelayedShipment
from app.services.daily_summary import unknown_numbers
from app.services.invoices import read_invoices_csv
from app.services.notice_drafts import PENDING_APPROVAL, TEMPLATE, create_delay_drafts, has_contact
from tests.conftest import NOW

SETTINGS = Settings(database_url="unused", slack_webhook_url=None)
ROOT = Path(__file__).resolve().parent.parent


# ---------- 시험용 공급자 ----------


def _result(text: str, *, stop_reason: str = "end_turn", mode: str = "live") -> LLMResult:
    return LLMResult(
        text=text,
        tool_calls=[],
        stop_reason=stop_reason,
        usage=Usage(),
        latency_ms=0,
        mode=mode,
        provider="test",
        model="test-model",
        refusal_category="unknown" if stop_reason == "refusal" else None,
    )


class LiveLikeProvider:
    """실제 공급자 흉내(mode=live). 요약 · 초안에 줄 답을 정해 두고, 받은 요청을 모아 둔다."""

    name = "test"
    mode = "live"
    model = "test-model"

    def __init__(self, summary: str = "", notice: str | None = None, stop_reason: str = "end_turn"):
        self.summary = summary
        self.notice = notice
        self.stop_reason = stop_reason
        self.calls: list[dict] = []

    def complete(self, *, system, messages, tools=None, max_tokens=4096, timeout=None):
        self.calls.append({"system": system, "messages": messages, "timeout": timeout})
        content = messages[-1]["content"]
        if '"task": "delay_notice"' in content:
            text = self.notice if self.notice is not None else OpsFakeProvider().complete(system="", messages=messages).text
        else:
            text = self.summary
        return _result(text, stop_reason=self.stop_reason)


class FailingProvider:
    name = "test"
    mode = "live"
    model = "test-model"

    def __init__(self, kind: str):
        self.kind = kind
        self.calls = 0

    def complete(self, **kwargs):
        self.calls += 1
        raise LLMError(self.kind, f"시험용 실패({self.kind})")


# ---------- 도움 함수 ----------


def _fresh_session():
    engine = make_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = make_session_factory(engine)()
    seed_products(s)
    return s


def _run(session, llm=None):
    notifier = ConsoleNotifier()
    rows = read_invoices_csv(SAMPLE / "invoices.csv")
    result = run_daily(session, demo_adapters(), demo_tracking(), notifier, SETTINGS, NOW, invoice_rows=rows, llm=llm)
    return result, notifier


def _baseline_message() -> str:
    s = _fresh_session()
    try:
        _, notifier = _run(s, llm=None)
        return notifier.sent[0]
    finally:
        s.close()


def _drafts(session) -> list[NoticeDraft]:
    return list(session.scalars(select(NoticeDraft).order_by(NoticeDraft.channel_order_id)).all())


# ---------- 요약: 숫자 검사 ----------


def test_summary_with_only_input_numbers_is_put_on_top():
    s = _fresh_session()
    llm = LiveLikeProvider(summary="오늘은 미출고 3건과 배송 지연 2건을 먼저 확인해 주세요. 품절 임박 1개 SKU도 있습니다.")
    result, notifier = _run(s, llm)
    msg = notifier.sent[0]
    assert result["summary"] is True
    assert msg.startswith("오늘은 미출고 3건")
    assert msg.endswith(_baseline_message())  # 원래 알림은 그대로 아래에
    assert DEMO_NOTICE not in msg  # live 공급자면 데모 표시 없음


@pytest.mark.parametrize(
    "summary",
    [
        "오늘은 미출고 7건입니다.",  # 입력에 없는 건수
        "미출고 3건, 배송 지연 2건으로 모두 5건입니다.",  # 더해서 만든 숫자
        "미출고가 지난주보다 30% 늘었습니다.",  # 비율
        "12월 14일 기준 미출고 3건입니다.",  # 날짜
    ],
)
def test_summary_with_invented_number_is_dropped(summary):
    s = _fresh_session()
    result, notifier = _run(s, LiveLikeProvider(summary=summary))
    assert result["summary"] is False
    assert notifier.sent == [_baseline_message()]


def test_unknown_numbers_reads_commas_and_decimals():
    allowed = {"a": 1234, "b": 3}
    assert unknown_numbers("재고 1,234개, 3일", allowed) == []
    assert unknown_numbers("3.5일", allowed) == [3.5]
    assert unknown_numbers("숫자 없음", allowed) == []


def test_summary_input_has_numbers_only():
    s = _fresh_session()
    llm = LiveLikeProvider(summary="미출고 3건입니다.")
    _run(s, llm)
    summary_calls = [c for c in llm.calls if '"task": "daily_summary"' in c["messages"][-1]["content"]]
    assert len(summary_calls) == 1
    content = summary_calls[0]["messages"][-1]["content"]
    names = [o.recipient_name for o in s.scalars(select(Order)).all()]
    order_ids = [o.channel_order_id for o in s.scalars(select(Order)).all()]
    assert not any(n in content for n in names)
    assert not any(i in content for i in order_ids)


# ---------- 실제 공급자 실패 → 기존 알림만 ----------


@pytest.mark.parametrize("kind", ["timeout", "connection", "rate_limit", "server", "auth", "not_implemented"])
def test_live_provider_error_sends_original_alert_only(kind):
    s = _fresh_session()
    llm = FailingProvider(kind)
    result, notifier = _run(s, llm)
    assert notifier.sent == [_baseline_message()]
    assert result["summary"] is False
    assert result["notice_drafts_created"] == 0
    assert _drafts(s) == []
    assert llm.calls == 2  # 초안 1번 실패에서 멈추고, 요약 1번 — 지연 건마다 계속 부르지 않는다


@pytest.mark.parametrize("stop_reason", ["refusal", "max_tokens"])
def test_refusal_or_cut_answer_sends_original_alert_only(stop_reason):
    s = _fresh_session()
    llm = LiveLikeProvider(summary="미출고 3건입니다.", notice=TEMPLATE, stop_reason=stop_reason)
    result, notifier = _run(s, llm)
    assert notifier.sent == [_baseline_message()]
    assert result["summary"] is False
    assert _drafts(s) == []


class RaisingProvider:
    """LLMError 로 바뀌지 않은 예외를 그대로 던지는 공급자(SDK 응답 검증 오류 · 변환 중 오류 등을 흉내)."""

    name = "test"
    mode = "live"
    model = "test-model"

    def __init__(self, exc: Exception):
        self.exc = exc
        self.calls = 0

    def complete(self, **kwargs):
        self.calls += 1
        raise self.exc


@pytest.mark.parametrize("exc", [RuntimeError("응답 검증 실패"), ValueError("변환 실패"), KeyError("content"), TypeError("x")])
def test_unexpected_provider_exception_sends_original_alert_only(exc, caplog):
    s = _fresh_session()
    llm = RaisingProvider(exc)
    with caplog.at_level("WARNING", logger="app.services.ops_llm"):
        result, notifier = _run(s, llm)
    assert notifier.sent == [_baseline_message()]
    assert result["summary"] is False
    assert result["notice_drafts_created"] == 0
    assert _drafts(s) == []
    assert llm.calls == 2  # 요약 1번 · 초안 1번(첫 실패에서 멈춤)
    records = [r for r in caplog.records if r.name == "app.services.ops_llm"]
    assert len(records) == 2  # 호출마다 한 줄
    assert all(type(exc).__name__ in r.getMessage() and "\n" not in r.getMessage() for r in records)
    assert all(r.exc_info is None for r in records)  # 추적 정보(여러 줄)를 남기지 않는다


def test_without_llm_nothing_changes():
    s = _fresh_session()
    result, notifier = _run(s, llm=None)
    assert result["summary"] is False and result["notice_drafts_created"] == 0
    assert notifier.sent[0].startswith("*미출고 3건*")
    assert _drafts(s) == []


# ---------- 키 없음 → 데모 모드 ----------


@pytest.mark.parametrize("env", [{}, {"LLM_PROVIDER": "anthropic"}, {"LLM_PROVIDER": "anthropic", "ANTHROPIC_API_KEY": " "}])
def test_no_key_runs_ops_fake_with_demo_notice(monkeypatch, env):
    for k in ("LLM_PROVIDER", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    llm = ops_provider()
    assert isinstance(llm, OpsFakeProvider) and llm.mode == "demo"

    s = _fresh_session()
    result, notifier = _run(s, llm)
    msg = notifier.sent[0]
    assert result["summary"] is True
    assert msg.startswith(DEMO_NOTICE + "\n")
    assert msg.endswith(_baseline_message())
    drafts = _drafts(s)
    assert len(drafts) == result["delayed"] == 2
    assert all(d.body.startswith(DEMO_NOTICE + "\n") for d in drafts)
    assert all(d.mode == "demo" for d in drafts)


def test_ops_fake_summary_passes_number_check_in_every_case():
    numbers = {
        "unshipped": 3,
        "unshipped_max_days": 26,
        "delayed": 0,
        "delayed_max_days": 0,
        "stockout_soon_skus": 1,
        "overstock_skus": 0,
        "invoice_register_failed": 2,
        "invoice_unknown_orders": 1,
        "invoice_conflicts": 0,
    }
    from app.llm.ops_fake_provider import fake_summary

    assert unknown_numbers(fake_summary(numbers), numbers) == []
    zero = dict.fromkeys(numbers, 0)
    assert unknown_numbers(fake_summary(zero), zero) == []


# ---------- 초안: 승인 대기로만 저장 · 발송 함수 없음 · 멱등 ----------


def test_drafts_are_saved_only_as_pending_approval_in_given_format():
    s = _fresh_session()
    result, _ = _run(s, OpsFakeProvider())
    drafts = _drafts(s)
    assert result["notice_drafts_created"] == 2
    assert {d.status for d in drafts} == {PENDING_APPROVAL}
    for d in drafts:
        assert "안녕하세요, 고객님. 데모상점입니다." in d.body
        assert f"주문번호 {d.channel_order_id}" in d.body
        assert d.created_at == NOW


def test_notice_drafts_module_has_no_sending_or_status_change():
    funcs = {
        name for name, fn in inspect.getmembers(notice_drafts, inspect.isfunction) if fn.__module__ == notice_drafts.__name__
    }
    assert funcs == {"has_contact", "draft_problem", "create_delay_drafts"}
    src = inspect.getsource(notice_drafts)
    for banned in ("httpx", "requests", "notify", "Slack", "smtplib", "def send", "def approve"):
        assert banned not in src
    # 앱 코드 어디에서도 초안 상태를 PENDING_APPROVAL 이외 값으로 쓰지 않는다
    users = [p for p in (ROOT / "app").rglob("*.py") if "NoticeDraft" in p.read_text(encoding="utf-8")]
    assert sorted(p.name for p in users) == ["models.py", "notice_drafts.py"]


def test_running_twice_keeps_one_draft_per_order_and_does_not_overwrite():
    s = _fresh_session()
    _run(s, OpsFakeProvider())
    before = {(d.channel_order_id, d.body) for d in _drafts(s)}
    other = LiveLikeProvider(summary="미출고 3건입니다.", notice="안녕하세요, 고객님. 다른 문구 {id}")
    result, _ = _run(s, other)
    assert result["notice_drafts_created"] == 0
    assert {(d.channel_order_id, d.body) for d in _drafts(s)} == before
    assert not any('"task": "delay_notice"' in c["messages"][-1]["content"] for c in other.calls)  # 다시 부르지도 않음


def test_draft_limit_per_run():
    s = _fresh_session()
    delayed = [DelayedShipment("smartstore", f"T{i:04d}", "가상택배", f"9{i:011d}", "집하", 4) for i in range(5)]
    r = create_delay_drafts(s, OpsFakeProvider(), delayed, NOW, shop_name="데모상점", timeout=1, limit=3)
    assert r.created == 3 and len(_drafts(s)) == 3


# ---------- 초안: 연락처 · 고객 이름 ----------


@pytest.mark.parametrize(
    "extra",
    [
        "문의는 010-1234-5678 로 주세요.",
        "문의: 02 123 4567",
        "help@demo-shop.example 로 문의",
        "https://demo.example/track",
        "www.demo-shop.com",
    ],
)
def test_draft_with_contact_is_not_saved(extra):
    s = _fresh_session()
    delayed = [DelayedShipment("smartstore", "T0001", "가상택배", "900000000001", "집하", 4)]
    notice = TEMPLATE.format(shop_name="데모상점", channel_order_id="T0001", carrier="가상택배", current_status="집하") + extra
    r = create_delay_drafts(s, LiveLikeProvider(notice=notice), delayed, NOW, shop_name="데모상점", timeout=1, limit=10)
    assert r.created == 0 and r.rejected == 1
    assert _drafts(s) == []


def test_has_contact_does_not_flag_order_or_tracking_numbers():
    assert not has_contact("주문번호 2026000031, 운송장 244049912883, 현재 '집하' 단계")
    assert has_contact("010-1234-5678")


def test_draft_with_customer_name_is_not_saved():
    s = _fresh_session()
    s.add(
        Order(
            channel="smartstore",
            channel_order_id="T0002",
            ordered_at=datetime(2026, 12, 1),
            recipient_name="김테스트",
            recipient_zipcode="00000",
        )
    )
    s.commit()
    delayed = [DelayedShipment("smartstore", "T0002", "가상택배", "900000000002", "집하", 4)]
    notice = "안녕하세요, 김테스트 고객님. 주문번호 T0002 배송이 지연되고 있습니다."
    r = create_delay_drafts(s, LiveLikeProvider(notice=notice), delayed, NOW, shop_name="데모상점", timeout=1, limit=10)
    assert r.rejected == 1 and _drafts(s) == []


# ---------- LLM 에 보내기 전 가림(redact) ----------


def test_name_and_phone_are_masked_before_llm():
    s = _fresh_session()
    s.add(
        Order(
            channel="smartstore",
            channel_order_id="T0003",
            ordered_at=datetime(2026, 12, 1),
            recipient_name="박샘플",
            recipient_zipcode="00000",
        )
    )
    s.commit()
    # 택배사 상태 문구에 기사 전화번호가 섞여 들어온 경우
    delayed = [DelayedShipment("smartstore", "T0003", "가상택배", "900000000003", "배송기사 010-9876-5432 연락요망", 4)]
    llm = LiveLikeProvider()
    create_delay_drafts(s, llm, delayed, NOW, shop_name="데모상점", timeout=1, limit=10)
    sent = llm.calls[0]["messages"][-1]["content"]
    assert "010-9876-5432" not in sent
    assert "[전화번호 가림]" in sent
    assert "박샘플" not in sent
    assert "T0003" in sent  # 주문번호는 답의 근거라 그대로


def test_ask_text_masks_name_and_phone_keys_with_t003_redact():
    from app.services.ops_llm import ask_text

    llm = LiveLikeProvider(summary="확인")
    payload = {"task": "x", "recipient_name": "박샘플", "recipient_phone": "010-1111-2222", "memo": "연락처 010-3333-4444"}
    assert ask_text(llm, system="s", payload=payload, timeout=1) == "확인"
    sent = llm.calls[0]["messages"][-1]["content"]
    assert "박샘플" not in sent and "박**" in sent
    assert "010-1111-2222" not in sent and "010-3333-4444" not in sent
    assert llm.calls[0]["timeout"] == 1


def test_bad_llm_provider_setting_does_not_stop_alert(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "nope")
    assert ops_provider() is None
    s = _fresh_session()
    result, notifier = _run(s, ops_provider())
    assert notifier.sent == [_baseline_message()] and result["summary"] is False


def test_refusal_is_logged_as_refusal(caplog):
    from app.services.ops_llm import ask_text

    llm = LiveLikeProvider(summary="", stop_reason="refusal")
    with caplog.at_level("WARNING", logger="app.services.ops_llm"):
        assert ask_text(llm, system="s", payload={"task": "x"}, timeout=1) is None
    assert "거절" in caplog.text
