# commerce-ops-automation

**여러 판매채널 주문을 한곳에 모으고, 송장을 붙이고, 안 나간 주문·멈춘 배송·떨어져 가는 재고를 매일 아침 Slack으로 알려 주는 업무 자동화 데모입니다.**

<!-- TODO: 실행 GIF (Slack 알림 화면 + Claude에게 "오늘 미출고 몇 건?" 묻는 장면) -->

## 하는 일

```
주문 수집 ──→ 송장 매칭 ──→ 채널에 송장 등록 ──→ 배송 상태 확인
(스마트스토어·쿠팡·엑셀)                              │
                                                       ▼
                           매일 아침 Slack 알림: 미출고 · 배송 지연 · 품절 임박 · 과재고 · 발주 추천
```

샘플 데이터로 하루치 작업을 돌리면 이런 알림이 나옵니다 (실제 출력 · API 키 없이 데모 모드):

```
데모 모드 — 실제 AI 아님(API 키 미연결)
오늘 확인할 항목은 미출고 3건(가장 오래된 건 26일), 배송 지연 2건(최장 4일째 변화 없음), 송장 확인이 필요한 건, 품절 임박 1개 SKU, 과재고 1개 SKU입니다. 미출고 · 배송 지연 건부터 먼저 확인해 주세요.

*미출고 3건*
• smartstore 2026000005 — 주문 후 26일
• smartstore 2026000017 — 주문 후 18일
• smartstore 2026000040 — 주문 후 6일
*배송 지연 2건*
• smartstore 2026000031 롯데택배 244049912883 — '집하' 4일째
• smartstore 2026000034 한진택배 900593162298 — '집하' 4일째
*품절 임박 1개 SKU*
• SOFA-3S 3인 소파 — 재고 4, 입고예정 0, 추천 발주 6
*과재고 1개 SKU*
• MIRROR-L 전신 거울 — 재고 80, 최근 판매 없음
*송장 매칭 확인 필요*
• 주문 없음: smartstore:2026999999
```

## 현재 상태

| 항목 | 상태 |
|---|---|
| 주문 수집 (채널 어댑터 · 엑셀 업로드) | 완료 · **판매채널은 mock** (실제 API 스키마 아님) |
| 송장 매칭 · 채널 송장 등록 (재시도) | 완료 · 등록 대상은 mock |
| 미출고 · 배송 지연 판정 | 완료 · 배송조회는 mock (실제 API 연결 예정) |
| 품절 임박 · 과재고 · 발주 추천 | 완료 |
| Slack 알림 | 완료 (웹훅 URL 없으면 콘솔 출력) |
| MCP 서버 (읽기 전용 4개 도구) | 완료 |
| 알림 맨 위 한 단락 요약 · 배송 지연 안내 초안 (LLM) | 완료 · 키 없으면 데모 모드 · **초안은 저장만, 발송 기능 없음** |
| MySQL · Alembic · GitHub Actions CI | 완료 |
| AWS 배포 · 스케줄 실행 (Lambda + EventBridge Scheduler) · Railway 웹 서버 | 설정 · 절차 준비 완료 · **실제 배포 전** ([배포 절차](docs/deploy.md)) |
| Google Sheets 입출력 | 예정 |

샘플 데이터의 이름·주문·상품은 모두 `scripts/make_sample_data.py` 가 만든 가짜 데이터입니다.

---

## 개발자용

### 구성

[docs/architecture.md](docs/architecture.md) 에 구성도와 판정 규칙 표가 있습니다.

```
app/
  channels/   판매채널 어댑터 (base · smartstore_mock · coupang_mock · excel)
  services/   orders(수집) · invoices(송장) · alerts(미출고·지연) · inventory(재고·발주) · report(알림 문장)
  tracking/   배송조회 인터페이스와 mock
  notify/     Slack 웹훅 · 콘솔
  jobs.py     매일 실행 작업 (Lambda 진입점 포함)
  api.py      FastAPI
mcp_server/   MCP 서버
migrations/   Alembic
tests/        pytest
```

### 어댑터 구조

채널마다 인증·응답 형식이 다르기 때문에 차이는 어댑터 안에 가두고, 나머지 코드는 공통 주문 형식(`CommonOrder`)만 다룹니다.

```python
class ChannelAdapter(ABC):
    name: str

    def fetch_orders(self, since: datetime) -> list[CommonOrder]: ...
    def register_invoice(self, channel_order_id: str, carrier: str, tracking_no: str) -> None: ...
```

- 같은 주문을 여러 번 수집해도 `(channel, channel_order_id)` 기준으로 한 번만 저장
- 이미 다른 송장이 붙은 주문은 덮어쓰지 않고 충돌로 알림
- 송장 등록 실패는 재시도 가능 여부를 나눠 3회까지 재시도, 이후 사람에게 넘김

새 채널 추가 절차는 [.claude/skills/add-channel-adapter](.claude/skills/add-channel-adapter/SKILL.md) 에 있습니다.

### 실행

```bash
python -m venv .venv && . .venv/bin/activate
pip install ".[dev]"

# 샘플 데이터로 하루치 작업 (SQLite, 콘솔 출력)
DEMO_NOW=2026-12-14T09:00:00 python -m app.jobs

# API
DEMO_NOW=2026-12-14T09:00:00 uvicorn app.api:app --reload   # http://127.0.0.1:8000/docs
```

MySQL로 실행:

```bash
cp .env.example .env        # MYSQL_PASSWORD, MYSQL_ROOT_PASSWORD 입력
docker compose up -d        # MySQL 8.4 + API (시작 시 alembic upgrade head)
```

Slack으로 받으려면 `.env` 에 `SLACK_WEBHOOK_URL` 을 넣습니다.

### MCP 서버

Claude Desktop · Claude Code에서 운영 데이터를 묻는 데 쓰는 **읽기 전용** 도구 4개입니다.

| 도구 | 내용 |
|---|---|
| `unshipped_orders` | 미출고 주문 조회 |
| `delayed_shipments` | 배송 지연 목록 |
| `low_stock_products` | 품절 임박 상품 |
| `reorder_suggestions` | 발주 추천 (계산만, 발주하지 않음) |

`.mcp.json.example` 을 `.mcp.json` 으로 복사해서 씁니다. 접속 정보는 환경변수 참조만 들어 있습니다.

### 테스트

```bash
pytest -q                               # 25개
ruff check . && ruff format --check .
```

CI(GitHub Actions)는 lint, SQLite 테스트, MySQL 8.4 서비스에서 마이그레이션 적용·검사·하루치 작업·롤백을 돌립니다.

### 챗봇 평가(eval)

[evals/questions.yaml](evals/questions.yaml) 의 질문 30개(단순 조회 15 · 두 도구 조합 8 · 답할 수 없는 질문 4 · 인젝션 3)를
샘플 데이터 · 기준 시각 2026-12-14 09:00 에서 돌려, 고른 도구와 답 속 숫자 · 글자를 기대값과 비교합니다.

```bash
python scripts/eval.py          # eval 전용 가짜 응답기(네트워크 없음). CI 가 매번 돌리고 30/30 이 아니면 실패
python scripts/eval.py --live   # 실제 API. LLM_PROVIDER=anthropic 과 ANTHROPIC_API_KEY 가 둘 다 있어야 하고,
                                # 예상 토큰 · 비용을 먼저 보여 준 뒤 y 를 입력해야 시작합니다
```

| 날짜 | 응답기 · 모델 | 결과 | 평균 지연 | 평균 토큰 |
|---|---|---|---|---|
| 2026-12-14 | eval 가짜 응답기 `eval-fake-v1` | 회귀 검사 통과 30/30 | 해당 없음 | 해당 없음 |
| — | Anthropic `claude-sonnet-5-5` (`--live`) | 아직 안 돌림 (사람이 로컬에서 실행 예정) | — | — |

가짜 응답기는 키워드로 도구를 고르고 도구 결과의 숫자로 답을 쓰는 결정적 대본이라, 이 결과는 모델 품질이 아니라
루프 · 도구 · DB · 채점이 깨지지 않았는지 보는 회귀 검사입니다. 정확도(도구 선택 · 답)는 `--live` 결과에만 씁니다.
원시 응답과 키는 저장하지 않고, 결과 표만 이 README 에 옮깁니다.

### 업무 자동화(알림 요약 · 배송 지연 안내 초안)

매일 작업(`python -m app.jobs`)이 공급자(`get_provider()`, T-002)로 두 가지를 더합니다.

- **알림 맨 위 요약**: 이미 계산된 건수 · 일수만 보내고, 답에 나온 숫자가 모두 그 안에 있을 때만 붙입니다.
  입력에 없는 숫자가 하나라도 있으면 요약을 빼고 원래 알림만 보냅니다.
- **배송 지연 안내 초안**: 지연 건마다 정해진 형식(고객 이름 없이 "고객님")으로 만들어 `notice_drafts` 테이블에
  `PENDING_APPROVAL`(승인 대기)로 저장합니다. 주문당 하나이고 다시 돌려도 덮어쓰지 않습니다.
  **고객에게 보내는 코드는 없습니다** — 사람이 승인하는 단계를 만든 뒤에 따로 추가합니다.
  연락처(전화 · 이메일 · URL) 모양이나 고객 이름이 들어간 초안은 저장하지 않습니다.
- LLM 에 보내는 값은 `redact()`(T-003)를 거칩니다. 고객 이름 · 전화 · 주소는 처음부터 보내지 않습니다.
- API 오류 · 시간 초과 · 거절이면 요약 · 초안 없이 원래 알림을 그대로 보냅니다.
- 키가 없으면 업무용 가짜 응답기로 돌고, 요약 · 초안 맨 앞에 `데모 모드 — 실제 AI 아님(API 키 미연결)` 을 붙입니다.

| 환경변수 | 기본값 | 뜻 |
|---|---|---|
| `SHOP_NAME` | `데모상점` | 초안의 쇼핑몰 이름 |
| `OPS_LLM_TIMEOUT_S` | `20` | LLM 호출 한 번의 시간 상한(초) |
| `OPS_MAX_DRAFTS` | `20` | 한 번 실행에 만들 초안 수 상한 |
| `OPS_SUMMARY_BUDGET_S` | `30` | 요약 만들기 전체 예산(초). 알림은 요약 → 발송 → 초안 순서라 초안은 알림을 늦추지 않는다 |

### 배포(Railway 웹 서버 · AWS 매일 알림 작업)

```
Railway : Dockerfile → API · /ask (데모 모드, 시작할 때 SQLite 를 샘플로 다시 만듦)
AWS 서울: EventBridge Scheduler(매일 09:00 KST) → Lambda(샘플 · 데모 모드) → Slack
          완료 표시가 26시간 연속 없으면 CloudWatch 알람 → SNS 메일 · 웹훅은 SSM SecureString
GitHub  : 수동 배포 워크플로(OIDC 역할, 장기 키 없음)
```

- 한 달 예상 비용: AWS 는 무료 사용량 안이라 약 $0(배포 파일 S3 몇 센트 이하), Railway 는 기존 유료 계정 사용량에 더해짐.
- 삭제: `aws cloudformation delete-stack --stack-name commerce-ops-daily` → **지워진 것을 확인한 뒤** SSM 파라미터 · 배포 버킷 비우기 → `commerce-ops-bootstrap` 스택 삭제, Railway 서비스 삭제(실패 처리는 절차 문서).
- 절차 · 명령 전체: [docs/deploy.md](docs/deploy.md)

### AI 작업 방식

이 저장소는 Claude Code로 만들었고, AI가 지킬 규칙과 반복 작업 절차를 저장소에 같이 둡니다.

- [CLAUDE.md](CLAUDE.md): 비밀정보·실제 데이터 금지, DB 변경 전 백업, 테스트 범위, 커밋 규칙
- [.claude/skills/](.claude/skills/): 새 판매채널 어댑터 추가, 주문 데이터 검증
- [docs/ai-review-log.md](docs/ai-review-log.md): AI가 만든 코드에서 찾아 고친 문제 기록
- [.claude/settings.json](.claude/settings.json): 훅(비밀 파일 출력 막기 · 파일을 바꾼 세션은 `검증:` 줄 없이 끝내지 못함)과 허용·금지 명령
- [scripts/check.sh](scripts/check.sh): ruff · pytest · gitleaks 를 한 번에 돌리고 마지막 줄 `CHECK_PASS` / `CHECK_FAIL <단계>` (처음 준비는 [scripts/setup-dev.sh](scripts/setup-dev.sh))
- [.github/pull_request_template.md](.github/pull_request_template.md): AI가 만든 범위 · 사람이 확인한 것 · 사람이 고친 것 · check 마지막 줄
- [docs/tasks/](docs/tasks/): 작업 지시 파일(T-NNN) — 지시는 앱, 구현은 Claude Code, 검토 · 병합은 사람
- 작업 파일 흐름: 앱이 계획(작업 파일) → Code가 구현하고 작업 파일의 상태 · AI 보고 칸 갱신 → reviewer 리뷰 → 사람이 병합. 병합은 사람 승인(설정 ask). push · Draft PR 만들기 · Ready 는 ask 목록에서 뺐다(allow 도 아니라 실제로 묻는지는 권한 모드에 따름). Ready 는 reviewer 판정이 "문제 없음"일 때만. main 직접 push · force push 는 설정 deny와 [pre-push](.githooks/pre-push)가 막는다. `git push --no-verify ...` 도 설정 deny 가 막지만 다른 모양(예: `git push -u origin main --no-verify`)은 못 막으므로, 저장소 공개 뒤 GitHub main 가지 보호는 사람이 켠다, 커밋 전 gitleaks · 이름 검사([pre-commit](.githooks/pre-commit)), 자동 창 띄우기는 [relay](docs/tasks/README.md#자동-실행relay-맥-전용)
- PR 흐름: Draft PR → [reviewer 에이전트](.claude/agents/reviewer.md)(읽기 전용, [전용 훅](.claude/hooks/reviewer_bash_guard.py)으로 Bash 허용 목록만)가 리뷰 코멘트 → 고칠 것 반영 → Ready → 사람이 확인 · 병합
