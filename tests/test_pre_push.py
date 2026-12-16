""".githooks/pre-push 의 gh 활성 계정 확인 시험.

gh 는 가짜 스크립트로 바꾸고, PATH 에는 필요한 도구만 둔다(gitleaks 없음 → 경고만).
"""

import shutil
import subprocess
from pathlib import Path

import pytest

PRE_PUSH = Path(__file__).resolve().parent.parent / ".githooks" / "pre-push"
BASH = shutil.which("bash")

pytestmark = pytest.mark.skipif(BASH is None, reason="bash 필요")


def run_pre_push(tmp_path: Path, gh_output: str | None) -> subprocess.CompletedProcess:
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for tool in ("sed", "head", "cat"):  # cat 은 가짜 gh 가 쓴다
        (bindir / tool).symlink_to(shutil.which(tool))
    if gh_output is not None:
        gh = bindir / "gh"
        gh.write_text(f"#!{BASH}\ncat <<'OUT'\n{gh_output}\nOUT\n", encoding="utf-8")
        gh.chmod(0o755)
    return subprocess.run(
        [BASH, str(PRE_PUSH)], input="", env={"PATH": str(bindir)}, capture_output=True, text=True, timeout=10, cwd=tmp_path
    )


def test_pre_push_passes_with_expected_account(tmp_path):
    result = run_pre_push(tmp_path, "github.com\n  ✓ Logged in to github.com account aceben81 (keyring)\n  - Active: true")
    assert result.returncode == 0, result.stderr
    assert "aceben81 확인" in result.stderr


def test_pre_push_blocks_other_account(tmp_path):
    result = run_pre_push(tmp_path, "github.com\n  ✓ Logged in to github.com account someone-else (keyring)")
    assert result.returncode == 1
    assert "someone-else" in result.stderr and "gh auth switch" in result.stderr


def test_pre_push_blocks_when_not_logged_in(tmp_path):
    result = run_pre_push(tmp_path, "You are not logged into any GitHub hosts.")
    assert result.returncode == 1
    assert "'없음'" in result.stderr


def test_pre_push_only_warns_without_gh(tmp_path):
    result = run_pre_push(tmp_path, None)
    assert result.returncode == 0
    assert "gh 가 없어" in result.stderr
