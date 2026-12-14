"""매일 실행하는 작업. 로컬에서는 `python -m app.jobs`, AWS에서는 lambda_handler로 실행한다."""

import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app.channels.base import ChannelAdapter
from app.config import Settings, get_settings
from app.db import Base, make_engine, make_session_factory
from app.notify.base import ConsoleNotifier, Notifier
from app.notify.slack import SlackNotifier
from app.services.alerts import find_delayed, find_unshipped, refresh_tracking
from app.services.inventory import stock_report
from app.services.invoices import InvoiceRow, match_invoices, read_invoices_csv, register_pending_invoices
from app.services.orders import ingest_orders
from app.services.report import build_daily_message
from app.tracking.base import TrackingClient


def run_daily(
    session,
    adapters: dict[str, ChannelAdapter],
    tracking: TrackingClient,
    notifier: Notifier,
    settings: Settings,
    now: datetime,
    invoice_rows: list[InvoiceRow] | None = None,
) -> dict:
    since = now - timedelta(days=settings.sales_window_days)
    ingested = {name: ingest_orders(session, a.fetch_orders(since)).created for name, a in adapters.items()}
    matched = match_invoices(session, invoice_rows, now) if invoice_rows else None
    reg = register_pending_invoices(session, adapters)
    refresh_tracking(session, tracking)
    unshipped = find_unshipped(session, now, settings.unshipped_after_days)
    delayed = find_delayed(session, now, settings.stalled_after_days)
    stock = stock_report(session, now, settings.sales_window_days, settings.safety_days, settings.overstock_days)
    sections = [build_daily_message(unshipped, delayed, stock)]
    if reg.gave_up:
        sections.append(f"*송장 등록 실패(수동 확인 필요) {len(reg.gave_up)}건*\n" + "\n".join(f"• {x}" for x in reg.gave_up))
    if matched and (matched.unknown_orders or matched.conflicts):
        lines = [f"• 주문 없음: {x}" for x in matched.unknown_orders] + [f"• 송장 충돌: {x}" for x in matched.conflicts]
        sections.append("*송장 매칭 확인 필요*\n" + "\n".join(lines))
    msg = "\n".join(s for s in sections if s)
    if msg:
        notifier.send(msg)
    return {
        "ingested": ingested,
        "invoices_matched": matched.matched if matched else 0,
        "invoices_registered": reg.registered,
        "unshipped": len(unshipped),
        "delayed": len(delayed),
        "stockout_soon": sum(s.stockout_soon for s in stock),
        "overstock": sum(s.overstock for s in stock),
        "notified": bool(msg),
    }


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


def lambda_handler(event, context):  # AWS Lambda 진입점 (EventBridge 스케줄)
    settings = get_settings()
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
        )
    finally:
        session.close()


if __name__ == "__main__":
    print(lambda_handler({}, None))
