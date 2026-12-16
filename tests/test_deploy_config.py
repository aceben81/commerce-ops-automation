"""T-007 배포 설정 검사: SAM 템플릿 · OIDC 준비 템플릿 · 배포 워크플로 · railway.json.
실제 AWS · Railway 없이 파일 내용만 본다(배포는 사람이 한다)."""

from __future__ import annotations

import json
import plistlib
import re
from pathlib import Path

import pytest
import yaml

from app.jobs import ALERT_DONE_MARK

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "deploy/aws/template.yaml"
BOOTSTRAP = ROOT / "deploy/aws/github-oidc.yaml"
WORKFLOW = ROOT / ".github/workflows/deploy-aws.yml"
RAILWAY = ROOT / "railway.json"
LAMBDA_REQUIREMENTS = ROOT / "deploy/aws/requirements.txt"
RELAY_PLIST = ROOT / "deploy/mac/com.commerce-ops.relay.plist.example"


class CfnLoader(yaml.SafeLoader):
    """CloudFormation 짧은 태그(!Ref · !Sub · !GetAtt …)를 {"Ref": …} 모양으로 읽는다."""


def _cfn_tag(loader, tag_suffix, node):
    name = "Ref" if tag_suffix == "Ref" else f"Fn::{tag_suffix}"
    if isinstance(node, yaml.ScalarNode):
        value = loader.construct_scalar(node)
        if tag_suffix == "GetAtt":
            value = value.split(".", 1)
    elif isinstance(node, yaml.SequenceNode):
        value = loader.construct_sequence(node, deep=True)
    else:
        value = loader.construct_mapping(node, deep=True)
    return {name: value}


CfnLoader.add_multi_constructor("!", _cfn_tag)


def _cfn(path: Path) -> dict:
    return yaml.load(path.read_text(encoding="utf-8"), Loader=CfnLoader)


def _resources(doc: dict, type_: str) -> dict:
    return {k: v for k, v in doc["Resources"].items() if v["Type"] == type_}


def _role_statements(role: dict) -> list[dict]:
    return [st for pol in role["Properties"].get("Policies", []) for st in pol["PolicyDocument"]["Statement"]]


def _iam_statements(doc: dict) -> list[dict]:
    """역할 인라인 정책 + 관리형 정책(권한 경계 포함)의 모든 문장."""
    out = []
    for res in doc["Resources"].values():
        if res["Type"] == "AWS::IAM::Role":
            out.extend(_role_statements(res))
        elif res["Type"] == "AWS::IAM::ManagedPolicy":
            out.extend(res["Properties"]["PolicyDocument"]["Statement"])
    return out


def _actions(statement: dict) -> list[str]:
    return [statement["Action"]] if isinstance(statement["Action"], str) else list(statement["Action"])


BOUNDARY_ARN = {"Fn::Sub": "arn:${AWS::Partition}:iam::${AWS::AccountId}:policy/commerce-ops/commerce-ops-app-role-boundary"}


@pytest.fixture(scope="module")
def template() -> dict:
    return _cfn(TEMPLATE)


@pytest.fixture(scope="module")
def function(template) -> dict:
    (fn,) = _resources(template, "AWS::Serverless::Function").values()
    return fn["Properties"]


# ---------- 매일 알림 작업 템플릿 ----------


def test_function_runs_existing_lambda_handler_in_demo_mode(function):
    import app.jobs

    module, attr = function["Handler"].rsplit(".", 1)
    assert module == "app.jobs" and callable(getattr(app.jobs, attr))
    assert function["Runtime"] == "python3.12"
    env = function["Environment"]["Variables"]
    assert env["DATABASE_URL"] == "sqlite:///:memory:"  # DB 없이 실행마다 샘플로
    assert env["OPS_MAX_DRAFTS"] == "0"  # 메모리 DB 라 초안을 만들지 않는다
    assert env["DEMO_NOW"] == "2026-12-14T09:00:00"
    assert env["SLACK_WEBHOOK_PARAM"] == {"Ref": "SlackWebhookParamName"}
    # 데모 모드(결정): LLM 설정 · 키 없음. 웹훅 값도 환경변수에 두지 않는다(SSM 이름만)
    assert not {"LLM_PROVIDER", "ANTHROPIC_API_KEY", "SLACK_WEBHOOK_URL"} & set(env)


def test_lambda_logs_stay_text_format(template, function):
    """가리기 필터는 Text 로그 형식에서만 덮는다(app/log_redact.py) — JSON 형식이면 exc_info 의 원래 메시지가 나갈 수 있다."""
    global_fn = template.get("Globals", {}).get("Function", {})
    for props in (function, global_fn):
        assert props.get("LoggingConfig", {}).get("LogFormat", "Text") == "Text"
    for res in template["Resources"].values():
        assert res.get("Properties", {}).get("LoggingConfig", {}).get("LogFormat", "Text") == "Text"


def test_schedule_is_daily_9am_seoul_without_retries(function):
    (event,) = function["Events"].values()
    assert event["Type"] == "ScheduleV2"
    props = event["Properties"]
    assert props["ScheduleExpression"] == "cron(0 9 * * ? *)"
    assert props["ScheduleExpressionTimezone"] == "Asia/Seoul"
    # 재시도하면 Slack 알림이 두 번 갈 수 있다 — 스케줄러 · Lambda 비동기 둘 다 0
    assert props["RetryPolicy"]["MaximumRetryAttempts"] == 0
    assert function["EventInvokeConfig"]["MaximumRetryAttempts"] == 0


def test_timeout_covers_summary_budget_and_slack(function):
    from app.config import Settings

    s = Settings(database_url="unused")
    slack_timeout = 5
    assert function["Timeout"] >= min(s.ops_llm_timeout_s, s.ops_summary_budget_s) + slack_timeout


def test_one_alarm_on_alert_done_mark_missing_is_breaching(template):
    alarms = _resources(template, "AWS::CloudWatch::Alarm")
    assert len(alarms) == 1  # 작업 실패 알람 1개(결정)
    (alarm,) = alarms.values()
    a = alarm["Properties"]
    (mf,) = _resources(template, "AWS::Logs::MetricFilter").values()
    m = mf["Properties"]
    assert m["FilterPattern"] == f'"{ALERT_DONE_MARK}"'  # 코드가 남기는 표시와 같아야 한다
    t = m["MetricTransformations"][0]
    assert (a["Namespace"], a["MetricName"]) == (t["MetricNamespace"], t["MetricName"])
    assert a["Statistic"] == "Sum" and a["Period"] == 3600  # 1시간 단위 — 하루 경계(00:00 UTC = 실행 시각)에 걸리지 않게
    # 26시간(하루 + 여유 2시간) 연속 비었을 때만: 하루 한 번 실행이 제때 되면 울리지 않고, 하루를 건너뛰면 울린다
    assert a["EvaluationPeriods"] == a["DatapointsToAlarm"] == 26
    assert 24 < a["Period"] * a["EvaluationPeriods"] / 3600 <= 48
    assert a["Period"] * a["EvaluationPeriods"] <= 7 * 86400  # 1시간 이상 주기의 평가 범위 상한(7일)
    assert a["ComparisonOperator"] == "LessThanThreshold" and a["Threshold"] == 1
    assert a["TreatMissingData"] == "breaching"  # 실행이 아예 없던 날도 알람
    assert a["AlarmActions"] == [{"Ref": "AlertTopic"}]


def test_alarm_email_is_only_a_deploy_time_parameter(template):
    p = template["Parameters"]["AlarmEmail"]
    assert "Default" not in p and p["NoEcho"] is True
    (sub,) = _resources(template, "AWS::SNS::Subscription").values()
    assert sub["Properties"]["Protocol"] == "email"
    assert sub["Properties"]["Endpoint"] == {"Ref": "AlarmEmail"}


def test_execution_role_only_writes_own_logs_and_reads_one_parameter(template, function):
    assert function["Role"] == {"Fn::GetAtt": ["DailyJobRole", "Arn"]}  # SAM 기본 역할(Resource "*") 대신
    statements = _role_statements(template["Resources"]["DailyJobRole"])
    assert sorted(a for s in statements for a in _actions(s)) == ["logs:CreateLogStream", "logs:PutLogEvents", "ssm:GetParameter"]
    for s in _iam_statements(template):
        assert s["Resource"] != "*"
    (log_group,) = _resources(template, "AWS::Logs::LogGroup").values()
    assert log_group["Properties"]["LogGroupName"] == "/aws/lambda/" + function["FunctionName"]
    assert log_group["Properties"]["RetentionInDays"] <= 30


def test_scheduler_uses_own_role_that_only_invokes_the_function(template, function):
    (event,) = function["Events"].values()
    assert event["Properties"]["RoleArn"] == {"Fn::GetAtt": ["SchedulerRole", "Arn"]}  # SAM 기본 역할 대신(경로 · 경계)
    role = template["Resources"]["SchedulerRole"]["Properties"]
    (trust,) = role["AssumeRolePolicyDocument"]["Statement"]
    assert trust["Principal"] == {"Service": "scheduler.amazonaws.com"}
    assert trust["Condition"]["StringEquals"]["aws:SourceAccount"] == {"Ref": "AWS::AccountId"}
    (st,) = _role_statements(template["Resources"]["SchedulerRole"])
    assert _actions(st) == ["lambda:InvokeFunction"]
    assert st["Resource"]["Fn::Sub"].endswith(":function:" + function["FunctionName"])


def test_every_app_role_has_path_and_permissions_boundary(template):
    roles = _resources(template, "AWS::IAM::Role")
    assert set(roles) == {"DailyJobRole", "SchedulerRole"}
    for role in roles.values():
        assert role["Properties"]["Path"] == "/commerce-ops/"
        assert role["Properties"]["PermissionsBoundary"] == BOUNDARY_ARN


def test_boundary_covers_app_roles_and_nothing_more(template):
    """경계는 앱 역할이 실제로 쓰는 동작만 허용한다 — 역할 정책을 넓혀도 경계 밖은 막힌다."""
    boundary = _cfn(BOOTSTRAP)["Resources"]["AppRoleBoundary"]["Properties"]
    assert boundary["ManagedPolicyName"] == "commerce-ops-app-role-boundary" and boundary["Path"] == "/commerce-ops/"
    allowed = {a for s in boundary["PolicyDocument"]["Statement"] for a in _actions(s)}
    assert allowed == {"logs:CreateLogStream", "logs:PutLogEvents", "ssm:GetParameter", "lambda:InvokeFunction"}
    used = {a for s in _iam_statements(template) for a in _actions(s)}
    assert used <= allowed


def test_webhook_param_name_pattern_stays_inside_boundary(template):
    """파라미터 이름 규칙이 경계가 읽게 허용하는 경로(/commerce-ops/*)보다 넓으면, 배포는 되고 실행마다 AccessDenied 가 난다."""
    p = template["Parameters"]["SlackWebhookParamName"]
    pattern = re.compile(p["AllowedPattern"])
    assert pattern.fullmatch(p["Default"])
    for bad in ["/other/slack-webhook-url", "/commerce-opsx/a", "/commerce-ops/", "commerce-ops/a", "/"]:
        assert not pattern.fullmatch(bad), bad
    boundary = _cfn(BOOTSTRAP)["Resources"]["AppRoleBoundary"]["Properties"]["PolicyDocument"]["Statement"]
    (read,) = [s for s in boundary if "ssm:GetParameter" in _actions(s)]
    assert read["Resource"]["Fn::Sub"].endswith(":parameter/commerce-ops/*")


def test_cfn_exec_role_can_only_create_roles_with_boundary():
    doc = _cfn(BOOTSTRAP)
    statements = _role_statements(doc["Resources"]["CfnExecRole"])
    iam = [s for s in statements if any(a.startswith("iam:") for a in _actions(s))]
    iam_actions = {a for s in iam for a in _actions(s)}
    # 관리형 정책 붙이기 · 경계 바꾸기/떼기는 없다(경계를 우회하는 길)
    assert not iam_actions & {
        "iam:AttachRolePolicy",
        "iam:DetachRolePolicy",
        "iam:PutRolePermissionsBoundary",
        "iam:DeleteRolePermissionsBoundary",
        "iam:CreatePolicy",
        "iam:CreatePolicyVersion",
    }
    # 역할을 지울 때 CloudFormation 이 쓰는 조회 권한
    assert {"iam:ListRolePolicies", "iam:ListAttachedRolePolicies", "iam:DeleteRole"} <= iam_actions
    for s in iam:
        assert s["Resource"] == {"Fn::Sub": "arn:${AWS::Partition}:iam::${AWS::AccountId}:role/commerce-ops/*"}
        if {"iam:CreateRole", "iam:PutRolePolicy"} & set(_actions(s)):
            assert s["Condition"]["StringEquals"]["iam:PermissionsBoundary"] == {"Ref": "AppRoleBoundary"}
        if "iam:PassRole" in _actions(s):
            assert set(s["Condition"]["StringEquals"]["iam:PassedToService"]) == {
                "lambda.amazonaws.com",
                "scheduler.amazonaws.com",
            }
    granting = [s for s in iam if {"iam:CreateRole", "iam:PutRolePolicy"} & set(_actions(s))]
    assert granting and all("Condition" in s for s in granting)


# ---------- IAM 공통: 와일드카드 동작 없음 ----------

# Resource "*" 는 리소스 단위 권한이 없는 조회 · 검사 동작에만 허용한다.
STAR_RESOURCE_OK = {
    "logs:DescribeLogGroups",
    "logs:DescribeMetricFilters",
    "cloudformation:GetTemplateSummary",
    "cloudformation:ValidateTemplate",
}


@pytest.mark.parametrize("path", [TEMPLATE, BOOTSTRAP], ids=["template", "github-oidc"])
def test_no_wildcard_actions_and_star_resource_only_for_describe(path):
    for s in _iam_statements(_cfn(path)):
        assert s["Effect"] == "Allow"
        actions = [s["Action"]] if isinstance(s["Action"], str) else s["Action"]
        for a in actions:
            assert "*" not in a, a
        if s["Resource"] == "*":
            assert set(actions) <= STAR_RESOURCE_OK, actions


@pytest.mark.parametrize("path", [TEMPLATE, BOOTSTRAP], ids=["template", "github-oidc"])
def test_iam_role_descriptions_are_latin1(path):
    """IAM 역할 설명은 Latin-1 문자만 받는다(한글이면 배포가 실패한다 — cfn-lint E3031 로 찾음)."""
    for res in _resources(_cfn(path), "AWS::IAM::Role").values():
        res["Properties"].get("Description", "").encode("latin-1")


def test_deploy_role_trusts_only_this_repo_main_branch_via_oidc():
    doc = _cfn(BOOTSTRAP)
    trust = doc["Resources"]["DeployRole"]["Properties"]["AssumeRolePolicyDocument"]["Statement"]
    (st,) = trust
    assert st["Action"] == "sts:AssumeRoleWithWebIdentity"
    cond = st["Condition"]["StringEquals"]
    assert cond["token.actions.githubusercontent.com:aud"] == "sts.amazonaws.com"
    assert cond["token.actions.githubusercontent.com:sub"] == {"Fn::Sub": "repo:${GitHubRepo}:ref:refs/heads/main"}
    # 배포 역할은 리소스를 직접 만들지 않는다 — 실행 역할을 CloudFormation 에만 넘긴다
    pass_role = [s for s in _iam_statements(doc) if s.get("Sid") == "PassExecRole"]
    assert pass_role[0]["Condition"]["StringEquals"]["iam:PassedToService"] == "cloudformation.amazonaws.com"
    users = _resources(doc, "AWS::IAM::User") | _resources(doc, "AWS::IAM::AccessKey")
    assert users == {}  # 장기 액세스 키를 만들지 않는다


def test_artifact_bucket_is_private_and_expires():
    (bucket,) = _resources(_cfn(BOOTSTRAP), "AWS::S3::Bucket").values()
    p = bucket["Properties"]
    assert all(p["PublicAccessBlockConfiguration"].values())
    assert p["LifecycleConfiguration"]["Rules"][0]["ExpirationInDays"] <= 30


# ---------- 배포 워크플로 ----------


@pytest.fixture(scope="module")
def workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def test_workflow_is_manual_only(workflow):
    triggers = workflow[True]  # YAML 1.1 에서 on: 은 True 로 읽힌다
    assert set(triggers) == {"workflow_dispatch"}  # main push 자동 배포 없음(지시 5)
    assert workflow["permissions"] == {"contents": "read", "id-token": "write"}
    (job,) = workflow["jobs"].values()
    assert job["if"] == "github.ref == 'refs/heads/main'"
    assert job["env"]["AWS_REGION"] == "ap-northeast-2"


def test_workflow_uses_oidc_role_not_access_keys(workflow):
    text = WORKFLOW.read_text(encoding="utf-8")
    assert not re.search(r"aws-access-key-id|aws-secret-access-key|AWS_SECRET_ACCESS_KEY|AKIA[0-9A-Z]{16}", text)
    (job,) = workflow["jobs"].values()
    (creds,) = [s for s in job["steps"] if str(s.get("uses", "")).startswith("aws-actions/configure-aws-credentials")]
    assert creds["with"]["role-to-assume"] == "${{ vars.AWS_DEPLOY_ROLE_ARN }}"
    run = "\n".join(s.get("run", "") for s in job["steps"])
    assert "deploy/aws/stage.sh" in run and "sam validate --lint" in run
    assert "--role-arn" in run and "secrets.ALARM_EMAIL" in text


# ---------- Lambda 패키지 ----------


def test_lambda_requirements_are_runtime_only():
    names = {
        re.split(r"[<>=\[]", line.strip())[0].lower()
        for line in LAMBDA_REQUIREMENTS.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    }
    assert names == {"sqlalchemy", "httpx", "pydantic"}  # 데모 모드라 anthropic 없음


def test_stage_script_copies_only_tracked_app_and_sample_data(tmp_path):
    """임시 git 저장소에서 stage.sh 를 실제로 돌린다: 추적하는 app/ · sample_data/ 파일만, 추적 안 하는 · 무시된 파일은 빠진다."""
    import shutil
    import subprocess

    repo = tmp_path / "repo"
    (repo / "deploy/aws").mkdir(parents=True)
    shutil.copy(ROOT / "deploy/aws/stage.sh", repo / "deploy/aws/stage.sh")
    shutil.copy(LAMBDA_REQUIREMENTS, repo / "deploy/aws/requirements.txt")
    files = {
        "app/__init__.py": "",
        "app/jobs.py": "x = 1\n",
        "sample_data/products.json": "[]\n",
        "tests/test_x.py": "",  # 추적하지만 app · sample_data 밖
    }
    for rel, body in files.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(body, encoding="utf-8")
    (repo / ".gitignore").write_text("*.db\nsecret.txt\n", encoding="utf-8")
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run([*git, "add", "-A"], cwd=repo, check=True)
    subprocess.run([*git, "commit", "-q", "-m", "init"], cwd=repo, check=True)
    # 커밋 뒤에 생긴 파일: 무시된 것 · 추적하지 않는 것
    (repo / "app/local.db").write_text("db", encoding="utf-8")
    (repo / "app/secret.txt").write_text("fake", encoding="utf-8")
    (repo / "app/untracked.py").write_text("", encoding="utf-8")
    (repo / "sample_data/scratch.json").write_text("{}", encoding="utf-8")

    subprocess.run(["bash", "deploy/aws/stage.sh"], cwd=repo, check=True, capture_output=True)
    out = repo / ".aws-build/src"
    staged = sorted(str(p.relative_to(out)) for p in out.rglob("*") if p.is_file())
    assert staged == ["app/__init__.py", "app/jobs.py", "requirements.txt", "sample_data/products.json"]
    assert ".aws-build/" in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()


# ---------- Railway ----------


def test_railway_starts_fresh_sqlite_demo_on_port():
    cfg = json.loads(RAILWAY.read_text(encoding="utf-8"))
    assert cfg["build"]["builder"] == "DOCKERFILE"
    cmd = cfg["deploy"]["startCommand"]
    assert "sqlite:////tmp/demo.db" in cmd and "rm -f /tmp/demo.db" in cmd  # 시작할 때 샘플로 다시 만든다(결정)
    assert cmd.index("python -m app.jobs") < cmd.index("uvicorn")
    assert "${PORT" in cmd
    assert not re.search(r"(?i)api[_-]?key|webhook|password|secret", cmd)
    from app.api import app as api

    assert cfg["deploy"]["healthcheckPath"] in {r.path for r in api.routes}


# ---------- relay launchd(맥) ----------


def test_relay_plist_example_sets_path_with_gh_and_system_dirs():
    """launchd 기본 PATH 에는 gh 가 없어 git fetch 가 실패한다(T-012). 예시 plist 에 PATH 가 있어야 한다."""
    with RELAY_PLIST.open("rb") as f:
        cfg = plistlib.load(f)
    path = cfg["EnvironmentVariables"]["PATH"].split(":")
    assert "/opt/homebrew/bin" in path
    assert "/usr/bin" in path
