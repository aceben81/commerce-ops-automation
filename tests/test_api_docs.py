"""/docs(OpenAPI) 문서에 설명 · 태그 · 응답 스키마 · 예시 · 오류 응답이 있는지, 응답 JSON 모양은 그대로인지."""

import importlib

import pytest
from fastapi.testclient import TestClient

from tests.test_api_mcp import demo_db  # noqa: F401 — 데모 데이터가 들어간 DB fixture

ENDPOINTS = {
    ("get", "/health"): ("상태", "HealthOut"),
    ("get", "/orders/unshipped"): ("주문", "UnshippedOrderOut"),
    ("get", "/shipments/delayed"): ("배송", "DelayedShipmentOut"),
    ("get", "/inventory/low-stock"): ("재고", "LowStockOut"),
    ("get", "/inventory/reorder"): ("재고", "ReorderOut"),
    ("post", "/orders/upload-xlsx"): ("주문", "UploadOut"),
    ("post", "/ask"): ("AI 질문", "AskOut"),
}


@pytest.fixture
def client(demo_db):  # noqa: F811
    import app.api

    return TestClient(importlib.reload(app.api).app)


@pytest.fixture
def spec(client):
    return client.get("/openapi.json").json()


def test_app_description_and_tags(spec):
    desc = spec["info"]["description"]
    for text in ["데모 모드", "API 키 없음", "DEMO_NOW", "GET /orders/unshipped", "GET /shipments/delayed", "POST /ask"]:
        assert text in desc
    assert [t["name"] for t in spec["tags"]] == ["상태", "주문", "배송", "재고", "AI 질문"]
    assert all(t["description"] for t in spec["tags"])


def test_every_endpoint_has_summary_tag_and_response_schema(spec):
    for (method, path), (tag, model) in ENDPOINTS.items():
        op = spec["paths"][path][method]
        assert op["summary"], path
        assert op["tags"] == [tag], path
        schema = op["responses"]["200"]["content"]["application/json"]["schema"]
        ref = schema.get("$ref") or schema["items"]["$ref"]
        assert ref.endswith("/" + model), path
        fields = spec["components"]["schemas"][model]["properties"]
        assert all(f.get("description") for f in fields.values()), model


def test_thresholds_come_from_settings(spec):
    from app.config import get_settings

    s = get_settings()
    assert f"{s.unshipped_after_days}일 이상" in spec["paths"]["/orders/unshipped"]["get"]["description"]
    assert f"{s.stalled_after_days}일 이상" in spec["paths"]["/shipments/delayed"]["get"]["description"]
    assert f"{s.safety_days}일" in spec["paths"]["/inventory/low-stock"]["get"]["description"]
    assert "실제 발주는 하지 않습니다" in spec["paths"]["/inventory/reorder"]["get"]["description"]


def test_ask_examples_and_errors(spec):
    op = spec["paths"]["/ask"]["post"]
    examples = op["requestBody"]["content"]["application/json"]["examples"]
    assert 2 <= len(examples) <= 3
    assert {"question": "미출고 주문 몇 건이야?"} in [e["value"] for e in examples.values()]
    assert {"422", "502"} <= set(op["responses"])
    for word in ["mode", "tools_called", "usage"]:
        assert word in op["description"]


def test_upload_columns_and_errors(spec):
    op = spec["paths"]["/orders/upload-xlsx"]["post"]
    for col in ["채널", "주문번호", "주문일시", "수령인", "우편번호", "SKU", "수량"]:
        assert col in op["description"]
    assert {"400", "422"} <= set(op["responses"])


def test_response_shape_unchanged(client):
    """응답 모델을 붙여도 키 · 값 모양은 그대로다(README 예시 · 기존 테스트와 같음)."""
    assert client.get("/health").json() == {"ok": True}
    u = client.get("/orders/unshipped").json()[0]
    assert set(u) == {"channel", "channel_order_id", "ordered_at", "days_waiting"}
    assert len(u["ordered_at"]) == 19 and u["ordered_at"][10] == "T"  # naive ISO, 시간대 표시 없음
    assert set(client.get("/shipments/delayed").json()[0]) == {
        "channel",
        "channel_order_id",
        "carrier",
        "tracking_no",
        "last_status",
        "days_stalled",
        "delay_kind",
        "shipment_stage",
        "since",
    }
    assert set(client.get("/inventory/low-stock").json()[0]) == {
        "sku",
        "name",
        "stock",
        "incoming",
        "avg_daily_sales",
        "days_of_cover",
        "stockout_soon",
        "overstock",
        "reorder_qty",
    }
    assert set(client.get("/inventory/reorder").json()[0]) == {
        "sku",
        "name",
        "reorder_qty",
        "avg_daily_sales",
        "stock",
        "incoming",
    }
    r = client.post("/ask", json={"question": "미출고 주문 몇 건이야?"}).json()
    assert set(r) == {"answer", "mode", "tools_called", "usage", "latency_ms"}
    assert set(r["usage"]) == {"input_tokens", "output_tokens", "cache_read_input_tokens"}
    assert r["mode"] == "demo" and r["tools_called"] == ["unshipped_orders"]
    assert client.post("/ask", json={"question": ""}).status_code == 422


def test_response_values_unchanged_by_response_model(client):
    """응답 모델이 값을 바꾸지 않는다: API JSON == 조회 함수 결과를 응답 모델 없이 JSON 으로 바꾼 것."""
    from fastapi.encoders import jsonable_encoder

    import app.api as api
    from app import queries

    with api.SessionLocal() as s:
        now = api.current_time()
        for path, fn in [
            ("/orders/unshipped", queries.unshipped_orders),
            ("/shipments/delayed", queries.delayed_shipments),
            ("/inventory/low-stock", queries.low_stock),
            ("/inventory/reorder", queries.reorder_suggestions),
        ]:
            expected = jsonable_encoder(fn(s, api.settings, now))
            assert expected, path  # 빈 목록끼리 비교하면 아무것도 못 잡는다
            assert client.get(path).json() == expected, path
