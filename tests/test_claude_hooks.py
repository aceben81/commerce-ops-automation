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


def stop(tmp_path: Path, entries: list[dict], stop_hook_active: bool = False) -> dict | None:
    transcript = tmp_path / "transcript.jsonl"
    transcript.write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in entries), encoding="utf-8")
    result = run_hook(
        "require_verification.py",
        {"hook_event_name": "Stop", "transcript_path": str(transcript), "stop_hook_active": stop_hook_active},
    )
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
