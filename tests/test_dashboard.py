"""Dashboard uses service predicates and never the configured paid provider."""

import importlib

import pytest
from fastapi.testclient import TestClient

from tests.test_api_mcp import demo_db  # noqa: F401


@pytest.fixture
def client(demo_db):  # noqa: F811
    import app.api

    return TestClient(importlib.reload(app.api).app)


def test_dashboard_assets_and_existing_api(client):
    assert client.get("/").status_code == 200
    assert "오늘의 운영" in client.get("/").text
    for path in ("dashboard.css", "dashboard.js"):
        assert client.get("/static/" + path).status_code == 200
    assert client.get("/docs").status_code == 200
    assert client.get("/health").json() == {"ok": True}


def test_counts_and_lists_share_service_rules(client):
    d = client.get("/dashboard/data").json()
    assert d["now"].endswith("+09:00")
    assert d["counts"] == {k: len(v) for k, v in d["groups"].items()}
    assert d["groups"]["unshipped"] == client.get("/orders/unshipped").json()
    delayed = client.get("/shipments/delayed").json()
    assert d["counts"]["pickup"] == sum(r["delay_kind"] == "AWAITING_PICKUP" for r in delayed)
    assert d["counts"]["delayed"] == sum(r["delay_kind"] == "IN_TRANSIT" for r in delayed)
    assert d["counts"]["low"] == len(client.get("/inventory/low-stock").json())
    assert d["counts"]["reorder"] == len(client.get("/inventory/reorder").json())
    for private in ("recipient_name", "recipient_zipcode", "tracking_no", "database_url"):
        assert private not in str(d)


def test_public_assistant_ignores_paid_provider(client, monkeypatch):
    import app.api as api

    class Paid:
        def __getattribute__(self, name):
            raise AssertionError("paid provider must not be touched")

    monkeypatch.setattr(api, "llm_provider", Paid())
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    r = client.post("/dashboard/ask", json={"question": "미출고 주문 몇 건이야?"})
    assert r.status_code == 200
    assert r.json()["mode"] == "demo"
    assert r.json()["tools_called"] == ["unshipped_orders"]
    assert r.json()["usage"]["input_tokens"] == 0
    assert client.post("/dashboard/ask", json={"question": ""}).status_code == 422


def test_empty_database_and_review_projection(client, tmp_path):
    import app.api as api
    from app.db import Base, make_engine, make_session_factory
    from app.models import Order
    from tests.conftest import NOW

    engine = make_engine(f"sqlite:///{tmp_path / 'empty.db'}")
    Base.metadata.create_all(engine)
    factory = make_session_factory(engine)

    def session():
        with factory() as s:
            yield s

    api.app.dependency_overrides[api.get_session] = session
    try:
        assert all(n == 0 for n in client.get("/dashboard/data").json()["counts"].values())
        with factory() as s:
            s.add(
                Order(
                    channel="mock",
                    channel_order_id="review",
                    ordered_at=NOW,
                    recipient_name="PRIVATE",
                    recipient_zipcode="12345",
                    review_reason="PRIVATE_REASON",
                )
            )
            s.commit()
        d = client.get("/dashboard/data").json()
        assert d["counts"]["reviews"] == 1 and d["counts"]["unshipped"] == 0
        assert "PRIVATE" not in str(d)
    finally:
        api.app.dependency_overrides.clear()


@pytest.mark.parametrize("stock", [-1, 0, 1])
def test_stock_boundary_disjoint_and_counts(client, monkeypatch, stock):
    import app.api as api
    from app.services.inventory import StockReport

    monkeypatch.setattr(
        api, "stock_report", lambda *args: [StockReport("SKU", "상품", stock, 0, 1.0, float(stock), True, False, 5)]
    )
    d = client.get("/dashboard/data").json()
    assert d["counts"]["stockout"] == int(stock <= 0)
    assert d["counts"]["low"] == int(stock > 0)
    assert not ({r["sku"] for r in d["groups"]["stockout"]} & {r["sku"] for r in d["groups"]["low"]})
    assert d["counts"] == {k: len(v) for k, v in d["groups"].items()}
    assert d["groups"]["reorder"][0]["reorder_qty"] == 5


def test_clock_not_sample_provenance_and_thresholds(client, monkeypatch):
    from dataclasses import replace

    import app.api as api

    monkeypatch.setattr(api, "settings", replace(api.settings, unshipped_after_days=4, pickup_after_days=5, stalled_after_days=6))
    d = client.get("/dashboard/data").json()
    assert d["fixed_time"] is True
    assert d["data_mode"] == "샘플 출처 미확인"
    assert d["thresholds"] == {"unshipped": 4, "pickup": 5, "delayed": 6}
    for key in ("unshipped", "pickup", "delayed", "reviews"):
        days = [r.get("days_waiting", r.get("days_stalled")) for r in d["groups"][key]]
        assert days == sorted(days, reverse=True)


def test_read_only_planning_endpoints(client):
    assert client.get("/inventory/inbound").json() == []
    assert client.get("/inventory/inbound?delayed_only=true").json() == []
    rows = client.get("/inventory/planning").json()
    assert rows and all(not row["schedule_known"] for row in rows)
    assert client.post("/inventory/inbound", json={}).status_code == 405


def test_inbound_snapshot_units_and_states(client):
    import app.api as api
    from app.models import InboundSchedule
    from app.services.inventory import inbound_rows
    from scripts.make_sample_data import inbound_demo_rows

    with api.SessionLocal() as session:
        session.add_all([InboundSchedule(**row) for row in inbound_demo_rows()])
        session.commit()
        expected = inbound_rows(session, api.current_time(), True)
    data = client.get("/dashboard/data").json()
    assert data["groups"]["inbound"] == expected
    assert data["counts"]["inbound"] == 1
    assert len({r["state"] for r in data["groups"]["schedules"]}) == 4
    plan = next(r for r in data["groups"]["planning"] if r["sku"] == "DESK-1200")
    assert plan["incoming"] == 25 and plan["deductible_incoming"] == 10
    assert plan["overdue_incoming"] == 15


def test_large_stock_mixed_api_and_daily_batch(client):
    import app.api as api
    from app.demo import demo_tracking
    from app.jobs import run_daily
    from app.models import Order, OrderItem, Product
    from app.notify.base import ConsoleNotifier

    with api.SessionLocal() as s:
        now = api.current_time()
        s.add(Product(sku="RARE", name="가상 대량 상품", stock=1000000, incoming=0, lead_time_days=30, order_unit=10))
        s.add(
            Order(
                channel="mock",
                channel_order_id="rare-sale",
                ordered_at=now,
                status="NEW",
                recipient_name="가상",
                recipient_zipcode="00000",
                items=[OrderItem(sku="RARE", quantity=1)],
            )
        )
        s.commit()
        result = run_daily(s, {}, demo_tracking(), ConsoleNotifier(), api.settings, now)
        assert result["overstock"] >= 1
    for path in ["/inventory/planning", "/dashboard/data", "/inventory/low-stock", "/inventory/reorder"]:
        assert client.get(path).status_code == 200
    rows = client.get("/inventory/planning").json()
    rare = next(r for r in rows if r["sku"] == "RARE")
    assert rare["depletion_reason"] == "OUT_OF_RANGE" and rare["depletion_at"] is None and rare["reorder_qty"] == 0
    assert any(r["depletion_reason"] == "NO_SALES" for r in rows)
