"""sample_data/ 의 가짜 데이터를 만든다. 기준 시각 2026-12-14 09:00(KST), 시드 고정이라 다시 돌려도 같은 결과.

시나리오(기준 시각 기준):
- 2~28일 전 주문은 대부분 송장 등록·배송완료
- 송장 없는 주문 3건 → 미출고 알림 대상
- '집하' 이후 4일째 변화 없는 송장 2건 → 지연 알림 대상
- 조회 결과가 없는 송장 1건: 송장 매칭 시각 기준으로 판단하므로 첫 실행에서는 알림 대상이 아님
- 송장 목록에 없는 주문번호 1건 → 매칭 실패 알림
- SOFA-3S 품절 임박, MIRROR-L 과재고(최근 판매 없음)
"""

import csv
import json
import random
from datetime import datetime, timedelta
from pathlib import Path

from app.demo_inbound import inbound_demo_rows  # noqa: F401

OUT = Path(__file__).resolve().parent.parent / "sample_data"
NOW = datetime(2026, 12, 14, 9, 0)
rng = random.Random(42)

PRODUCTS = [
    {"sku": "DESK-1200", "name": "책상 1200", "stock": 60, "incoming": 0, "lead_time_days": 14, "order_unit": 10},
    {"sku": "CHAIR-01", "name": "의자 기본형", "stock": 60, "incoming": 0, "lead_time_days": 10, "order_unit": 20},
    {"sku": "SHELF-5", "name": "5단 선반", "stock": 20, "incoming": 30, "lead_time_days": 21, "order_unit": 5},
    {"sku": "SOFA-3S", "name": "3인 소파", "stock": 4, "incoming": 0, "lead_time_days": 30, "order_unit": 2},
    {"sku": "BED-Q", "name": "퀸 침대 프레임", "stock": 25, "incoming": 0, "lead_time_days": 20, "order_unit": 5},
    {"sku": "MIRROR-L", "name": "전신 거울", "stock": 80, "incoming": 0, "lead_time_days": 14, "order_unit": 10},
]
WEIGHTS = {"DESK-1200": 4, "CHAIR-01": 6, "SHELF-5": 3, "SOFA-3S": 2, "BED-Q": 1, "MIRROR-L": 0}
SURNAMES = "김이박최정강조윤장임"
CARRIERS = ["CJ대한통운", "한진택배", "롯데택배"]


def fake_name(i: int) -> str:
    return f"{SURNAMES[i % len(SURNAMES)]}테스트{i:02d}"


def pick_sku() -> str:
    skus = [s for s, w in WEIGHTS.items() for _ in range(w)]
    return rng.choice(skus)


def main() -> None:
    OUT.mkdir(exist_ok=True)
    smart, coupang, invoices, tracking = [], [], [], {}
    seq = 0
    for day in range(27, -1, -1):
        for _ in range(rng.randint(1, 3)):
            seq += 1
            at = NOW - timedelta(days=day, hours=rng.randint(1, 20))
            zipcode = f"{rng.randint(1000, 63999):05d}"
            if seq % 3:
                oid = f"2026{seq:06d}"
                smart.append(
                    {
                        "productOrderId": oid,
                        "order": {"orderDate": at.strftime("%Y-%m-%dT%H:%M:%S") + "+09:00"},
                        "productOrder": {
                            "sellerProductCode": pick_sku(),
                            "quantity": rng.randint(1, 2),
                            "shippingAddress": {"name": fake_name(seq), "zipCode": zipcode},
                        },
                    }
                )
                channel = "smartstore"
            else:
                oid = f"9{seq:08d}"
                items = [{"externalVendorSkuCode": pick_sku(), "shippingCount": 1} for _ in range(rng.randint(1, 2))]
                coupang.append(
                    {
                        "orderId": oid,
                        "orderedAt": at.strftime("%Y-%m-%dT%H:%M:%S"),
                        "receiver": {"name": fake_name(seq), "postCode": zipcode},
                        "orderItems": items,
                    }
                )
                channel = "coupang"
            age = (NOW - at).days
            if age < 2:
                continue  # 아직 출고 기한 전
            if seq in (5, 17, 40):
                continue  # 미출고 시나리오
            tno = f"{rng.randint(10**11, 10**12 - 1)}"
            shipped_at = at + timedelta(days=1)
            invoices.append({"채널": channel, "주문번호": oid, "택배사": rng.choice(CARRIERS), "운송장번호": tno})
            if seq in (31, 34):  # 집하 후 멈춤
                tracking[tno] = {"status": "집하", "changed_at": (NOW - timedelta(days=4)).isoformat(), "delivered": False}
            elif seq == 37:  # 조회 결과 없음
                pass
            elif age >= 3:
                tracking[tno] = {
                    "status": "배송완료",
                    "changed_at": (shipped_at + timedelta(days=1)).isoformat(),
                    "delivered": True,
                }
            else:
                tracking[tno] = {"status": "배송출발", "changed_at": (NOW - timedelta(hours=5)).isoformat(), "delivered": False}
    invoices.append({"채널": "smartstore", "주문번호": "2026999999", "택배사": "CJ대한통운", "운송장번호": "999900001111"})

    (OUT / "smartstore_orders.json").write_text(
        json.dumps({"data": {"contents": smart}}, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    (OUT / "coupang_orders.json").write_text(json.dumps({"data": coupang}, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT / "tracking.json").write_text(json.dumps(tracking, ensure_ascii=False, indent=1), encoding="utf-8")
    (OUT / "products.json").write_text(json.dumps(PRODUCTS, ensure_ascii=False, indent=1), encoding="utf-8")
    with (OUT / "invoices.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["채널", "주문번호", "택배사", "운송장번호"])
        w.writeheader()
        w.writerows(invoices)
    print(f"smartstore={len(smart)} coupang={len(coupang)} invoices={len(invoices)} tracking={len(tracking)}")


if __name__ == "__main__":
    main()
