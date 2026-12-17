"""Claude Code 훅(.claude/hooks/) 시험: 실제 훅처럼 stdin JSON 으로 실행해 막는 경우 · 통과하는 경우를 본다."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parent.parent / ".claude" / "hooks"


def run_hook(name: str, payload: dict) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(HOOKS / name)],
        input=json.dumps(payload, ensure_ascii=False),
        capture_output=True,
        text=True,
        timeout=10,
    )


# ---------------------------------------------------------------- guard_secrets (PreToolUse)


def guard(tool_name: str, tool_input: dict) -> subprocess.CompletedProcess:
    return run_hook("guard_secrets.py", {"hook_event_name": "PreToolUse", "tool_name": tool_name, "tool_input": tool_input})


@pytest.mark.parametrize(
    "command",
    [
        "cat .env",
        "cat ./.env.local",
        "head -n 3 .env.production",
        "grep SLACK .env",
        "less .mcp.json",
        "cat .env*",
        "python -c 'print(open(\".env\").read())'",
        "git status && cat .env",
        "sort < .env",
        "cp .env /tmp/x",
        "echo $(cat .env)",
        'git commit -m "$(cat .env)"',
        "git commit -m `head .mcp.json`",
        "head .env.local",
        "grep KEY .env.local",
    ],
)
def test_guard_blocks_bash_that_shows_secret_files(command):
    result = guard("Bash", {"command": command})
    assert result.returncode == 2
    assert "guard_secrets" in result.stderr


@pytest.mark.parametrize(
    "command",
    [
        "cat .env.example",
        "cat .mcp.json.example",
        "head -n 5 .env.example",
        "grep SLACK .env.example",
        "shasum -a 256 .env",
        "sha256sum .env .env.example",
        "git status",
        "git check-ignore -v .env",
        'git commit -m "docs: .env 틀 설명"',
        "pytest -q",
        "ls docs/",
        "echo $(git rev-parse HEAD) && shasum -a 256 .env",
    ],
)
def test_guard_allows_safe_bash(command):
    result = guard("Bash", {"command": command})
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("path", ["/repo/.env", "/repo/.env.local", "/repo/.mcp.json", ".env.test"])
def test_guard_blocks_read_of_secret_files(path):
    assert guard("Read", {"file_path": path}).returncode == 2


@pytest.mark.parametrize("path", ["/repo/.env.example", "/repo/.mcp.json.example", "/repo/app/config.py", "/repo/.envrc.md"])
def test_guard_allows_read_of_other_files(path):
    assert guard("Read", {"file_path": path}).returncode == 0


def test_guard_blocks_grep_on_secret_files():
    assert guard("Grep", {"pattern": "KEY", "path": "/repo/.env"}).returncode == 2
    assert guard("Grep", {"pattern": "KEY", "glob": ".env*"}).returncode == 2
    assert guard("Grep", {"pattern": "KEY", "path": "/repo/.env.local"}).returncode == 2


def test_guard_allows_normal_grep():
    assert guard("Grep", {"pattern": "DEMO_NOW", "path": "/repo/app"}).returncode == 0
    assert guard("Grep", {"pattern": "X", "path": "/repo/.env.example"}).returncode == 0


def test_guard_ignores_other_tools_and_bad_input():
    assert guard("Edit", {"file_path": "/repo/.env"}).returncode == 0
    result = subprocess.run([sys.executable, str(HOOKS / "guard_secrets.py")], input="not json", text=True, capture_output=True)
    assert result.returncode == 0


# ---------------------------------------------------------------- require_verification (Stop)


def tool_use(name: str, **inp) -> dict:
    return {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "tool_use", "name": name, "input": inp}]}}


def text(t: str) -> dict:
    return {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": t}]}}


def stop(tmp_path: Path, entries: list[dict], stop_hook_active: bool = False, cwd: Path | None = None) -> dict | None:
    transcript = tmp_path / "transcript.jsonl"
    transcript.write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in entries), encoding="utf-8")
    payload = {"hook_event_name": "Stop", "transcript_path": str(transcript), "stop_hook_active": stop_hook_active}
    if cwd is not None:
        payload["cwd"] = str(cwd)
    result = run_hook("require_verification.py", payload)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout) if result.stdout.strip() else None


VERIFIED = "다 했습니다.\n\n검증: scripts/check.sh → CHECK_PASS"


def test_stop_blocks_when_files_changed_without_verification(tmp_path):  # ①
    out = stop(tmp_path, [tool_use("Edit", file_path="a.py"), text("고쳤습니다.")])
    assert out is not None and out["decision"] == "block"
    assert "검증:" in out["reason"]


def test_stop_passes_when_files_changed_with_verification(tmp_path):  # ②
    assert stop(tmp_path, [tool_use("Write", file_path="a.py"), text(VERIFIED)]) is None


def test_stop_passes_when_no_files_changed(tmp_path):  # ③
    entries = [tool_use("Read", file_path="a.py"), tool_use("Bash", command="git log --oneline -3"), text("설명만 했습니다.")]
    assert stop(tmp_path, entries) is None


def test_stop_passes_on_second_stop(tmp_path):  # ④
    assert stop(tmp_path, [tool_use("Edit", file_path="a.py"), text("고쳤습니다.")], stop_hook_active=True) is None


@pytest.mark.parametrize(
    "command",
    [
        "echo hi > out.txt",
        "printf x >> log.txt",
        "sed -i '' 's/a/b/' a.py",
        "mkdir -p build",
        "git commit -m 'x'",
        "cat a | tee b.txt",
    ],
)
def test_stop_treats_writing_bash_as_file_change(tmp_path, command):
    out = stop(tmp_path, [tool_use("Bash", command=command), text("끝.")])
    assert out is not None and out["decision"] == "block"


@pytest.mark.parametrize(
    "command",
    [
        "ls missing 2> /dev/null",
        "pytest -q 2>&1 | tail -3",
        "command -v gitleaks >/dev/null 2>&1",
        "grep -r x . 2>>errors_ignored",
        "echo '1 > 0'",
    ],
)
def test_stop_ignores_stderr_and_dev_null_redirects(tmp_path, command):  # 결정(사람): 2> · /dev/null 은 쓰기 아님
    assert stop(tmp_path, [tool_use("Bash", command=command), text("확인만 했습니다.")]) is None


def test_stop_uses_last_assistant_text_only(tmp_path):
    entries = [tool_use("Edit", file_path="a.py"), text(VERIFIED), tool_use("Edit", file_path="b.py"), text("또 고쳤습니다.")]
    out = stop(tmp_path, entries)
    assert out is not None and out["decision"] == "block"


def test_stop_passes_without_transcript():
    result = run_hook("require_verification.py", {"hook_event_name": "Stop", "transcript_path": "/nonexistent.jsonl"})
    assert result.returncode == 0 and result.stdout.strip() == ""


# ---- 작업 파일(T-010): feature/T-NNN-* 가지의 docs/tasks/T-NNN-*.md 상태 · AI 보고 칸


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)


TASK_TEMPLATE = """# T-123 시험 작업

- 받는 곳: Claude Code
- 상태: {status} <!-- 대기 · 진행 · 검토 · 완료 · 보류 -->

## AI 보고
<!-- 한 일 · 커밋 · 남은 것 -->
{report}

## 사람 검토
<!-- PR에서 본 것 -->
사람이 쓴 줄
"""


def task_repo(
    tmp_path: Path, status: str = "진행", report: str = "", branch: str = "feature/T-123-demo", next_block: str = ""
) -> Path:
    repo = tmp_path / "repo"
    (repo / "docs" / "tasks").mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "--allow-empty", "-m", "init")
    if branch != "main":
        git(repo, "switch", "-q", "-c", branch)
    text = TASK_TEMPLATE.format(status=status, report=report).replace("## AI 보고\n", next_block + "## AI 보고\n")
    (repo / "docs" / "tasks" / "T-123-demo.md").write_text(text, encoding="utf-8")
    return repo


CHANGED = tool_use("Edit", file_path="a.py")


def test_stop_blocks_when_task_report_is_empty(tmp_path):
    out = stop(tmp_path, [CHANGED, text(VERIFIED)], cwd=task_repo(tmp_path, report="\n<!-- 주석만 -->\n"))
    assert out is not None and out["decision"] == "block"
    assert "AI 보고" in out["reason"] and "T-123-demo.md" in out["reason"]


def test_stop_passes_when_task_report_and_verification_present(tmp_path):
    repo = task_repo(tmp_path, report="- 한 일: 시험\n- 검증: pytest -q → 1 passed")
    assert stop(tmp_path, [CHANGED, text(VERIFIED)], cwd=repo) is None


@pytest.mark.parametrize("status", ["대기", "**대기** — 조건"])
def test_stop_blocks_when_task_status_still_waiting(tmp_path, status):
    out = stop(tmp_path, [CHANGED, text(VERIFIED)], cwd=task_repo(tmp_path, status=status, report="- 한 일"))
    assert out is not None and out["decision"] == "block"
    assert "대기" in out["reason"] and "AI 보고" not in out["reason"]


@pytest.mark.parametrize("branch", ["feature/T-999-other", "main", "fix/T-123-demo"])
def test_stop_keeps_old_behaviour_without_task_file(tmp_path, branch):
    repo = task_repo(tmp_path, status="대기", branch=branch)  # 빈 보고 · 대기지만 가지와 맞는 작업 파일이 없음
    assert stop(tmp_path, [CHANGED, text(VERIFIED)], cwd=repo) is None
    out = stop(tmp_path, [CHANGED, text("고쳤습니다.")], cwd=repo)
    assert out is not None and "검증:" in out["reason"] and "AI 보고" not in out["reason"]


def test_stop_passes_task_check_when_no_files_changed(tmp_path):
    repo = task_repo(tmp_path, status="대기")
    assert stop(tmp_path, [tool_use("Read", file_path="a.py"), text("설명만 했습니다.")], cwd=repo) is None


def test_stop_passes_task_check_on_second_stop(tmp_path):
    repo = task_repo(tmp_path, status="대기")
    assert stop(tmp_path, [CHANGED, text("고쳤습니다.")], stop_hook_active=True, cwd=repo) is None


def test_stop_shows_all_reasons_at_once(tmp_path):
    out = stop(tmp_path, [CHANGED, text("고쳤습니다.")], cwd=task_repo(tmp_path, status="대기"))
    assert out is not None and out["decision"] == "block"
    reason = out["reason"]
    assert "`검증:` 줄이 없습니다" in reason and "AI 보고" in reason and "`대기`" in reason
    assert reason.count("\n- ") == 2  # 세 이유가 한 번에(목록 세 줄)


@pytest.mark.parametrize(
    ("next_block", "blocked"),
    [
        ("## 다음 지시\n<!-- [ ] 주석 안은 세지 않음 -->\n- [x] 끝남\n- [ ] 남음\n\n", True),
        ("## 다음 지시\n- [x] 끝남\n  - [ ] 하위 설명 줄은 항목 아님\n- [X] 끝남 둘\n\n", False),
        ("", False),
    ],
)
def test_stop_blocks_when_next_instructions_left(tmp_path, next_block, blocked):
    repo = task_repo(tmp_path, report="- 한 일", next_block=next_block)
    out = stop(tmp_path, [CHANGED, text(VERIFIED)], cwd=repo)
    if blocked:
        assert out is not None and out["decision"] == "block"
        assert "다음 지시" in out["reason"] and "1개" in out["reason"]
    else:
        assert out is None


def test_stop_merges_next_instruction_reason_with_others(tmp_path):
    repo = task_repo(tmp_path, status="대기", next_block="## 다음 지시\n- [ ] 남음\n\n")
    out = stop(tmp_path, [CHANGED, text("고쳤습니다.")], cwd=repo)
    assert out is not None and out["reason"].count("\n- ") == 3  # 검증 · 보고 · 대기 · 다음 지시 네 이유가 한 번에


# ---------------------------------------------------------------- settings.json 권한(T-010)


def test_settings_ask_human_for_merge_and_deny_force_and_main_push():
    settings = json.loads((HOOKS.parent / "settings.json").read_text(encoding="utf-8"))
    perms = settings["permissions"]
    # T-013(사람 결정): push · Draft PR · Ready 는 묻지 않고 병합만 사람 승인.
    # main 직접 push 는 .githooks/pre-push 에서도 막는다.
    assert "Bash(gh pr merge:*)" in perms["ask"]
    assert {
        "Bash(git push --force:*)",
        "Bash(git push --force-with-lease:*)",
        "Bash(git push -f:*)",
        "Bash(git push origin main:*)",
        "Bash(git push origin HEAD:main:*)",
        # T-013 리뷰 3차 결정: pre-push 를 건너뛰는 push 도 막는다.
        "Bash(git push --no-verify:*)",
    } <= set(perms["deny"])
    assert not any(rule.startswith(("Bash(git push", "Bash(gh pr")) for rule in perms["allow"])
