"""로그로 나가는 웹훅 URL 가리기.

T-007 PR 7 리뷰에서 "웹훅 URL 이 로그로 나감"이 두 번(httpx 요청 로그 · HTTP 오류 예외 메시지) 나왔다.
경로마다 막는 것만으로는 다음 경로를 또 놓칠 수 있어, 로그가 나가는 마지막 단계(루트 로거의 핸들러)에서
웹훅 URL 모양을 한 번 더 가린다. 메시지 · 인자 · 예외 traceback · stack_info 모두에 적용한다.

가리는 모양: Slack 웹훅 `hooks.slack.com/services/...` 와 시험용 `/services/...` — 경로의 `/services/` 뒤를 지운다.
"""

from __future__ import annotations

import logging
import re

# 이미 가린 자리(`/services/[REDACTED]`)는 다시 건드리지 않는다 — 같은 레코드가 핸들러마다 필터를 거쳐도 한 번 가린 것과 같게
WEBHOOK_PATH_RE = re.compile(r"/services/(?!\[REDACTED\])[^\s'\"<>)\]]+")
MASK = "/services/[REDACTED]"


def redact_secrets(text: str) -> str:
    return WEBHOOK_PATH_RE.sub(MASK, text)


class SecretRedactingFilter(logging.Filter):
    """레코드를 그 자리에서 고친다(뒤의 모든 핸들러가 가려진 내용을 본다). 레코드를 버리지 않는다."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact_secrets(record.getMessage())
        record.args = None
        if record.exc_info:
            if not record.exc_text:
                record.exc_text = logging.Formatter().formatException(record.exc_info)
            record.exc_text = redact_secrets(record.exc_text)  # 포매터는 exc_text 가 있으면 그것을 쓴다
        if record.stack_info:
            record.stack_info = redact_secrets(record.stack_info)
        return True


_FILTER = SecretRedactingFilter()


def install_secret_redaction() -> None:
    """루트 로거와 그 핸들러 모두에 필터를 단다. 여러 번 불러도 한 번씩만 달린다.
    핸들러에 다는 이유: 로거에 단 필터는 자식 로거에서 올라온(propagate) 레코드에는 적용되지 않는다."""
    root = logging.getLogger()
    for target in (root, *root.handlers):
        if _FILTER not in target.filters:
            target.addFilter(_FILTER)
