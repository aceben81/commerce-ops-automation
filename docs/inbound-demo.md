# 입고 일정 데모

이 경로는 새 SQLite 샘플 DB 전용입니다. 기존 파일·DB와 심볼릭 링크는 거부합니다. 실패 후에도 기존 파일을 덮어쓰지 않으므로 새 파일명을 사용하세요. 기본 샘플과 평가 데이터는 변경하지 않습니다. 현재고는 입고 완료량을 포함하며 실제 재고 변경·발주·외부 발송은 없습니다.

개발 의존성이 설치된 저장소에서 실행합니다. 아래 파일명은 아직 존재하지 않아야 합니다.

```sh
.venv/bin/python -m app.demo_inbound --enable-inbound-demo --db /tmp/commerce-inbound-demo.db
DATABASE_URL=sqlite:////tmp/commerce-inbound-demo.db DEMO_NOW=2026-12-14T09:00:00 LLM_PROVIDER=fake SLACK_WEBHOOK_URL='' .venv/bin/uvicorn app.api:app --host 127.0.0.1 --port 8000
```

`http://127.0.0.1:8000`에서 재고 탭을 선택합니다. 입고 지연 1건(책상 1200, 예정일 2026-12-12, 부분입고, 잔량 15개), 미래 입고 10개, 완료·취소 일정을 확인할 수 있습니다. 계획과 전체 일정은 정보 목록이며 실제 경고 카드에만 긴급 표시를 사용합니다. 소진일은 일 단위 추정이며 무판매와 날짜 표현 범위 초과를 구분합니다. 최초 생성 명령의 알림은 콘솔 출력만 사용하고 AI는 모의 공급자로 고정합니다. 서버 실행도 위 환경변수를 유지하세요.

Docker에서도 같은 모듈을 사용할 수 있습니다. 기본 이미지 시작 명령과 배포 설정은 변경하지 않습니다.

```sh
docker build -t commerce-inbound-demo .
docker run --rm -p 127.0.0.1:8000:8000 --entrypoint sh commerce-inbound-demo -c 'python -m app.demo_inbound --enable-inbound-demo --db /tmp/inbound.db && DATABASE_URL=sqlite:////tmp/inbound.db DEMO_NOW=2026-12-14T09:00:00 LLM_PROVIDER=fake SLACK_WEBHOOK_URL="" uvicorn app.api:app --host 0.0.0.0 --port 8000'
```

DB는 해당 컨테이너에만 생성되고 컨테이너 삭제 시 없어집니다. 호스트의 기존 DB를 마운트하지 마세요.
