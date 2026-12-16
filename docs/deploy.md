# 배포 절차 — Railway 웹 서버 · AWS 매일 알림 작업 (T-007)

사람이 직접 실행하는 절차입니다. 저장소의 코드 · 설정은 리소스를 만들지 않습니다.
값(웹훅 URL · 메일 주소 · 역할 ARN)은 이 문서와 저장소에 적지 않고, 아래 명령을 실행할 때만 넣습니다.

## 구성

```
[Railway]   Dockerfile → 웹 서버(API · /ask, 데모 모드)
            시작할 때 /tmp/demo.db(SQLite)를 지우고 샘플로 다시 만든다
[AWS 서울]  EventBridge Scheduler (매일 09:00 Asia/Seoul, 재시도 0)
              └→ Lambda commerce-ops-daily-job (app.jobs.lambda_handler, 메모리 SQLite · 샘플 · 데모 모드, 초안 끔)
                   ├→ SSM Parameter Store SecureString(/commerce-ops/slack-webhook-url) 읽기
                   ├→ Slack 알림
                   └→ 로그 "DAILY_ALERT_DONE" → 지표 필터 → 알람(1시간 단위 26시간 연속 0 — 놓친 실행 뒤 약 2시간, 데이터 없음도 알람) → SNS 메일
[GitHub]    Deploy AWS (manual) 워크플로 — workflow_dispatch, main 가지만, OIDC 역할(장기 키 없음)
```

| 파일 | 내용 |
|---|---|
| `deploy/aws/template.yaml` | 앱 스택(SAM): Lambda · 스케줄 · 로그 그룹(14일) · 지표 필터 · 알람 · SNS · 실행 역할 · 스케줄러 역할(둘 다 경로 `/commerce-ops/` + 권한 경계) |
| `deploy/aws/github-oidc.yaml` | 준비 스택(한 번): GitHub OIDC 공급자 · 배포 역할 · CloudFormation 실행 역할 · 앱 역할 권한 경계 · 배포 파일 버킷(30일 뒤 삭제) |
| `deploy/aws/stage.sh` · `requirements.txt` | Lambda 패키지 원본을 `.aws-build/src` 에 모은다(`app/` · `sample_data/` 만) |
| `.github/workflows/deploy-aws.yml` | 수동 배포 워크플로 |
| `railway.json` | Railway 빌드(Dockerfile) · 시작 명령 · 상태 확인(`/health`) |

**로그의 웹훅 URL 가리기 범위**: Lambda 는 루트 로거에 가리기 필터(`app/log_redact.py`)를 달아 `hooks.slack.com/services/<세 조각>` 을 `/services/[REDACTED]` 로 바꿉니다.
이 필터는 **Text 로그 형식에서만** 덮습니다. 메시지와 traceback 문자열은 고치지만 예외 객체(`exc_info`)는 그대로 두기 때문에,
Lambda 로그 형식을 JSON(`LoggingConfig.LogFormat: JSON`)으로 바꾸면 예외의 원래 메시지가 나갈 수 있습니다. 템플릿은 Text(기본값)이고,
`tests/test_deploy_config.py` 가 JSON 으로 바뀌지 않았는지 확인합니다. 콘솔에서 로그 형식을 바꾸지 마세요.

## 0. 준비

- AWS CLI v2, AWS SAM CLI, GitHub CLI(`gh`). 개인 AWS 계정(회사 계정 아님)에 관리자 권한으로 로그인한 프로필.
- 리전은 모두 `ap-northeast-2`.

```sh
export AWS_REGION=ap-northeast-2
aws sts get-caller-identity   # 개인 계정인지 확인
```

## 1. Slack 웹훅을 SSM 에 넣기

값이 셸 기록에 남지 않게 `read -rs` 로 받습니다.

```sh
read -rs SLACK_WEBHOOK && aws ssm put-parameter \
  --name /commerce-ops/slack-webhook-url --type SecureString \
  --value "$SLACK_WEBHOOK" --region ap-northeast-2 ; unset SLACK_WEBHOOK
```

기본 키(`aws/ssm`)로 암호화합니다. 다른 KMS 키를 쓰면 Lambda 실행 역할에 `kms:Decrypt` 를 더해야 합니다.

## 2. 준비 스택(한 번)

계정에 GitHub OIDC 공급자가 이미 있는지 먼저 봅니다.

```sh
aws iam list-open-id-connect-providers   # token.actions.githubusercontent.com 이 있으면 CreateOidcProvider=false
aws cloudformation deploy --region ap-northeast-2 \
  --stack-name commerce-ops-bootstrap \
  --template-file deploy/aws/github-oidc.yaml \
  --capabilities CAPABILITY_IAM
  # 이미 있으면 끝에: --parameter-overrides CreateOidcProvider=false
aws cloudformation describe-stacks --region ap-northeast-2 \
  --stack-name commerce-ops-bootstrap --query "Stacks[0].Outputs" --output table
```

## 3. GitHub 저장소 설정

2번 Outputs 값을 넣습니다. 메일 주소는 비밀로 넣습니다(입력 프롬프트).

```sh
gh variable set AWS_DEPLOY_ROLE_ARN   --body "<DeployRoleArn>"
gh variable set AWS_CFN_EXEC_ROLE_ARN --body "<CfnExecRoleArn>"
gh variable set AWS_ARTIFACT_BUCKET   --body "<ArtifactBucketName>"
gh secret set ALARM_EMAIL
```

## 4. 배포

워크플로 파일이 main 에 병합된 뒤에 실행할 수 있습니다. 배포 역할은 main 가지에서 돈 실행만 믿습니다.

```sh
gh workflow run deploy-aws.yml --ref main
gh run watch
```

로컬에서 직접 배포할 때(관리자 자격 증명). `stage.sh` 는 git 이 추적하는 파일만 모으므로 새 파일은 먼저 `git add` 합니다:

```sh
deploy/aws/stage.sh
sam validate --lint -t deploy/aws/template.yaml
sam build -t deploy/aws/template.yaml
sam deploy --stack-name commerce-ops-daily --region ap-northeast-2 \
  --s3-bucket "<ArtifactBucketName>" --s3-prefix commerce-ops-daily \
  --role-arn "<CfnExecRoleArn>" --capabilities CAPABILITY_IAM \
  --parameter-overrides "AlarmEmail=<메일 주소>"
```

배포가 `AccessDenied` 로 멈추면 CloudFormation 이벤트에 나온 동작을 `github-oidc.yaml` 의 `CfnExecRole` 에 더합니다
(실제 계정에서 아직 돌려 보지 않은 권한 목록입니다).

## 5. 확인

1. SNS 구독 확인 메일의 링크를 누릅니다(누르기 전에는 알람 메일이 오지 않습니다).
2. 한 번 직접 실행합니다 — Slack 에 알림이 한 번 갑니다. 배포 직후에는 완료 표시가 없어 알람이 ALARM 일 수 있는데, 이 실행 뒤 OK 로 바뀝니다.

```sh
aws lambda invoke --region ap-northeast-2 --function-name commerce-ops-daily-job out.json && cat out.json && rm out.json
aws logs tail /aws/lambda/commerce-ops-daily-job --region ap-northeast-2 --since 10m | grep DAILY_ALERT_DONE
aws cloudwatch describe-alarms --region ap-northeast-2 \
  --alarm-names commerce-ops-daily-alert-missing --query "MetricAlarms[0].StateValue"
```

3. 다음 날 09:00 스케줄 실행 뒤 같은 로그 · Slack 을 확인하고 캡처합니다(완료 기준).
4. 콘솔에서 리소스(Lambda · Scheduler · CloudWatch · SNS · SSM · S3)와 Billing 을 확인합니다.

## 6. Railway(웹 서버)

이미 쓰는 유료 계정의 프로젝트에 서비스로 추가합니다(잠듦 없음).

1. New → GitHub Repo → 이 저장소. `railway.json` 을 읽어 Dockerfile 로 빌드합니다.
2. Variables: **넣지 않습니다.** `DATABASE_URL`(`sqlite:////tmp/demo.db`) · `DEMO_NOW` 는 시작 명령의 기본값을 씁니다.
   `SLACK_WEBHOOK_URL` · `LLM_PROVIDER` · API 키를 넣지 않습니다(넣으면 시작할 때마다 Slack 으로 보냄 · 데모 모드 아님).
3. Settings → Source: 가지 `main`, 자동 배포 켬(결정). "Wait for CI" 를 켜면 CI 가 초록일 때만 배포합니다.
4. Settings → Networking → Generate Domain.
5. 확인: `curl https://<도메인>/health` → `{"ok":true}`, 브라우저로 `https://<도메인>/docs`.

## 비용(2026-12-14 공식 가격 페이지 기준)

- AWS: 하루 1회 실행이라 Lambda(월 100만 요청 · 40만 GB-초) · Scheduler(월 1,400만 호출) · CloudWatch(알람 10 · 지표 10 · 로그 5GB) 무료 사용량 안. SSM 표준 파라미터 무료. 배포 파일 S3 몇 MB → **한 달 약 $0**(몇 센트 이하).
  SNS 메일 가격은 페이지에서 읽히지 않아 확인하지 못했습니다(알람이 울릴 때만 보냄).
- 2025-07-15 이후 만든 계정이 Free 플랜이면 6개월 또는 크레딧 소진 때 계정이 닫힙니다. 데모 기간보다 짧으면 Paid 플랜으로 바꿔야 합니다.
- Railway: 기존 유료 계정 사용량에 더해집니다(작은 웹 서버 하나).

## 삭제(채용 절차가 끝나면)

앱 스택 → 준비 스택 순서입니다. 앱 스택은 준비 스택의 CloudFormation 실행 역할로 지워지므로,
**앱 스택이 완전히 지워진 것을 확인하기 전에는 준비 스택을 지우지 않습니다**(먼저 지우면 실행 역할이 사라져 앱 스택의 Lambda · 스케줄이 남을 수 있습니다).

1. 앱 스택 지우기. `wait` 가 실패하면(`DELETE_FAILED`) 다음 단계로 가지 않습니다(`&&`).

```sh
aws cloudformation delete-stack --region ap-northeast-2 --stack-name commerce-ops-daily && \
aws cloudformation wait stack-delete-complete --region ap-northeast-2 --stack-name commerce-ops-daily && \
echo "APP_STACK_DELETED"
```

2. 확인: 아래 명령이 `does not exist` 오류를 내야 지워진 것입니다.

```sh
aws cloudformation describe-stacks --region ap-northeast-2 --stack-name commerce-ops-daily
```

`DELETE_FAILED` 이면 실패한 리소스와 이유를 봅니다.

```sh
aws cloudformation describe-stack-events --region ap-northeast-2 --stack-name commerce-ops-daily \
  --query "StackEvents[?ResourceStatus=='DELETE_FAILED'].[LogicalResourceId,ResourceStatusReason]" --output table
```

- 권한 부족(`AccessDenied`)이면 그 동작을 준비 스택의 `CfnExecRole` 에 더해 준비 스택을 다시 배포한 뒤 1번을 다시 합니다.
- 리소스를 콘솔 · CLI 로 이미 지웠거나 남겨도 되는 경우에만 `--retain-resources <LogicalResourceId>` 를 붙여 다시 지웁니다
  (남긴 리소스는 직접 지웁니다).
- 1번이 `APP_STACK_DELETED` 로 끝날 때까지 3번으로 가지 않습니다.

3. 나머지 지우기

```sh
aws ssm delete-parameter --region ap-northeast-2 --name /commerce-ops/slack-webhook-url
aws s3 rm "s3://<ArtifactBucketName>" --recursive
aws cloudformation delete-stack --region ap-northeast-2 --stack-name commerce-ops-bootstrap && \
aws cloudformation wait stack-delete-complete --region ap-northeast-2 --stack-name commerce-ops-bootstrap && \
echo "BOOTSTRAP_STACK_DELETED"
gh variable delete AWS_DEPLOY_ROLE_ARN && gh variable delete AWS_CFN_EXEC_ROLE_ARN && gh variable delete AWS_ARTIFACT_BUCKET && gh secret delete ALARM_EMAIL
```

4. 남은 것이 없는지 확인합니다(모두 빈 결과여야 합니다).

```sh
aws lambda list-functions --region ap-northeast-2 --query "Functions[?starts_with(FunctionName,'commerce-ops')].FunctionName"
aws scheduler list-schedules --region ap-northeast-2 --name-prefix commerce-ops --query "Schedules[].Name"
aws iam list-roles --path-prefix /commerce-ops/ --query "Roles[].RoleName"
aws logs describe-log-groups --region ap-northeast-2 --log-group-name-prefix /aws/lambda/commerce-ops --query "logGroups[].logGroupName"
```

Railway: 서비스 Settings → Danger → Delete Service. Slack 웹훅도 Slack 앱 설정에서 지웁니다.
