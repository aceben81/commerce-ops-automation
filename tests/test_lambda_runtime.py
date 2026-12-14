"""T-007 Lambda 실행: SSM 에서 웹훅 읽기 · 알림 완료 표시 · 메모리 SQLite · 초안 끔. 네트워크 · AWS 없이 돈다."""

from __future__ import annotations

import logging

import pytest

import app.notify.slack as slack_module
from app.jobs import ALERT_DONE_MARK, lambda_handler, slack_webhook_from_ssm

FAKE_PARAM = "/commerce-ops/test/slack-webhook-url"
FAKE_URL = "https://example.invalid/fake-webhook"  # 시험용 가짜 주소(실제 웹훅 아님)


class FakeSSM:
    def __init__(self, value: str = FAKE_URL, error: Exception | None = None):
        self.value = value
        self.error = error
        self.calls: list[dict] = []

    def get_parameter(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return {"Parameter": {"Name": kwargs["Name"], "Value": self.value}}


@pytest.fixture
def lambda_env(monkeypatch):
    """template.yaml 의 Lambda 환경변수와 같은 값."""
    for k, v in {
        "DATABASE_URL": "sqlite:///:memory:",
        "DEMO_NOW": "2026-12-14T09:00:00",
        "OPS_MAX_DRAFTS": "0",
        "SLACK_WEBHOOK_PARAM": FAKE_PARAM,
    }.items():
        monkeypatch.setenv(k, v)
    for k in ("SLACK_WEBHOOK_URL", "LLM_PROVIDER", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(k, raising=False)


@pytest.fixture
def posts(monkeypatch):
    sent: list[dict] = []

    class Resp:
        def raise_for_status(self):
            return None

    def fake_post(url, json, timeout):
        sent.append({"url": url, "json": json, "timeout": timeout})
        return Resp()

    monkeypatch.setattr(slack_module.httpx, "post", fake_post)
    return sent


def test_slack_webhook_from_ssm_reads_secure_string_with_decryption():
    ssm = FakeSSM()
    assert slack_webhook_from_ssm(FAKE_PARAM, ssm) == FAKE_URL
    assert ssm.calls == [{"Name": FAKE_PARAM, "WithDecryption": True}]


def test_lambda_sends_to_webhook_from_ssm_and_logs_done_mark(lambda_env, posts, caplog):
    ssm = FakeSSM()
    with caplog.at_level(logging.INFO, logger="app.jobs"):
        result = lambda_handler({}, None, ssm_client=ssm)
    assert len(posts) == 1 and posts[0]["url"] == FAKE_URL
    assert posts[0]["json"]["text"].startswith("데모 모드 — 실제 AI 아님")  # 키 없음 → 데모 요약이 맨 위
    assert result["notified"] is True
    assert result["notice_drafts_created"] == 0  # OPS_MAX_DRAFTS=0: Lambda 에서는 초안을 만들지 않는다
    done = [r.getMessage() for r in caplog.records if ALERT_DONE_MARK in r.getMessage()]
    assert done == [f"{ALERT_DONE_MARK} notified=True"]
    assert FAKE_URL not in caplog.text  # 앱 코드가 값을 남기지 않는지만 본다 — httpx 요청 로그는 아래 실제 호출 시험이 본다


def test_lambda_runs_from_fresh_memory_db_each_time(lambda_env, posts):
    first = lambda_handler({}, None, ssm_client=FakeSSM())
    second = lambda_handler({}, None, ssm_client=FakeSSM())
    assert first["ingested"] == second["ingested"] and sum(first["ingested"].values()) > 0  # 매번 샘플로 새로 계산
    assert posts[0]["json"] == posts[1]["json"]


def test_lambda_fails_without_done_mark_when_ssm_read_fails(lambda_env, posts, caplog):
    with caplog.at_level(logging.INFO, logger="app.jobs"), pytest.raises(RuntimeError):
        lambda_handler({}, None, ssm_client=FakeSSM(error=RuntimeError("AccessDenied")))
    assert posts == []
    assert ALERT_DONE_MARK not in caplog.text  # 완료 표시가 없으니 실패 알람이 울린다


def test_lambda_fails_without_done_mark_when_slack_fails(lambda_env, monkeypatch, caplog):
    def broken_post(url, json, timeout):
        raise slack_module.httpx.ConnectError("down")

    monkeypatch.setattr(slack_module.httpx, "post", broken_post)
    with caplog.at_level(logging.INFO, logger="app.jobs"), pytest.raises(slack_module.SlackSendError):
        lambda_handler({}, None, ssm_client=FakeSSM())
    assert ALERT_DONE_MARK not in caplog.text


def test_lambda_sets_root_log_level_to_info(lambda_env, posts):
    root = logging.getLogger()
    before = root.level
    try:
        root.setLevel(logging.WARNING)  # Lambda 기본
        lambda_handler({}, None, ssm_client=FakeSSM())
        assert root.level == logging.INFO
    finally:
        root.setLevel(before)


SECRET_TOKEN = "notARealSecretToken123"


def _serve_webhook(status: int):
    """실제 httpx 호출을 받는 로컬 HTTP 서버(네트워크 밖으로 나가지 않음). 경로에 비밀처럼 보이는 조각을 넣는다."""
    import http.server
    import threading

    received: list[str] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            received.append(self.path)
            self.send_response(status)
            self.end_headers()

        def log_message(self, *args):
            return None

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    secret_path = f"/services/T000FAKE/B000FAKE/{SECRET_TOKEN}"
    try:
        yield f"http://127.0.0.1:{server.server_port}{secret_path}", secret_path, received
    finally:
        server.shutdown()
        server.server_close()


@pytest.fixture
def local_webhook():
    yield from _serve_webhook(200)


@pytest.fixture
def rejecting_webhook():
    """Slack 이 웹훅을 거절할 때(폐기 · 채널 보관 등)처럼 404 를 돌려준다."""
    yield from _serve_webhook(404)


@pytest.fixture(autouse=True)
def restore_log_levels():
    """lambda_handler 는 로거 수준을 전역으로 바꾼다 — 시험마다 되돌려 다른 시험에 새지 않게."""
    names = ["", "httpx", "httpcore"]
    before = {n: logging.getLogger(n).level for n in names}
    yield
    for n, level in before.items():
        logging.getLogger(n).setLevel(level)


def test_webhook_url_is_not_logged_on_real_httpx_call(lambda_env, local_webhook, caplog):
    """httpx.post 를 바꿔치기하지 않고 실제로 보낸다 — httpx 가 남기는 요청 로그(전체 URL)까지 본다."""
    url, secret_path, received = local_webhook
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.NOTSET)  # 앞 시험이 바꾼 수준이 남아 있어도 이 시험이 직접 확인하게
    caplog.set_level(logging.DEBUG)  # 잡는 쪽은 모두 받는다 — 걸러 내는 것은 lambda_handler 의 로거 수준뿐
    result = lambda_handler({}, None, ssm_client=FakeSSM(value=url))
    assert received == [secret_path]  # 실제로 한 번 보냈다
    assert result["notified"] is True
    assert ALERT_DONE_MARK in caplog.text
    assert secret_path not in caplog.text and SECRET_TOKEN not in caplog.text


def test_slack_error_response_message_has_no_webhook_url(rejecting_webhook):
    """httpx 의 HTTPStatusError 메시지에는 URL 전체가 들어간다 — SlackSendError 는 종류 · 상태 코드만."""
    import traceback

    url, secret_path, received = rejecting_webhook
    with pytest.raises(slack_module.SlackSendError) as exc_info:
        slack_module.SlackNotifier(url).send("x")
    assert received == [secret_path]
    assert str(exc_info.value) == "Slack 전송 실패(HTTPStatusError, status=404)"
    shown = "".join(traceback.format_exception(exc_info.value))  # 런타임이 남기는 모양(연결된 원래 예외 포함 여부)
    assert SECRET_TOKEN not in shown and "/services/" not in shown


def test_lambda_with_rejected_webhook_fails_without_url_anywhere(lambda_env, rejecting_webhook, caplog):
    import traceback

    url, _, received = rejecting_webhook
    caplog.set_level(logging.DEBUG)
    with pytest.raises(Exception) as exc_info:
        lambda_handler({}, None, ssm_client=FakeSSM(value=url))
    assert len(received) == 1
    assert ALERT_DONE_MARK not in caplog.text  # 실패 알람이 울린다
    shown = "".join(traceback.format_exception(exc_info.value))
    assert SECRET_TOKEN not in shown and SECRET_TOKEN not in caplog.text


def test_done_mark_is_logged_even_when_nothing_to_send(monkeypatch, caplog):
    """보낼 것이 없는 날도 작업이 끝났으면 표시를 남긴다(알람이 잘못 울리지 않게)."""
    from app.config import Settings
    from app.db import Base, make_engine, make_session_factory
    from app.jobs import run_daily
    from app.notify.base import ConsoleNotifier
    from app.tracking.mock import MockTrackingClient
    from tests.conftest import NOW

    engine = make_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    s = make_session_factory(engine)()
    notifier = ConsoleNotifier()
    with caplog.at_level(logging.INFO, logger="app.jobs"):
        result = run_daily(s, {}, MockTrackingClient({}), notifier, Settings(database_url="unused"), NOW)
    assert notifier.sent == [] and result["notified"] is False
    assert f"{ALERT_DONE_MARK} notified=False" in caplog.text
