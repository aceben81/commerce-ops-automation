---
name: validate-order-data
description: 엑셀·CSV·시트로 받은 주문/송장 데이터를 DB에 넣기 전에 검증할 때 사용
---

# 주문 데이터 검증

넣기 전에 아래를 확인하고, 문제가 있으면 **행 번호와 이유**를 사람에게 보여 준다. 임의로 고쳐서 넣지 않는다.

1. 필수 열: `채널, 주문번호, 주문일시, 수령인, 우편번호, SKU, 수량` (송장은 `채널, 주문번호, 택배사, 운송장번호`)
2. 형식
   - 우편번호: 숫자 5자리. 엑셀이 앞자리 0을 지운 4자리 숫자는 `zfill(5)` 로 복원 (`app/channels/excel.py`)
   - 주문일시: 날짜 셀 또는 ISO 문자열. "어제" 같은 값은 오류
   - 수량: 1 이상 정수
3. 중복: 같은 (채널, 주문번호)는 한 주문. 이미 DB에 있으면 건너뛰고 건수만 보고 (`ingest_orders` 가 처리)
4. 송장: 주문이 없는 송장, 이미 다른 송장이 붙은 주문은 `match_invoices` 결과의 `unknown_orders`, `conflicts` 로 보고
5. 개인정보: 검증 결과를 공유할 때 수령인 이름·주소는 빼고 채널·주문번호만 쓴다.

검증 실행 예:
```bash
python -c "from pathlib import Path; from app.channels.excel import read_orders_xlsx; print(len(read_orders_xlsx(Path('orders.xlsx'))))"
```
