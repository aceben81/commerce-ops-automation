"""API와 MCP 서버를 데모 데이터가 들어간 DB로 확인한다."""

import asyncio
import importlib
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from app.config import Settings
from app.db import Base, make_engine, make_session_factory
from app.demo import SAMPLE, demo_adapters, demo_tracking, seed_products
from app.jobs import run_daily
from app.notify.base import ConsoleNotifier
from app.services.invoices import read_invoices_csv
from tests.conftest import NOW


@pytest.fixture
def demo_db(tmp_path, monkeypatch):
    url = f"sqlite:///{tmp_path / 'demo.db'}"
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("DEMO_NOW", NOW.isoformat())
    engine = make_engine(url)
    Base.metadata.create_all(engine)
    with make_session_factory(engine)() as s:
        seed_products(s)
        run_daily(
            s,
            demo_adapters(),
            demo_tracking(),
            ConsoleNotifier(),
            Settings(database_url=url),
            NOW,
            invoice_rows=read_invoices_csv(SAMPLE / "invoices.csv"),
        )
    return url


def test_api_endpoints(demo_db):
    import app.api

    client = TestClient(importlib.reload(app.api).app)
    assert len(client.get("/orders/unshipped").json()) == 3
    assert len(client.get("/shipments/delayed").json()) == 2
    assert [p["sku"] for p in client.get("/inventory/low-stock").json()] == ["SOFA-3S"]
    assert any(r["sku"] == "SOFA-3S" for r in client.get("/inventory/reorder").json())


def test_api_xlsx_upload(demo_db):
    import app.api

    client = TestClient(importlib.reload(app.api).app)
    wb = Workbook()
    wb.active.append(["채널", "주문번호", "주문일시", "수령인", "우편번호", "SKU", "수량"])
    wb.active.append(["manual", "M-1", "2026-12-14T08:00:00", "김테스트", "12345", "DESK-1200", 1])
    buf = BytesIO()
    wb.save(buf)
    files = {"file": ("orders.xlsx", buf.getvalue())}
    assert client.post("/orders/upload-xlsx", files=files).json() == {"created": 1, "skipped_duplicates": 0}
    assert client.post("/orders/upload-xlsx", files=files).json() == {"created": 0, "skipped_duplicates": 1}
    assert client.post("/orders/upload-xlsx", files={"file": ("a.csv", b"x")}).status_code == 400


def test_mcp_tools(demo_db):
    import mcp_server.server as srv

    srv = importlib.reload(srv)

    async def call(name):
        return await srv.server.call_tool(name, {})

    names = [t.name for t in asyncio.run(srv.server.list_tools())]
    assert names == ["unshipped_orders", "delayed_shipments", "low_stock_products", "reorder_suggestions"]
    result = asyncio.run(call("unshipped_orders"))
    assert not result.is_error
    assert len(result.structured_content["result"]) == 3
