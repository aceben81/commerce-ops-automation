#!/usr/bin/env python3
"""Stop 훅: 이번 세션에서 파일을 바꿨는데 마지막 응답에 `검증:` 줄이 없으면 한 번 막는다.

- 파일 변경 = transcript 에 Edit · MultiEdit · Write · NotebookEdit 호출, 또는 파일을 쓰는 Bash 호출이 있음
  (`2>` 리다이렉트와 /dev/null 로 가는 리다이렉트는 쓰기로 보지 않음 — 결정 2026-12-14)
- `검증:` 줄 = `검증: <명령> → <마지막 줄>` (화살표는 → 또는 ->)
- 이미 한 번 막힌 뒤(stop_hook_active)는 통과 — 무한 반복 방지
- 질문·답변만 한 세션은 막지 않는다.
- 작업 파일(T-010): 훅 입력의 `cwd` 저장소가 `feature/T-NNN-*` 가지이고 `docs/tasks/T-NNN-*.md` 가 있으면,
  파일을 바꾼 세션에서 그 파일의 "## AI 보고" 칸이 비었거나(주석 · 빈 줄만) 상태가 아직 `대기`이거나
  "## 다음 지시" 칸에 `[ ]` 항목(들여쓰지 않은 `- [ ]` 줄)이 남아 있어도 막는다.
  이유는 `검증:` 조건과 합쳐 한 번에 보여 준다. `cwd` 가 없거나 작업 파일을 못 찾으면 기존 동작만.
표준 라이브러리만 쓴다.
"""

from __future__ import annotations

import json
import re
import subprocess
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


TASK_BRANCH = re.compile(r"^feature/(T-\d+)-")
HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
STATUS_LINE = re.compile(r"^\s*-\s*상태:(.*)$", re.MULTILINE)


def _git(cwd: str, *args: str) -> str | None:
    try:
        out = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def find_task_file(cwd: str | None) -> Path | None:
    """`cwd` 저장소의 가지가 feature/T-NNN-* 이면 docs/tasks/T-NNN-*.md 를 돌려준다."""
    if not cwd or not Path(cwd).is_dir():
        return None
    branch = _git(cwd, "rev-parse", "--abbrev-ref", "HEAD")
    top = _git(cwd, "rev-parse", "--show-toplevel")
    m = TASK_BRANCH.match(branch or "")
    if not m or not top:
        return None
    found = sorted((Path(top) / "docs" / "tasks").glob(f"{m.group(1)}-*.md"))
    return found[0] if found else None


def task_status(text: str) -> str:
    """상태 줄의 첫 단어(주석 · 꾸밈 제외). 없으면 빈 문자열."""
    m = STATUS_LINE.search(HTML_COMMENT.sub("", text))
    if not m:
        return ""
    words = re.split(r"[\s—(]+", m.group(1).replace("*", "").strip(), maxsplit=1)
    return words[0] if words else ""


def report_is_empty(text: str) -> bool:
    """`## AI 보고` 칸에 주석 · 빈 줄 말고 아무것도 없으면 True(칸이 없어도 True)."""
    body = HTML_COMMENT.sub("", text)
    m = re.search(r"^##\s*AI 보고\s*$(.*?)(?=^##\s|\Z)", body, re.MULTILINE | re.DOTALL)
    return not (m and m.group(1).strip())


def open_next_items(text: str) -> int:
    """`## 다음 지시` 칸에서 아직 체크하지 않은 항목(들여쓰지 않은 `- [ ]` 줄) 수."""
    body = HTML_COMMENT.sub("", text)
    m = re.search(r"^##\s*다음 지시\s*$(.*?)(?=^##\s|\Z)", body, re.MULTILINE | re.DOTALL)
    if not m:
        return 0
    return sum(1 for line in m.group(1).splitlines() if re.match(r"^-\s*\[ \]", line))


def task_file_reasons(cwd: str | None) -> list[str]:
    path = find_task_file(cwd)
    if path is None:
        return []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    rel = f"docs/tasks/{path.name}"
    reasons = []
    if report_is_empty(text):
        reasons.append(f'작업 파일 {rel} 의 "## AI 보고" 칸이 비어 있습니다. 한 일 · 커밋 · 남은 것과 `검증:` 줄을 적으세요.')
    if task_status(text) == "대기":
        reasons.append(f"작업 파일 {rel} 의 상태가 아직 `대기` 입니다. 시작했으면 `진행`(Ready 준비가 되면 `검토`)으로 바꾸세요.")
    left = open_next_items(text)
    if left:
        reasons.append(
            f'작업 파일 {rel} 의 "## 다음 지시"에 체크하지 않은 항목이 {left}개 남았습니다. '
            "마친 항목은 [x] 로, 못 하면 AI 보고에 이유를 적고 상태를 `보류 — 이유` 로 두세요."
        )
    return reasons


def decide(data: dict) -> str | None:
    """막아야 하면 이유(여러 개면 합쳐서 한 번에), 아니면 None."""
    if data.get("stop_hook_active"):
        return None
    entries = read_transcript(data.get("transcript_path"))
    if not session_changed_files(entries):
        return None
    reasons = []
    if not VERIFY_LINE.search(last_assistant_text(data, entries)):
        reasons.append(
            "이번 세션에서 파일을 바꿨는데 마지막 응답에 `검증:` 줄이 없습니다. "
            "검사 명령(예: scripts/check.sh)을 새로 돌리고 보고 끝에 `검증: <명령> → <마지막 줄>` 을 적으세요."
        )
    cwd = data.get("cwd")
    reasons += task_file_reasons(cwd if isinstance(cwd, str) else None)
    if not reasons:
        return None
    return "\n".join(f"- {r}" for r in reasons) if len(reasons) > 1 else reasons[0]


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
