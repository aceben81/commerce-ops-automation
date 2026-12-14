#!/usr/bin/env python3
"""Stop 훅: 이번 세션에서 파일을 바꿨는데 마지막 응답에 `검증:` 줄이 없으면 한 번 막는다.

- 파일 변경 = transcript 에 Edit · MultiEdit · Write · NotebookEdit 호출, 또는 파일을 쓰는 Bash 호출이 있음
  (`2>` 리다이렉트와 /dev/null 로 가는 리다이렉트는 쓰기로 보지 않음 — 결정 2026-12-14)
- `검증:` 줄 = `검증: <명령> → <마지막 줄>` (화살표는 → 또는 ->)
- 이미 한 번 막힌 뒤(stop_hook_active)는 통과 — 무한 반복 방지
- 질문·답변만 한 세션은 막지 않는다.
표준 라이브러리만 쓴다.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

EDIT_TOOLS = {"Edit", "MultiEdit", "Write", "NotebookEdit"}

VERIFY_LINE = re.compile(r"^\s*(?:[-*>]\s*)?(?:\*\*)?검증:(?:\*\*)?\s*\S.*?(?:→|->)\s*\S", re.MULTILINE)

# 파일을 쓰는 명령(단어 경계). git 은 작업 폴더를 바꾸는 하위 명령만.
WRITE_COMMANDS = re.compile(
    r"(?:^|[\s;&|(])("
    r"tee|touch|mkdir|rm|rmdir|mv|cp|ln|install|truncate|dd|chmod|"
    r"sed\s+(?:-[a-zA-Z]*\s+)*-i|perl\s+(?:-[a-zA-Z]*\s+)*-[a-zA-Z]*i|"
    r"git\s+(?:commit|checkout|switch|restore|reset|merge|rebase|apply|am|stash|cherry-pick|revert|mv|rm|pull)|"
    r"patch|unzip|tar\s+(?:-[a-zA-Z]*x|x)"
    r")(?=\s|$)"
)

# 리다이렉트: [fd]> 또는 >> 뒤의 대상. &> 도 포함.
REDIRECT = re.compile(r"(?P<fd>\d*|&)(?P<op>>>?|>\|)\s*(?P<target>&\d+|[^\s;&|]+)")


def _strip_quoted(command: str) -> str:
    """따옴표 안의 글자(예: echo "a > b")를 리다이렉트로 잘못 보지 않도록 지운다."""
    return re.sub(r"'[^']*'|\"(?:\\.|[^\"\\])*\"", "''", command)


def bash_writes_file(command: str) -> bool:
    cmd = _strip_quoted(command)
    if WRITE_COMMANDS.search(cmd):
        return True
    for m in REDIRECT.finditer(cmd):
        fd, target = m.group("fd"), m.group("target")
        if fd == "2":  # 2> · 2>> : 오류 출력 — 쓰기로 보지 않음
            continue
        if target.startswith("&") or target == "/dev/null":  # >&2 · >/dev/null
            continue
        return True
    return False


def _iter_tool_uses(entry: dict):
    message = entry.get("message")
    if not isinstance(message, dict) or message.get("role") != "assistant":
        return
    content = message.get("content")
    if isinstance(content, list):
        for block in content:
            if isinstance(block, dict) and block.get("type") == "tool_use":
                yield block


def _assistant_text(entry: dict) -> str | None:
    message = entry.get("message")
    if not isinstance(message, dict) or message.get("role") != "assistant":
        return None
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        texts = [b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"]
        return "\n".join(texts) if texts else None
    return None


def read_transcript(path: str | None) -> list[dict]:
    if not path:
        return []
    p = Path(path).expanduser()
    if not p.is_file():
        return []
    entries = []
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            entries.append(obj)
    return entries


def session_changed_files(entries: list[dict]) -> bool:
    for entry in entries:
        for use in _iter_tool_uses(entry):
            name = use.get("name")
            if name in EDIT_TOOLS:
                return True
            if name == "Bash" and bash_writes_file(str((use.get("input") or {}).get("command", ""))):
                return True
    return False


def last_assistant_text(data: dict, entries: list[dict]) -> str:
    if isinstance(data.get("last_assistant_message"), str):
        return data["last_assistant_message"]
    for entry in reversed(entries):
        text = _assistant_text(entry)
        if text:
            return text
    return ""


def decide(data: dict) -> str | None:
    """막아야 하면 이유, 아니면 None."""
    if data.get("stop_hook_active"):
        return None
    entries = read_transcript(data.get("transcript_path"))
    if not session_changed_files(entries):
        return None
    if VERIFY_LINE.search(last_assistant_text(data, entries)):
        return None
    return (
        "이번 세션에서 파일을 바꿨는데 마지막 응답에 `검증:` 줄이 없습니다. "
        "검사 명령(예: scripts/check.sh)을 새로 돌리고 보고 끝에 `검증: <명령> → <마지막 줄>` 을 적으세요."
    )


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return 0
    reason = decide(data if isinstance(data, dict) else {})
    if reason:
        print(json.dumps({"decision": "block", "reason": reason}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
