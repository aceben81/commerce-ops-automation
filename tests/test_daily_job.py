from app.config import Settings
from app.demo import SAMPLE, demo_adapters, demo_tracking, seed_products
from app.jobs import run_daily
from app.notify.base import ConsoleNotifier
from app.services.invoices import read_invoices_csv
from tests.conftest import NOW


def test_demo_daily_run_end_to_end(session):
    seed_products(session)
    notifier = ConsoleNotifier()
    settings = Settings(database_url="unused", slack_webhook_url=None)
    rows = read_invoices_csv(SAMPLE / "invoices.csv")
    result = run_daily(session, demo_adapters(), demo_tracking(), notifier, settings, NOW, invoice_rows=rows)
    assert result["unshipped"] == 3
    assert result["delayed"] == 2
    assert result["stockout_soon"] == 1
    assert result["notified"] and "미출고 3건" in notifier.sent[0]
    assert "smartstore:2026999999" in notifier.sent[0]

    # 두 번째 실행: 새로 저장되는 주문·송장 없음(멱등)
    again = run_daily(session, demo_adapters(), demo_tracking(), notifier, settings, NOW, invoice_rows=rows)
    assert again["ingested"] == {"smartstore": 0, "coupang": 0}
    assert again["invoices_registered"] == 0
