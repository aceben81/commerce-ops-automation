"""매일 실행하는 작업. 로컬에서는 `python -m app.jobs`, AWS에서는 lambda_handler로 실행한다."""

import logging
import os
from dataclasses import asdict, replace
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.channels.base import ChannelAdapter
from app.config import Settings, get_settings
from app.db import Base, make_engine, make_session_factory
from app.llm import LLMProvider, get_provider
from app.llm.fake_provider import FakeProvider
from app.llm.ops_fake_provider import OpsFakeProvider
from app.log_redact import install_secret_redaction
from app.notify.base import ConsoleNotifier, Notifier
from app.notify.slack import SlackNotifier
from app.services.alerts import find_delayed, find_unshipped, manual_reviews, refresh_tracking
from app.services.daily_summary import make_daily_summary, summary_numbers
from app.services.inventory import inbound_rows, stock_report
from app.services.invoices import InvoiceRow, match_invoices, read_invoices_csv, register_pending_invoices
from app.services.notice_drafts import DraftRunResult, create_delay_drafts
from app.services.orders import ingest_orders
from app.services.report import build_daily_message
from app.tracking.base import TrackingClient

logger = logging.getLogger(__name__)

# 알림 단계를 마치면 남기는 표시. AWS 에서는 이 줄을 세는 로그 지표로 "알림 전송까지 성공"을 본다(T-007 실패 알람).
ALERT_DONE_MARK = "DAILY_ALERT_DONE"
# 요청 URL 을 로그에 남기는 HTTP 라이브러리 로거(웹훅 URL 노출 방지, T-007 PR 7 리뷰)
SECRET_URL_LOGGERS = ("httpx", "httpcore")


def run_daily(
    session,
    adapters: dict[str, ChannelAdapter],
    tracking: TrackingClient,
    notifier: Notifier,
    settings: Settings,
    now: datetime,
    invoice_rows: list[InvoiceRow] | None = None,
    llm: LLMProvider | None = None,
) -> dict:
    """llm 이 있으면 알림 맨 위 요약 · 배송 지연 안내 초안(승인 대기)을 더한다. LLM 이 실패해도 알림은 그대로 나간다.

    순서(T-005 결정): 요약(전체 예산 OPS_SUMMARY_BUDGET_S 안에서만) → 알림 발송 → 초안.
    초안은 알림을 보낸 뒤에 만들므로 초안 호출 · 저장이 느리거나 실패해도 알림은 늦어지거나 막히지 않는다."""
    # 기존 송장의 집하를 먼저 반영하여 이미 집하된 주문을 자동 취소하지 않는다.
    refresh_tracking(session, tracking)
    since = now - timedelta(days=settings.sales_window_days)
    ingested = {name: ingest_orders(session, a.fetch_orders(since)).created for name, a in adapters.items()}
    matched = match_invoices(session, invoice_rows, now) if invoice_rows else None
    if matched and matched.shipment_ids:
        refresh_tracking(session, tracking, shipment_ids=matched.shipment_ids)
    reg = register_pending_invoices(session, adapters)
    unshipped = find_unshipped(session, now, settings.unshipped_after_days)
    delayed = find_delayed(session, now, settings.stalled_after_days, settings.pickup_after_days)
    stock = stock_report(session, now, settings.sales_window_days, settings.safety_days, settings.overstock_days)
    sections = [build_daily_message(unshipped, delayed, stock, inbound=inbound_rows(session, now, True))]
    if reg.gave_up:
        sections.append(f"*송장 등록 실패(수동 확인 필요) {len(reg.gave_up)}건*\n" + "\n".join(f"• {x}" for x in reg.gave_up))
    if matched:
        issues = [r for r in matched.rows if r.outcome not in {"matched", "duplicate"}]
        if issues:
            actions = {
                "FIX_INPUT_THEN_REPROCESS": "입력 확인·수정 후 재처리",
                "CANCELED_DO_NOT_RETRY": "취소로 차단·재처리 제외",
                "MANUAL_REVIEW_REQUIRED": "수동 확인 전 차단",
            }
            lines = [f"• 행 {r.row_number} {r.channel}:{r.channel_order_id} {r.reason} ({actions[r.action]})" for r in issues]
            sections.append("*송장 매칭 확인 필요*\n" + "\n".join(lines))
    reviews = manual_reviews(session)
    if reviews:
        review_lines = [f"• {r['channel']}:{r['channel_order_id']} {r['reason']}" for r in reviews]
        sections.append("*취소/배송 수동 확인*\n" + "\n".join(review_lines))
    msg = "\n".join(s for s in sections if s)
    summary = None
    # 요약은 LLM 호출 한 번이고 공급자는 시간 초과를 재시도하지 않으므로, 그 호출의 상한을 예산 이하로 두면 전체가 예산 안에 든다.
    summary_timeout = min(settings.ops_llm_timeout_s, settings.ops_summary_budget_s)
    if llm is not None and msg and summary_timeout > 0:
        numbers = summary_numbers(
            unshipped,
            delayed,
            stock,
            register_failed=len(reg.gave_up),
            unknown_orders=len(matched.unknown_orders) if matched else 0,
            invoice_conflicts=len(matched.conflicts) if matched else 0,
        )
        summary = make_daily_summary(llm, numbers, summary_timeout)
    if summary:
        msg = f"{summary}\n\n{msg}"
    if msg:
        notifier.send(msg)
    logger.info("%s notified=%s", ALERT_DONE_MARK, bool(msg))
    drafts = DraftRunResult()
    if llm is not None:
        try:
            drafts = create_delay_drafts(
                session,
                llm,
                delayed,
                now,
                shop_name=settings.shop_name,
                timeout=settings.ops_llm_timeout_s,
                limit=settings.ops_max_drafts,
            )
        except Exception as e:  # 알림은 이미 나갔다. 여기서 실패해 작업 전체가 실패(→ 재실행 · 알림 중복)하지 않게 한다.
            session.rollback()
            logger.warning("안내 초안 만들기 · 저장 실패(%s) — 알림은 이미 보냈다", type(e).__name__)
            drafts = DraftRunResult(failed=True)
    return {
        "ingested": ingested,
        "invoices_matched": matched.matched if matched else 0,
        "invoice_matching": asdict(matched) if matched else None,
        "invoices_registered": reg.registered,
        "unshipped": len(unshipped),
        "delayed": len(delayed),
        "stockout_soon": sum(s.stockout_soon for s in stock),
        "overstock": sum(s.overstock for s in stock),
        "notified": bool(msg),
        "summary": bool(summary),
        "notice_drafts_created": drafts.created,
    }


def ops_provider() -> LLMProvider | None:
    """업무 자동화용 공급자. get_provider() 그대로 쓰되, 키가 없어 챗봇용 가짜 응답기가 오면 업무용 가짜 응답기로 바꾼다.
    LLM_PROVIDER 값이 잘못됐으면 None — 알림이 LLM 설정 때문에 멈추지 않게 요약 · 초안 없이 돈다(로그에 오류로 남긴다)."""
    try:
        provider = get_provider()
    except ValueError as e:
        logger.error("업무 자동화 LLM 끔 — %s", e)
        return None
    return OpsFakeProvider() if isinstance(provider, FakeProvider) else provider


def build_demo_runtime(settings: Settings):
    """데모 데이터로 구성한 실행 환경. 실제 채널 연동 시 이 함수만 바꾼다."""
    from app.demo import demo_adapters, demo_tracking, seed_products

    engine = make_engine(settings.database_url)
    Base.metadata.create_all(engine)
    session = make_session_factory(engine)()
    seed_products(session)
    notifier = SlackNotifier(settings.slack_webhook_url) if settings.slack_webhook_url else ConsoleNotifier()
    return session, demo_adapters(), demo_tracking(), notifier


def current_time() -> datetime:
    """주문 시각은 한국 시간(naive)으로 저장하므로 비교 기준도 한국 시간으로 맞춘다.
    Lambda 기본 시간대는 UTC라서 datetime.now()를 그대로 쓰면 9시간 어긋난다.
    DEMO_NOW가 있으면 그 시각을 쓴다(샘플 데이터가 고정 날짜라서)."""
    demo_now = os.getenv("DEMO_NOW")
    if demo_now:
        return datetime.fromisoformat(demo_now)
    return datetime.now(ZoneInfo("Asia/Seoul")).replace(tzinfo=None)


def slack_webhook_from_ssm(name: str, client=None) -> str:
    """SSM Parameter Store SecureString 에서 Slack 웹훅 URL 을 읽는다. 값은 로그에 남기지 않는다.
    CloudFormation 은 Lambda 환경변수에 SecureString 을 넣을 수 없어(ssm-secure 미지원) 실행 때 읽는다."""
    if client is None:
        import boto3  # Lambda 실행 환경에 들어 있다. 로컬 · 시험은 client 를 넘긴다

        client = boto3.client("ssm")
    return client.get_parameter(Name=name, WithDecryption=True)["Parameter"]["Value"]


class DailyJobError(RuntimeError):
    """Lambda 밖으로 내는 실패. 메시지에는 원래 예외의 종류만 — 원래 메시지(URL 등 비밀값이 섞일 수 있음)는 넣지 않는다."""


def lambda_handler(event, context, ssm_client=None):  # AWS Lambda 진입점 (EventBridge 스케줄)
    logging.getLogger().setLevel(logging.INFO)  # Lambda 기본은 WARNING — 완료 표시(INFO)가 로그에 남게 한다
    # httpx · httpcore 는 요청마다 전체 URL 을 INFO 로 남긴다 → Slack 웹훅 URL(비밀값)이 로그에 남지 않게 WARNING 으로 고정
    for name in SECRET_URL_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
    # 공통 대책: 루트 로거 핸들러에서 웹훅 URL 모양을 가린다(메시지 · traceback 모두)
    install_secret_redaction()
    try:
        return _run_lambda(ssm_client)
    except Exception as e:
        # 처리되지 않은 예외는 Lambda 런타임이 로깅 필터를 거치지 않고 그대로 남긴다.
        # 그래서 여기서 traceback 을 (필터를 거치는) 로그로 남기고, 원래 메시지 없는 예외로 바꿔 낸다.
        logger.exception("매일 알림 작업 실패(%s)", type(e).__name__)
        raise DailyJobError(f"매일 알림 작업 실패({type(e).__name__}) — 자세한 내용은 위 로그") from None


def _run_lambda(ssm_client) -> dict:
    settings = get_settings()
    param = os.getenv("SLACK_WEBHOOK_PARAM")
    if param:  # 읽지 못하면 예외로 실패시킨다(완료 표시가 없으니 실패 알람이 울린다)
        settings = replace(settings, slack_webhook_url=slack_webhook_from_ssm(param, ssm_client))
    session, adapters, tracking, notifier = build_demo_runtime(settings)
    from app.demo import SAMPLE

    try:
        return run_daily(
            session,
            adapters,
            tracking,
            notifier,
            settings,
            current_time(),
            invoice_rows=read_invoices_csv(SAMPLE / "invoices.csv"),
            llm=ops_provider(),
        )
    finally:
        session.close()


if __name__ == "__main__":
    print(lambda_handler({}, None))
