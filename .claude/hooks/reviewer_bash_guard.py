#!/usr/bin/env python3
"""reviewer 에이전트 전용 PreToolUse 훅(Bash): 허용 목록 밖의 명령을 모두 막는다.

`.claude/agents/reviewer.md` 의 frontmatter 에서만 부른다(메인 대화에는 걸리지 않는다).
서브에이전트의 `tools` 는 Bash 를 명령 단위로 좁힐 수 없고, auto 모드에서는 `permissionMode` 도 무시되므로
이 훅이 reviewer 의 실제 차단 장치다.

허용(이것만):
- git diff · git log · git show            (--output · --ext-diff 등 파일을 쓰거나 외부 프로그램을 부르는 옵션 제외)
- gh pr view · gh pr diff                  (읽기)
- gh pr review <번호> --comment --body-file - <<'EOF' … EOF   (코멘트 하나. approve · request changes 금지)
- pytest · .venv/bin/pytest                (🔴 재현용, 사람 결정. 인자는 허용 목록만: -q · -x · tests/ 아래 경로 · 경로::시험이름.
                                            그 밖의 인자는 모두 막는다(-k · -o · -c · -p · --log-file · --debug · -qp 묶음 등))
- scripts/check.sh · ./scripts/check.sh    (🔴 재현용, 사람 결정. 인자 없이)

막는 것: 명령 이어 붙이기 · 리다이렉트 · 명령 치환(; & | < > ` $ 줄바꿈), 위 목록 밖의 모든 명령.
해석할 수 없는 입력도 막는다(fail closed). 막을 때는 exit 2 + stderr 이유. 표준 라이브러리만 쓴다.
"""

from __future__ import annotations

import json
import re
import shlex
import sys

FORBIDDEN_CHARS = set(";&|<>`$\n\r")
HEREDOC_RE = re.compile(r"^(?P<cmd>[^\n]*?)\s*<<\s*'(?P<tag>[A-Za-z_][A-Za-z0-9_]*)'\s*$")

GIT_SUBCOMMANDS = {"diff", "log", "show"}
GIT_BAD_ARG_PREFIXES = ("--output", "--ext-diff", "--textconv", "-o")
PYTEST_HEADS = {"pytest", ".venv/bin/pytest"}
PYTEST_FLAGS = {"-q", "-x"}
CHECK_SCRIPTS = {"scripts/check.sh", "./scripts/check.sh"}
REVIEW_FLAGS = {"--comment", "-c", "--body-file", "-F", "-"}


def _words(command: str) -> list[str] | None:
    if any(c in FORBIDDEN_CHARS for c in command):
        return None
    try:
        words = shlex.split(command)
    except ValueError:
        return None
    return words or None


def _review_ok(words: list[str]) -> str | None:
    """gh pr review <번호> --comment --body-file - 만. 이유(막을 때) 또는 None."""
    args = words[3:]
    numbers = [a for a in args if a.isdigit()]
    flags = [a for a in args if not a.isdigit()]
    if len(numbers) != 1:
        return "gh pr review 는 PR 번호 하나를 적어야 합니다."
    if not set(flags) <= REVIEW_FLAGS:
        return "gh pr review 는 --comment --body-file - 만 쓸 수 있습니다(approve · request changes 금지)."
    if not ({"--comment", "-c"} & set(flags)) or not ({"--body-file", "-F"} & set(flags)) or "-" not in flags:
        return "gh pr review 는 --comment --body-file - (본문은 heredoc) 형태만 됩니다."
    return None


def _pytest_arg_ok(arg: str) -> bool:
    """-q · -x, 또는 tests/ 아래 경로(::시험이름 붙어도 됨). '..' 로 밖에 나가는 경로는 막는다."""
    if arg in PYTEST_FLAGS:
        return True
    path = arg.split("::", 1)[0]
    return path.startswith("tests/") and ".." not in path.split("/")


def _simple_reason(words: list[str]) -> str | None:
    head = words[0]
    if head == "git":
        if len(words) < 2 or words[1] not in GIT_SUBCOMMANDS:
            return "git 은 diff · log · show 만 쓸 수 있습니다."
        if any(a.startswith(GIT_BAD_ARG_PREFIXES) for a in words[2:]):
            return "git 의 파일 쓰기 · 외부 프로그램 옵션은 쓸 수 없습니다."
        return None
    if head == "gh":
        if words[1:3] in (["pr", "view"], ["pr", "diff"]):
            return None
        if words[1:3] == ["pr", "review"]:
            return "gh pr review 는 heredoc 본문 형태(--body-file - <<'EOF')로만 씁니다."
        return "gh 는 pr view · pr diff · pr review --comment 만 쓸 수 있습니다."
    if head in PYTEST_HEADS:
        if not all(_pytest_arg_ok(a) for a in words[1:]):
            return "pytest 는 -q · -x · tests/ 아래 경로(::시험이름)만 인자로 쓸 수 있습니다."
        return None
    if head in CHECK_SCRIPTS:
        return None if len(words) == 1 else "scripts/check.sh 는 인자 없이만 씁니다."
    return f"reviewer 는 '{head}' 명령을 쓸 수 없습니다."


def reason(command: str) -> str | None:
    """막을 이유. 허용이면 None."""
    command = command.strip()
    if not command:
        return "빈 명령입니다."
    first, _, rest = command.partition("\n")
    m = HEREDOC_RE.match(first)
    if m:
        lines = rest.split("\n")
        while lines and not lines[-1].strip():
            lines.pop()
        if not lines or lines[-1].strip() != m.group("tag") or any(ln.strip() == m.group("tag") for ln in lines[:-1]):
            return "heredoc 끝 표시가 마지막 줄에 한 번만 있어야 합니다."
        words = _words(m.group("cmd"))
        if words is None or words[:3] != ["gh", "pr", "review"]:
            return "heredoc 은 gh pr review 본문에만 쓸 수 있습니다."
        return _review_ok(words)
    words = _words(command)
    if words is None:
        return "명령 이어 붙이기 · 리다이렉트 · 명령 치환은 쓸 수 없습니다."
    return _simple_reason(words)


def main() -> int:
    try:
        data = json.loads(sys.stdin.read())
    except ValueError:
        print("[reviewer_bash_guard] 입력을 해석할 수 없어 막습니다.", file=sys.stderr)
        return 2
    if not isinstance(data, dict) or data.get("tool_name") != "Bash":
        return 0
    command = (data.get("tool_input") or {}).get("command")
    if not isinstance(command, str):
        print("[reviewer_bash_guard] 명령이 없어 막습니다.", file=sys.stderr)
        return 2
    why = reason(command)
    if why:
        print(f"[reviewer_bash_guard] {why} reviewer 는 읽기 · 코멘트 · 시험 실행만 합니다.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
