# T-007 배포 — Railway 웹 서버 + AWS 매일 알림 작업

- 받는 곳: Claude Code(코드 · 설정) · 사람(AWS 계정 작업)
- 상태: 구현 완료 · Draft PR — AI 리뷰 중. 실제 AWS · Railway 리소스는 사람이 나중에 만든다(AWS 계정 복구 중)
- 가지: feature/T-007-aws-deploy → PR
- 만든 곳: Claude 앱(기획) · 2026-12-14 — HANDOFF 3번 기능 5, plan.md에 없던 항목

## 결정(사람, 2026-12-14)
- AWS 배포는 T-007로 T-005와 T-006 사이에 넣는다.
- 공고 요건 표기("AWS 서버 구축·운영"이 필수인지)는 공고 원문으로 다시 확인한다.
- 웹 서버(API · `/ask`, 데모 모드)는 **Railway**. DB는 **SQLite**, 시작할 때 샘플 데이터로 다시 만든다(Railway MySQL 쓰지 않음).
- AWS 예산 알람은 두지 않는다(비용이 거의 없을 것으로 봄). 대신 README에 예상 비용과 삭제 방법을 적는다.
- **개인 AWS 계정 있음**(2026-12-14 확인). 회사 계정은 쓰지 않는다. AWS에는 매일 알림 작업만(Lambda + EventBridge Scheduler) 실제 배포한다.
- 알람은 작업 실패 알람 1개만.
- 저장소에는 실제 Slack 웹훅 · API 키 · AWS 키를 넣지 않는다. Lambda · Railway의 값은 각 서비스의 비밀값 설정으로만 넣는다.
- PR은 T-009 흐름대로: Draft PR → reviewer 에이전트 코멘트 → (수정) → Ready → 사람 병합.
- 참고: T-005에서 매일 작업은 알림을 먼저 보내고 그 뒤에 안내 초안을 만든다 → Lambda 제한 시간 · 실패 알람은 "알림 전송"까지 성공했는지를 기준으로 본다.
- AWS는 **매일 알림 작업만** Lambda + EventBridge Scheduler(무료 사용량 범위 목표).
- 리전은 ap-northeast-2(서울).
- 채용 절차가 끝날 때까지 켜 두고, 그 뒤 삭제한다. README에 삭제 방법을 적는다.
- (계획 승인 때) 작업 실패 알람은 SNS 메일로 받는다. 메일 주소는 배포할 때만 입력한다(저장소에 넣지 않음).
- (계획 승인 때) Lambda 의 LLM 은 데모 모드(키 없음).
- (계획 승인 때) Railway 는 이미 쓰는 유료 계정에 서비스로 추가한다(잠듦 없음). 자동 배포는 main 브랜치에만 켠다.
- (PR 7 3차 리뷰 뒤, 사람 지시) exc_info 는 바꾸지 않고 Text 로그 형식에서만 가리는 범위로 받아들임

## 먼저 찾은 것(앱)
- `app/jobs.py`에 `lambda_handler`가 있다. 시간은 `Asia/Seoul` 기준(`current_time()`), `DEMO_NOW`로 고정 가능.
- 매일 작업은 DB가 있어야 한다. Lambda + SQLite는 실행마다 데이터가 사라짐 → DB 선택이 비용을 정한다.

## 지시(앱) — 계획 먼저 보고 → 사람 승인 뒤 구현
1. Railway: Dockerfile 그대로 배포. 환경변수에 API 키 없음(데모 모드). DB는 아래 결정에 따름. 배포 방법 · 주소를 README에.
   AWS 매일 작업: Lambda + EventBridge Scheduler. DB 없이 실행마다 샘플로 계산 → Slack 전송. 공식 가격 페이지로 무료 사용량 범위인지 확인해 보고.
2. 고른 구성을 IaC로(AWS SAM 또는 Terraform — 보고 때 이유 한 줄). 콘솔 클릭으로 만들지 않는다.
3. 비밀값(Slack 웹훅, DB 비밀번호, LLM 키)은 Secrets Manager 또는 SSM Parameter Store. 코드 · 템플릿에 값 없음.
4. IAM: 실행 역할은 필요한 권한만(로그 · 비밀값 읽기 · (A면) VPC). GitHub Actions → AWS는 OIDC 역할로, 장기 액세스 키 없음.
5. AWS 배포 워크플로: 수동 실행(`workflow_dispatch`)만. main push 때 자동 배포하지 않는다. Railway 자동 배포를 켤지는 사람이 정한다.
6. CloudWatch: 작업 실패 알람 1개. (예산 알람은 두지 않음 — 결정)
7. README에 구성도와 "한 달 예상 비용" 한 줄, 삭제 방법(스택 지우기) 한 줄.

## 완료 기준(앱)
- CHECK_PASS · CI 초록 · Railway 데모 주소 동작 · 스케줄 실행 1회 성공(로그 · Slack 캡처)
- 사람이 AWS 콘솔에서 리소스와 비용을 확인

## 사람이 정할 것
- [x] 배포 리전(권장: ap-northeast-2 서울) → 위 결정
- [x] 데모가 끝난 뒤 처리(권장: 채용 절차가 끝날 때까지 켜 두고, 끝나면 스택 삭제) → 위 결정

## AI 보고
- 한 것(실제 AWS · Railway 리소스는 만들지 않음 — 사람이 `docs/deploy.md` 대로 실행)
  - `app/jobs.py`: `lambda_handler` 가 `SLACK_WEBHOOK_PARAM` 이 있으면 SSM SecureString 에서 웹훅을 읽는다(boto3 지연 import, 값은 로그에 안 남김). 못 읽으면 예외로 실패.
    `run_daily` 가 알림 단계를 마치면 `DAILY_ALERT_DONE notified=<bool>` 를 INFO 로그로 남긴다(보낼 것이 없는 날도). Lambda 기본 로그 수준(WARNING)을 INFO 로 올리되, httpx · httpcore 로거는 WARNING 으로 고정한다(요청 로그에 웹훅 URL 이 남지 않게 — PR 7 1차 리뷰).
    공통 대책(PR 7 재리뷰): 루트 로거와 그 핸들러에 웹훅 URL 가리기 필터(`app/log_redact.py`, `hooks.slack.com/services/<세 조각>` → `/services/[REDACTED]`, 메시지 · 인자 · traceback · stack_info)를 단다. (PR 7 3차 리뷰) 처음엔 `/services/…` 를 모두 가려 traceback 의 `app/services/…py` 소스 경로까지 지워졌다 → 웹훅 모양만 잡게 좁힘. 필터 안의 `getMessage()` 가 실패하면(인자 개수가 틀린 로그 호출) 레코드를 건드리지 않고 원래 logging 동작에 맡긴다(전엔 호출한 쪽에 `TypeError` 를 던졌다). 범위: Text 로그 형식에서만 가린다 — `exc_info` 는 그대로라 JSON 로그 형식이면 원래 예외 메시지가 나갈 수 있다(`docs/deploy.md` 에 적고, 템플릿이 JSON 을 쓰지 않는지 시험). 처리되지 않은 예외는 traceback 을 (필터를 거치는) 로그로 남기고 원래 메시지 없는 `DailyJobError(<종류>)` 로 바꿔 낸다(Lambda 런타임은 로깅 필터를 거치지 않고 예외를 남기므로).
  - `app/notify/slack.py`: 전송 실패(httpx 예외)를 종류 · 상태 코드만 담은 `SlackSendError` 로 바꿔 낸다(`from None`). httpx `HTTPStatusError` 메시지에는 웹훅 전체 URL 이 들어간다.
  - `deploy/aws/template.yaml`(SAM): Lambda(python3.12 · 256MB · 60초 · 메모리 SQLite · `DEMO_NOW` 고정 · 초안 끔 · 데모 모드) · ScheduleV2(매일 09:00 Asia/Seoul) · 재시도 0(스케줄러 · Lambda 비동기) · 로그 그룹(14일) · 지표 필터 · 알람 1개(1시간 단위로 26시간 연속 완료 표시 0, 데이터 없음도 알람) · SNS 메일(주소는 `NoEcho` 파라미터) · 실행 역할(자기 로그 쓰기 · 파라미터 1개 읽기만) · 스케줄러 역할(함수 호출만). 두 역할 모두 경로 `/commerce-ops/` + 권한 경계.
  - `deploy/aws/github-oidc.yaml`(준비 스택, 한 번): GitHub OIDC 공급자(이미 있으면 끔) · 배포 역할(이 저장소 main 가지만 믿음, 변경 세트 · 배포 파일 올리기 · 실행 역할 넘기기만) · 앱 역할 권한 경계(`commerce-ops-app-role-boundary`: 자기 로그 · `/commerce-ops/*` 파라미터 읽기 · 함수 호출만) · CloudFormation 실행 역할(이름이 `commerce-ops-*` 인 리소스만, 역할은 경계를 단 `/commerce-ops/` 역할만 만들고 관리형 정책 붙이기 · 경계 바꾸기 권한 없음) · 배포 파일 버킷(비공개 · 30일 뒤 삭제).
  - `.github/workflows/deploy-aws.yml`: `workflow_dispatch` 만, main 가지만, OIDC 역할, `sam validate --lint` → build → deploy. 역할 ARN · 버킷은 저장소 변수, 메일은 저장소 비밀.
  - `deploy/aws/stage.sh` · `requirements.txt`: Lambda 패키지에 git 이 추적하는 `app/` · `sample_data/` 파일과 sqlalchemy · httpx · pydantic 만(`git ls-files` 기반 — 폴더째 복사하면 추적 안 하는 · 무시된 비밀 파일 · `local.db` 가 들어갈 수 있어서). 새 파일은 `git add` 해야 들어간다.
  - `railway.json`: Dockerfile 빌드, 시작 명령 = `/tmp/demo.db` 지우기 → `python -m app.jobs`(샘플 넣기, 웹훅 없으니 콘솔) → `uvicorn --port $PORT`, 상태 확인 `/health`. Dockerfile 은 고치지 않음.
  - `docs/deploy.md`(절차 · 명령 · 확인 · 비용 · 삭제), README 구성도 · 예상 비용 · 삭제 한 줄.
- 시험: `tests/test_lambda_runtime.py` 16개(SSM 읽기 · 웹훅으로 전송 · 완료 표시 · 값 로그 안 남김 · 실제 httpx 호출로 웹훅 URL 이 로그에 안 남음 · Slack 404 응답 때 예외 · traceback 에 URL 없음 · 가리기 필터(메시지 · 인자 · traceback · stack_info, 자식 로거, 멱등, 웹훅 모양만 · `app/services/…` 소스 경로는 남음, 인자가 틀린 로그 호출이 예외를 던지지 않음) · URL 을 담은 예상 밖 예외도 로그는 가려지고 Lambda 오류엔 없음 · 매번 새 메모리 DB · SSM/Slack 실패 시 표시 없음 · 보낼 것 없어도 표시 · 로그 수준), `tests/test_deploy_config.py` 23개(핸들러 · 데모 모드 환경변수 · 스케줄 · 재시도 0 · 제한 시간 · 알람과 코드 표시 일치 · 알람 주기(1시간 × 26) · 메일 파라미터 · 웹훅 파라미터 이름이 경계 안 · IAM 와일드카드 동작 없음 · 스케줄러 역할 · 역할 경로와 권한 경계 · 경계 범위 · 실행 역할은 경계 단 역할만 · OIDC 신뢰 범위 · 버킷 · 워크플로 수동 · 장기 키 없음 · Lambda 패키지 · stage.sh 를 임시 git 저장소에서 실제 실행 · Railway 시작 명령 · IAM 설명 Latin-1 · Lambda 로그 형식이 Text). 전체 323 passed, 2 skipped.
- 직접 돌려 본 것
  - `stage.sh` 결과를 requirements 3개만 깐 새 venv 에서 실행: 알림 1건 · `DAILY_ALERT_DONE notified=True` · 초안 0 · 불러온 외부 패키지가 3개(와 그 의존성)뿐. 로컬 Python 은 3.13(Lambda 는 3.12).
  - `cfn-lint`(1.63.0, ap-northeast-2)로 두 템플릿 검사: 처음에 IAM 역할 설명 한글 3곳이 E3031(Latin-1 만 허용) → 영어로 바꾼 뒤 오류 0. 시험 추가(ai-review-log 19번). PR 7 1차 리뷰 반영 뒤 다시 돌려 오류 0.
  - (PR 7 1차 리뷰 반영 뒤) 바뀐 `stage.sh` 로 실제 저장소를 모아 같은 새 venv 에서 다시 실행: 알림 1건 · 완료 표시 · 외부 패키지 3개뿐. 로컬 HTTP 서버로 httpx 실제 호출 시 고치기 전에는 `httpx HTTP Request: POST …/services/…` 처럼 URL 전체가 로그에 남는 것을 재현.
  - `railway.json` 시작 명령을 로컬에서(DB 경로만 임시 폴더로 바꿔) 실행: `/health` `{"ok":true}` · 미출고 목록 · `/ask` 데모 답 확인 후 종료.
  - (PR 7 재리뷰 반영 뒤) 로컬 서버가 404 를 돌려주게 해서 httpx `HTTPStatusError` 메시지에 URL 전체가 들어가는 것을 재현(고치기 전). 고친 뒤 패키지를 새 venv 에서 같은 404 로 실행: `DailyJobError(SlackSendError)` 만 나가고 오류 · 로그 어디에도 비밀 조각 없음.
- 비밀값이 예외 · 로그로 나갈 수 있는 경로 훑기(PR 7 재리뷰 뒤, `app` · `mcp_server` · `migrations` · `scripts` 의 로그 · print · 예외 메시지 · traceback 전부)
  - 막음: httpx 요청 로그(WARNING 고정) · Slack HTTP 오류 예외(`SlackSendError`) · Lambda 처리 안 된 예외(`DailyJobError` + 로그 필터).
  - 문제 없음: LLM 호출 실패 로그는 `kind` · 예외 종류만(`ops_llm`), Anthropic SDK 오류 메시지(`e.message`)에는 API 키가 없다. `LLM_PROVIDER` · `LLM_EFFORT` 오류는 설정 이름 · 값만(비밀 아님). alembic 은 `DATABASE_URL` 을 설정에만 넣고 출력하지 않는다. SQLAlchemy 는 URL 을 보일 때 비밀번호를 가린다. `print` 는 결과 숫자 · 알림 본문 · eval 요약뿐.
  - 남은 위험(고치지 않음, 사람이 정할 것): ① `Settings` 는 dataclass 라 기본 repr 에 `slack_webhook_url` · `database_url`(MySQL 비밀번호 포함)이 그대로 나온다 — 지금은 어디서도 출력하지 않지만, 로그에 settings 를 찍으면 샌다(`field(repr=False)` 권장). ② `app/assistant/tools.py:118` 의 `logger.exception` traceback 에 SQLAlchemy 오류가 오면 SQL 파라미터(샘플 고객 값)가 들어갈 수 있다(Railway 웹, 비밀값은 아님). ③ Lambda 밖(로컬 · Railway)에는 가리기 필터를 달지 않았다 — 웹훅을 쓰는 곳은 Lambda 뿐이다. ④ 가리기 필터는 Text 로그 형식에서만 덮는다(`exc_info` 를 직접 읽는 JSON 형식은 안 됨 — 시험으로 Text 고정). 인자가 틀린 로그 호출은 필터를 건너뛰므로, 그 인자에 웹훅 URL 이 있으면 logging 의 "Logging error" 출력(stderr)에 그대로 나간다.
- 돌리지 않은 것: 실제 AWS 배포 · `sam build/deploy` · Railway 배포(사람이 함, AWS 계정 복구 중). `sam` CLI 가 로컬에 없어 `sam validate` 는 워크플로 · 절차에만 넣음.
- 한계
  - CloudFormation 실행 역할 권한은 실제 계정에서 돌려 보지 않은 목록이다. `AccessDenied` 가 나면 이벤트에 나온 동작을 더해야 할 수 있다(절차에 적음).
  - 알람은 마지막 성공 뒤 26시간 동안 완료 표시가 없으면 울린다 → 09:00 실행을 놓치면 약 2시간 뒤(11시 무렵) 알람(지표 지연에 따라 조금 늦을 수 있음). 배포 직후에는 데이터가 없어 ALARM 일 수 있다 → 절차에서 한 번 직접 실행.
  - SNS 메일 가격은 공식 페이지에서 읽히지 않아 확인하지 못했다.
  - 워크플로의 `aws-actions/setup-sam@v2` · `configure-aws-credentials@v4` 버전은 실행 전에 최신 주 버전을 확인해야 한다.


## 사람 검토
<!-- PR에서 본 것 · 고친 것(있으면 review: 커밋) -->


## AI가 정한 것
- IaC 는 AWS SAM(상태 저장소가 따로 필요 없고 `delete-stack` 한 번으로 지움).
- 비밀값은 Secrets Manager 대신 SSM Parameter Store 표준 SecureString(무료). CloudFormation 이 Lambda 환경변수에 SecureString 을 넣지 못해(ssm-secure 미지원) Lambda 가 실행 때 읽는다. 지시 3의 DB 비밀번호 · LLM 키는 해당 없음(SQLite, 데모 모드).
- 알람 기준은 결정 17대로 "알림 전송까지 성공": Lambda 오류 지표 대신 완료 로그 표시를 세어, 스케줄 미실행도 잡고 알림 뒤 단계의 오류는 알람으로 보지 않는다.
- 재시도 0: 재시도하면 Slack 알림이 두 번 갈 수 있어서. 실패는 알람 → 사람이 다시 실행.
- Lambda 에서 초안 끔(`OPS_MAX_DRAFTS=0`): 메모리 DB 라 저장해도 남지 않는다. `DEMO_NOW=2026-12-14T09:00:00` 고정(샘플이 이 날짜 기준, 매일 같은 내용).
- 앱 스택 리소스는 CloudFormation 실행 역할이 만들고, GitHub 배포 역할은 변경 세트 · 배포 파일 · 역할 넘기기만 한다(배포 역할 권한을 작게).
- 알람 메일은 저장소 비밀 `ALARM_EMAIL`(워크플로) 또는 로컬 배포 때 파라미터로만 넣는다 — "배포할 때만 입력" 결정을 이렇게 해석했다.
- (PR 7 재리뷰 뒤, 사람 지시) "웹훅 URL 이 로그로 나감"이 두 번 나와, 경로별 수정(`SlackSendError`)에 더해 Lambda 루트 로거에 공통 가리기 필터를 둔다. 필터는 이미 가린 자리를 다시 건드리지 않게(핸들러마다 같은 레코드를 거르므로 — 처음 만든 정규식은 두 번 걸러 `[REDACTED]]` 가 되는 것을 시험에서 찾음).
- (PR 7 1차 리뷰 뒤, 사람 지시) 알람은 1시간 주기 26회 연속(공식 문서: 1시간 이상 주기는 평가 범위 최대 7일). 실행 역할의 역할 만들기는 경로 `/commerce-ops/` + 권한 경계 방식으로 제한.
- Railway 는 `DATABASE_URL` · `DEMO_NOW` 를 시작 명령 기본값으로 두어 변수 설정 없이 돈다. 이미지가 `appuser` 라 `/app` 에 쓸 수 없어 `/tmp` 에 둔다.

