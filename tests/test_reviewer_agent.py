"""T-009 reviewer 에이전트 — frontmatter(수정 도구 없음) · 출력 형식 · 전용 Bash 훅(허용 목록 밖 차단)."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
AGENT = ROOT / ".claude" / "agents" / "reviewer.md"
GUARD = ROOT / ".claude" / "hooks" / "reviewer_bash_guard.py"


def _frontmatter_and_body() -> tuple[dict, str]:
    text = AGENT.read_text(encoding="utf-8")
    assert text.startswith("---\n")
    head, body = text[4:].split("\n---\n", 1)
    return yaml.safe_load(head), body


def _names(value) -> set[str]:
    if isinstance(value, str):
        return {v.strip() for v in value.split(",") if v.strip()}
    return set(value or [])


# ---------- 에이전트 파일 ----------


def test_reviewer_frontmatter_has_no_edit_tools():
    fm, _ = _frontmatter_and_body()
    assert fm["name"] == "reviewer"
    assert fm["description"]
    tools = _names(fm["tools"])
    assert tools == {"Read", "Grep", "Glob", "Bash"}
    assert not tools & {"Edit", "Write", "NotebookEdit", "MultiEdit"}
    assert {"Edit", "Write", "NotebookEdit"} <= _names(fm["disallowedTools"])


def test_reviewer_bash_hook_points_to_guard():
    fm, _ = _frontmatter_and_body()
    entries = fm["hooks"]["PreToolUse"]
    bash = [e for e in entries if e["matcher"] == "Bash"]
    assert len(bash) == 1
    commands = [h["command"] for h in bash[0]["hooks"] if h["type"] == "command"]
    assert any("reviewer_bash_guard.py" in c for c in commands)
    assert GUARD.exists()


def test_reviewer_output_format_headers():
    _, body = _frontmatter_and_body()
    for header in (
        "## AI 리뷰 (reviewer 에이전트, 발견 주체: AI 자체 점검)",
        "### 요약",
        "### 문제",
        "| 심각도 | 파일:줄 | 이유 | 제안 |",
        "### 확인함",
        "### 판정",
        "문제 없음 / 수정 필요(🔴 n건, 🟡 n건)",
    ):
        assert header in body
    assert "review-ai-diff" in body
    assert "--comment" in body and "approve" in body  # approve 를 쓰지 않는다는 규칙이 적혀 있다


def test_reviewer_checks_pr_body_against_template():  # T-013: 빠진 칸은 🟡
    _, body = _frontmatter_and_body()
    template = (ROOT / ".github" / "pull_request_template.md").read_text(encoding="utf-8")
    assert ".github/pull_request_template.md" in body
    lines = body.splitlines()
    i = next(n for n, x in enumerate(lines) if "pull_request_template.md" in x)
    assert "🟡" in " ".join(lines[i : i + 2])  # 그 점검 항목(두 줄)이 🟡 로 지적한다
    for heading in ("무엇을", "AI가 만든 범위", "AI 리뷰", "check 마지막 줄", "사람이 확인한 것", "사람이 고친 것"):
        assert f"## {heading}" in template and heading in body  # 템플릿 칸과 리뷰어가 보는 칸 이름이 맞다


# ---------- 전용 Bash 훅 ----------


def guard(command, tool_name: str = "Bash") -> subprocess.CompletedProcess:
    payload = {"tool_name": tool_name, "tool_input": {"command": command}}
    return subprocess.run([sys.executable, str(GUARD)], input=json.dumps(payload), text=True, capture_output=True)


REVIEW_HEREDOC = (
    "gh pr review 5 --comment --body-file - <<'EOF'\n"
    "## AI 리뷰 (reviewer 에이전트, 발견 주체: AI 자체 점검)\n"
    "| 심각도 | 파일:줄 | 이유 | 제안 |\n"
    "| 🟡 | app/x.py:1 | `$(x)` 는 본문이라 실행 안 됨 | — |\n"
    "EOF"
)


@pytest.mark.parametrize(
    "command",
    [
        "git diff main...HEAD",
        "git diff origin/main...HEAD -- tests/",
        "git log --oneline main..HEAD",
        "git log -1 --format=%H",
        "git show 9d3fa2e",
        "git show feature/T-005-ops-automation:docs/tasks/T-005-ops-automation.md",
        "gh pr view 5 --json number,title,body,headRefOid",
        "gh pr diff 5",
        REVIEW_HEREDOC,
        "gh pr review 5 -c -F - <<'EOF'\n본문\nEOF\n",
        "pytest tests/test_ops_automation.py -q",
        ".venv/bin/pytest -q -x tests/test_reviewer_agent.py::test_guard_blocks_everything_else",
        "pytest tests/",
        "pytest",
        "scripts/check.sh",
        "./scripts/check.sh",
    ],
)
def test_guard_allows_read_comment_and_test_commands(command):
    r = guard(command)
    assert r.returncode == 0, r.stderr


@pytest.mark.parametrize(
    "command",
    [
        # 쓰기 · 상태 변경
        "git commit -m x",
        "git push origin HEAD",
        "git checkout main",
        "git -c core.pager=cat diff",
        "git diff --output=/tmp/x.patch",
        "git diff --ext-diff",
        "gh pr ready 5",
        "gh pr merge 5",
        "gh pr edit 5 --body x",
        "gh pr comment 5 --body x",
        "gh api repos/o/r/pulls/5/reviews",
        # approve · request changes · 형식 밖 review
        "gh pr review 5 --approve <<'EOF'\nok\nEOF",
        "gh pr review 5 --comment --approve --body-file - <<'EOF'\nok\nEOF",
        "gh pr review 5 --request-changes --body-file - <<'EOF'\nx\nEOF",
        "gh pr review 5 --comment --body x",
        "gh pr review --comment --body-file - <<'EOF'\nx\nEOF",
        "gh pr review 5 --comment --body-file notes.md <<'EOF'\nx\nEOF",
        "gh pr review 5 --comment --body-file - <<EOF\n$(rm -rf x)\nEOF",
        # heredoc 을 다른 명령에 · 끝 표시 뒤에 명령
        "cat <<'EOF'\nx\nEOF",
        "gh pr review 5 --comment --body-file - <<'EOF'\nx\nEOF\nrm -rf app",
        # 이어 붙이기 · 리다이렉트 · 치환
        "git diff; rm -rf app",
        "git diff && git push",
        "git diff | tee out.txt",
        "git diff > out.patch",
        "git show HEAD:app/jobs.py > app/jobs.py",
        "git log `rm x`",
        "git log $(rm x)",
        "git diff\nrm -rf app",
        # 목록 밖 명령 · 위험한 옵션
        "rm -rf app",
        'python -c \'open("x","w")\'',
        "sed -i s/a/b/ app/jobs.py",
        "cat .env",
        "pytest --junitxml=out.xml",
        "pytest -p evil_plugin",
        # pytest 인자는 허용 목록(-q · -x · tests/ 아래 경로)만 — AI 리뷰(PR #6) 지적 옵션
        "pytest --log-file=out.log",
        "pytest --debug",
        "pytest -o cache_dir=/tmp/x",
        "pytest --override-ini=cache_dir=/tmp/x",
        "pytest -c other.ini",
        "pytest --rootdir=/tmp",
        "pytest -qp evil_plugin",
        "pytest -q -k summary",
        "pytest app/jobs.py",
        "pytest tests/../app",
        "pytest /etc/passwd",
        "scripts/check.sh --fix",
        "bash scripts/check.sh",
        "",
        "git diff 'unterminated",
    ],
)
def test_guard_blocks_everything_else(command):
    r = guard(command)
    assert r.returncode == 2
    assert "[reviewer_bash_guard]" in r.stderr


def test_guard_ignores_other_tools_and_blocks_bad_input():
    assert guard("rm -rf app", tool_name="Read").returncode == 0  # Bash 만 본다(matcher 도 Bash)
    bad = subprocess.run([sys.executable, str(GUARD)], input="not json", text=True, capture_output=True)
    assert bad.returncode == 2  # 해석 못 하면 막는다
    no_cmd = subprocess.run(
        [sys.executable, str(GUARD)], input=json.dumps({"tool_name": "Bash", "tool_input": {}}), text=True, capture_output=True
    )
    assert no_cmd.returncode == 2
