"""명시적으로 활성화한 새 SQLite 샘플 DB 전용 입고 데모. 외부 발송 없음."""

import argparse
from datetime import datetime, timedelta
from pathlib import Path

NOW = datetime(2026, 12, 14, 9)


def inbound_demo_rows():
    """격리 화면 시험용 추가 일정. 기본 샘플/평가에는 자동으로 넣지 않는다."""
    return [
        dict(
            sku="DESK-1200",
            reference="DEMO-IN-1",
            expected_date=(NOW - timedelta(days=2)).date(),
            quantity=20,
            received_quantity=5,
            canceled=False,
        ),
        dict(
            sku="DESK-1200",
            reference="DEMO-IN-2",
            expected_date=(NOW + timedelta(days=1)).date(),
            quantity=10,
            received_quantity=0,
            canceled=False,
        ),
        dict(sku="DESK-1200", reference="DEMO-IN-3", expected_date=NOW.date(), quantity=10, received_quantity=10, canceled=False),
        dict(
            sku="DESK-1200",
            reference="DEMO-IN-4",
            expected_date=(NOW - timedelta(days=1)).date(),
            quantity=10,
            received_quantity=0,
            canceled=True,
        ),
    ]


def create_demo(path: Path, enabled: bool):
    if not enabled:
        raise ValueError("--enable-inbound-demo is required")
    # Exclusive file creation refuses existing files, symlinks and databases before touching data.
    with path.open("xb"):
        pass
    url = "sqlite:///" + str(path.resolve())
    from app.config import Settings
    from app.demo import SAMPLE
    from app.jobs import build_demo_runtime, read_invoices_csv, run_daily
    from app.llm.ops_fake_provider import OpsFakeProvider
    from app.models import InboundSchedule

    settings = Settings(database_url=url, slack_webhook_url="")
    session, adapters, tracking, notifier = build_demo_runtime(settings)
    try:
        session.add_all([InboundSchedule(**row) for row in inbound_demo_rows()])
        session.commit()
        run_daily(
            session,
            adapters,
            tracking,
            notifier,
            settings,
            NOW,
            llm=OpsFakeProvider(),
            invoice_rows=read_invoices_csv(SAMPLE / "invoices.csv"),
        )
    finally:
        session.close()
    print("INBOUND_DEMO_READY")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--enable-inbound-demo", action="store_true")
    args = parser.parse_args()
    create_demo(args.db, args.enable_inbound_demo)


if __name__ == "__main__":
    main()
