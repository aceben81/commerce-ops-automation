"""Slack Incoming Webhook. URL은 환경변수(SLACK_WEBHOOK_URL)로만 받는다."""

import httpx


class SlackNotifier:
    def __init__(self, webhook_url: str, timeout: float = 5.0):
        self.webhook_url = webhook_url
        self.timeout = timeout

    def send(self, text: str) -> None:
        resp = httpx.post(self.webhook_url, json={"text": text}, timeout=self.timeout)
        resp.raise_for_status()
