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
    assert FAKE_URL not in caplog.text  # 웹훅 값은 로그에 남지 않는다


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
    with caplog.at_level(logging.INFO, logger="app.jobs"), pytest.raises(slack_module.httpx.ConnectError):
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
