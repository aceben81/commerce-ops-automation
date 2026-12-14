#!/usr/bin/env python3
"""PreToolUse 훅(Bash · Read · Grep): 비밀 파일(.env, .env.*, .mcp.json)을 화면에 내는 것을 막는다.

- 허용: .env.example, .mcp.json.example
- Bash 는 명령을 ; && || | 조각으로 나눠 본다. 비밀 파일 이름이 든 조각은
  해시 명령(shasum · sha256sum · md5 · md5sum)이나 git commit · status · check-ignore 만 허용
  (같은지 확인은 해시 비교, 커밋 메시지에 이름만 나오는 것은 출력이 아님)
- 막을 때는 exit 2 + stderr 이유(Claude Code 가 이유를 Claude 에게 보여 준다)
표준 라이브러리만 쓴다.
"""

from __future__ import annotations

import json
import re
import shlex
import sys
from pathlib import PurePath

HASH_COMMANDS = {"shasum", "sha256sum", "sha1sum", "md5", "md5sum", "b2sum"}
ALLOWED_NAMES = {".env.example", ".mcp.json.example"}
# 파일 내용을 출력하지 않는 git 하위 명령(이름만 나오는 경우: 커밋 메시지 · 무시 확인)
SAFE_GIT_SUBCOMMANDS = {"commit", "status", "check-ignore"}

# 명령 문자열 안에서 비밀 파일 이름을 찾는다(경로 앞부분 · 따옴표 · 글롭 포함).
SECRET_IN_TEXT = re.compile(r"(?<![\w.-])(\.env(?:\.[\w.*-]+)?|\.env\*|\.mcp\.json(?:\.[\w.-]+)?)(?![\w-])")


def is_secret_name(name: str) -> bool:
    base = PurePath(name.strip().strip("'\"")).name
    if base in ALLOWED_NAMES:
        return False
    return base == ".env" or base.startswith(".env.") or base.startswith(".env*") or base == ".mcp.json"


def secret_refs_in_command(command: str) -> list[str]:
    return [m.group(1) for m in SECRET_IN_TEXT.finditer(command) if is_secret_name(m.group(1))]


def _segments(command: str) -> list[list[str]] | None:
    """명령을 ; && || | 로 나눈 조각들(각 조각은 단어 목록). 해석할 수 없으면 None."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|<>()")
    lexer.whitespace_split = True
    try:
        tokens = list(lexer)
    except ValueError:
        return None
    segments: list[list[str]] = [[]]
    for tok in tokens:
        if tok and set(tok) <= set(";&|()"):
            segments.append([])
        else:
            segments[-1].append(tok)
    return [s for s in segments if s]


def _segment_is_safe(words: list[str]) -> bool:
    """비밀 파일 이름이 나와도 내용을 화면에 내지 않는 조각인지."""
    if any(w.startswith("<") or w.startswith(">") for w in words):
        return False  # 리다이렉트로 읽거나 쓰는 경우는 막는다
    head = PurePath(words[0]).name
    if head in HASH_COMMANDS:
        return True  # 같은지 확인은 해시 비교만
    if head == "git" and len(words) > 1 and words[1] in SAFE_GIT_SUBCOMMANDS:
        return True  # 커밋 메시지 · 상태 확인에서 이름만 나오는 경우
    return False


def bash_reason(command: str) -> str | None:
    if not secret_refs_in_command(command):
        return None
    # 명령 치환은 따옴표 안에서도 실행되므로(예: git commit -m "$(cat .env)") 안쪽을 따로 본다.
    for inner in re.findall(r"\$\(([^)]*)\)?|`([^`]*)`?", command):
        if any(secret_refs_in_command(part) for part in inner):
            return "명령 치환 안에서 비밀 파일을 다룹니다."
    segments = _segments(command)
    if segments is None:
        return "명령을 해석할 수 없습니다."
    for words in segments:
        refs = [r for w in words for r in secret_refs_in_command(w)]
        if refs and not _segment_is_safe(words):
            return f"`{' '.join(words)[:80]}` 가 비밀 파일({', '.join(sorted(set(refs)))})을 다룹니다."
    return None


def check(tool_name: str, tool_input: dict) -> str | None:
    """막아야 하면 이유, 아니면 None."""
    if tool_name == "Read":
        path = str(tool_input.get("file_path", ""))
        if is_secret_name(path):
            return f"{PurePath(path).name} 은 비밀 파일이라 읽지 않습니다. 같은지 확인은 shasum -a 256 으로 해시만 비교하세요."
        return None

    if tool_name == "Grep":
        for key in ("path", "glob"):
            value = str(tool_input.get(key) or "")
            if value and (is_secret_name(value) or secret_refs_in_command(value)):
                return f"Grep 대상({value})에 비밀 파일이 들어 있습니다. .env* · .mcp.json 은 검색하지 않습니다."
        return None

    if tool_name == "Bash":
        reason = bash_reason(str(tool_input.get("command", "")))
        if reason:
            return reason + " 화면에 내지 않습니다. 같은지 확인은 `shasum -a 256 <파일>` 처럼 해시 명령만 쓰세요."
        return None

    return None


def main() -> int:
    try:
        data = json.load(sys.stdin)
    except (json.JSONDecodeError, ValueError):
        return 0
    reason = check(str(data.get("tool_name", "")), data.get("tool_input") or {})
    if reason:
        print(f"[guard_secrets] {reason}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
