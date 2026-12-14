# T-007 배포 — Railway 웹 서버 + AWS 매일 알림 작업

- 받는 곳: Claude Code(코드 · 설정) · 사람(AWS 계정 작업)
- 상태: 구현 중 — 계획 승인(2026-12-14). 실제 AWS · Railway 리소스는 사람이 나중에 만든다(AWS 계정 복구 중)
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


## 사람 검토
<!-- PR에서 본 것 · 고친 것(있으면 review: 커밋) -->


## AI가 정한 것

