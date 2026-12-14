"""엑셀(.xlsx) 주문 입력. API가 없는 채널이나 수기 주문을 엑셀로 받는 경우.

한 행 = 상품 1개. 같은 주문번호 행은 한 주문으로 묶는다.
필수 열: 채널, 주문번호, 주문일시, 수령인, 우편번호, SKU, 수량
"""

from collections import OrderedDict
from datetime import datetime
from pathlib import Path

from openpyxl import load_workbook

from app.schemas import CommonItem, CommonOrder

REQUIRED = ["채널", "주문번호", "주문일시", "수령인", "우편번호", "SKU", "수량"]


class ExcelFormatError(ValueError):
    pass


def read_orders_xlsx(path: Path) -> list[CommonOrder]:
    ws = load_workbook(path, read_only=True, data_only=True).active
    rows = ws.iter_rows(values_only=True)
    header = [str(h).strip() if h is not None else "" for h in next(rows)]
    missing = [c for c in REQUIRED if c not in header]
    if missing:
        raise ExcelFormatError(f"필수 열 없음: {', '.join(missing)}")
    idx = {c: header.index(c) for c in REQUIRED}

    grouped: OrderedDict[tuple[str, str], dict] = OrderedDict()
    for line_no, row in enumerate(rows, start=2):
        if all(v is None for v in row):
            continue

        def get(col: str, row=row):
            return row[idx[col]]

        ordered_at = get("주문일시")
        if not isinstance(ordered_at, datetime):
            try:
                ordered_at = datetime.fromisoformat(str(ordered_at))
            except ValueError as e:
                raise ExcelFormatError(f"{line_no}행: 주문일시 형식 오류 ({ordered_at!r})") from e
        key = (str(get("채널")), str(get("주문번호")))
        g = grouped.setdefault(
            key,
            {
                "channel": key[0],
                "channel_order_id": key[1],
                "ordered_at": ordered_at,
                "recipient_name": str(get("수령인")),
                "recipient_zipcode": str(get("우편번호")).zfill(5),
                "items": [],
            },
        )
        g["items"].append(CommonItem(sku=str(get("SKU")), quantity=int(get("수량"))))
    return [CommonOrder(**g) for g in grouped.values()]
