"""로그로 나가는 웹훅 URL 가리기.

T-007 PR 7 리뷰에서 "웹훅 URL 이 로그로 나감"이 두 번(httpx 요청 로그 · HTTP 오류 예외 메시지) 나왔다.
경로마다 막는 것만으로는 다음 경로를 또 놓칠 수 있어, 로그가 나가는 마지막 단계(루트 로거의 핸들러)에서
웹훅 URL 모양을 한 번 더 가린다. 메시지 · 인자 · 예외 traceback · stack_info 모두에 적용한다.

가리는 모양: Slack 웹훅 `hooks.slack.com/services/<조각>/<조각>/<조각>` 만 — `/services/` 뒤 세 조각을 지운다.
`app/services/alerts.py` 같은 소스 경로나 다른 `/services/` 주소는 건드리지 않는다(traceback 에서 실패 위치가 보여야 하므로).

범위: Text 로그 형식에서만 가린다. 필터는 메시지와 `exc_text`(포매터가 traceback 을 찍을 때 쓰는 문자열)를 고치고
`exc_info`(예외 객체)는 그대로 둔다 — `exc_info` 를 직접 읽는 포매터(예: Lambda 의 JSON 로그 형식)에는 원래 예외 메시지가
나갈 수 있다. 템플릿은 JSON 로그 형식을 쓰지 않으며 시험(`tests/test_deploy_config.py`)이 이를 지킨다.
"""

from __future__ import annotations

import logging
import re

_SEG = r"[^\s/'\"<>)\]]+"
# 이미 가린 자리(`/services/[REDACTED]`)는 세 조각 모양이 아니라 다시 걸리지 않는다 — 핸들러마다 거쳐도 한 번 가린 것과 같게
WEBHOOK_PATH_RE = re.compile(rf"(?<=hooks\.slack\.com)/services/{_SEG}/{_SEG}/{_SEG}", re.IGNORECASE)
MASK = "/services/[REDACTED]"


def redact_secrets(text: str) -> str:
    return WEBHOOK_PATH_RE.sub(MASK, text)


class SecretRedactingFilter(logging.Filter):
    """레코드를 그 자리에서 고친다(뒤의 모든 핸들러가 가려진 내용을 본다). 레코드를 버리지 않는다."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:
            # 인자 개수가 틀린 로그 호출 등: 레코드를 건드리지 않고 원래 logging 동작(handleError)에 맡긴다.
            # 여기서 예외가 새면 로그 한 줄 때문에 호출한 쪽(작업 전체)이 멈춘다.
            return True
        record.msg = redact_secrets(message)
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
