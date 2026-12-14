"""Slack Incoming Webhook. URL은 환경변수(SLACK_WEBHOOK_URL)로만 받는다."""

import httpx


class SlackSendError(RuntimeError):
    """Slack 전송 실패. 메시지에 웹훅 URL(비밀값)을 넣지 않는다."""


class SlackNotifier:
    def __init__(self, webhook_url: str, timeout: float = 5.0):
        self.webhook_url = webhook_url
        self.timeout = timeout

    def send(self, text: str) -> None:
        try:
            resp = httpx.post(self.webhook_url, json={"text": text}, timeout=self.timeout)
            resp.raise_for_status()
        except httpx.HTTPError as e:
            # httpx 예외 메시지에는 "for url '<웹훅 전체 URL>'" 이 들어간다(HTTPStatusError 등).
            # 종류 · 상태 코드만 남기고, 원래 예외는 연결하지 않는다(from None — traceback 에도 원래 메시지가 안 나온다).
            status = e.response.status_code if isinstance(e, httpx.HTTPStatusError) else None
            detail = f"{type(e).__name__}" + (f", status={status}" if status is not None else "")
            raise SlackSendError(f"Slack 전송 실패({detail})") from None
