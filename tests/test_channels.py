from datetime import datetime
from pathlib import Path

import pytest
from openpyxl import Workbook
from pydantic import ValidationError

from app.channels.excel import ExcelFormatError, read_orders_xlsx
from app.demo import SAMPLE, demo_adapters
from app.schemas import CommonOrder


def test_mock_adapters_return_common_orders():
    for name, adapter in demo_adapters().items():
        orders = adapter.fetch_orders(datetime(2000, 1, 1))
        assert orders, name
        assert all(isinstance(o, CommonOrder) and o.channel == name for o in orders)


def test_smartstore_timezone_offset_is_dropped_as_kst():
    o = demo_adapters()["smartstore"].fetch_orders(datetime(2000, 1, 1))[0]
    assert o.ordered_at.tzinfo is None


def test_fetch_orders_filters_by_since():
    adapter = demo_adapters()["coupang"]
    all_orders = adapter.fetch_orders(datetime(2000, 1, 1))
    recent = adapter.fetch_orders(datetime(2026, 12, 10))
    assert 0 < len(recent) < len(all_orders)


def _write_xlsx(path: Path, header, rows):
    wb = Workbook()
    ws = wb.active
    ws.append(header)
    for r in rows:
        ws.append(r)
    wb.save(path)


def test_excel_groups_rows_and_restores_leading_zero_zipcode(tmp_path):
    f = tmp_path / "orders.xlsx"
    header = ["채널", "주문번호", "주문일시", "수령인", "우편번호", "SKU", "수량"]
    _write_xlsx(
        f,
        header,
        [
            ["manual", "M-1", datetime(2026, 12, 13, 10), "김테스트", 1234, "DESK-1200", 1],  # 엑셀이 01234를 숫자로 바꾼 경우
            ["manual", "M-1", datetime(2026, 12, 13, 10), "김테스트", 1234, "CHAIR-01", 2],
            [None] * 7,
            ["manual", "M-2", "2026-12-13T11:00:00", "이테스트", "10881", "BED-Q", 1],
        ],
    )
    orders = read_orders_xlsx(f)
    assert [o.channel_order_id for o in orders] == ["M-1", "M-2"]
    assert orders[0].recipient_zipcode == "01234"
    assert [(i.sku, i.quantity) for i in orders[0].items] == [("DESK-1200", 1), ("CHAIR-01", 2)]


def test_excel_missing_column_is_reported(tmp_path):
    f = tmp_path / "bad.xlsx"
    _write_xlsx(f, ["채널", "주문번호"], [["manual", "M-1"]])
    with pytest.raises(ExcelFormatError, match="주문일시"):
        read_orders_xlsx(f)


def test_excel_bad_date_reports_line_number(tmp_path):
    f = tmp_path / "bad_date.xlsx"
    header = ["채널", "주문번호", "주문일시", "수령인", "우편번호", "SKU", "수량"]
    _write_xlsx(f, header, [["manual", "M-1", "어제", "김테스트", "12345", "DESK-1200", 1]])
    with pytest.raises(ExcelFormatError, match="2행"):
        read_orders_xlsx(f)


def test_common_order_rejects_bad_data():
    base = dict(
        channel="x",
        channel_order_id="1",
        ordered_at=datetime(2026, 1, 1),
        recipient_name="김테스트",
        recipient_zipcode="12345",
        items=[{"sku": "A", "quantity": 1}],
    )
    CommonOrder(**base)
    with pytest.raises(ValidationError):
        CommonOrder(**{**base, "recipient_zipcode": "1234"})
    with pytest.raises(ValidationError):
        CommonOrder(**{**base, "items": [{"sku": "A", "quantity": 0}]})
    with pytest.raises(ValidationError):
        CommonOrder(**{**base, "items": []})


def test_sample_data_has_no_real_looking_phone_or_email():
    import re

    for f in SAMPLE.iterdir():
        text = f.read_text(encoding="utf-8")
        assert not re.search(r"(?<!\d)01[016789]-?\d{3,4}-?\d{4}(?!\d)", text), f
        assert "@" not in text, f
