"""scripts/check_names.sh · .githooks/pre-commit 시험. 목록은 임시 파일의 가짜 단어만 쓴다(실제 목록은 읽지 않는다)."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "check_names.sh"
PRE_COMMIT = ROOT / ".githooks" / "pre-commit"

# 가짜 단어(실제 이름 아님). 대소문자를 바꿔 넣어 대소문자 무시를 본다.
WORDS = ["zorblax", "Quuxbert"]

pytestmark = pytest.mark.skipif(shutil.which("bash") is None or shutil.which("git") is None, reason="bash · git 필요")


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout


def commit(repo: Path, msg: str = "c") -> None:
    git(repo, "add", "-A")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", msg)


@pytest.fixture
def env(tmp_path: Path) -> dict:
    lst = tmp_path / "cfg" / "names.txt"
    lst.parent.mkdir()
    lst.write_text("# 주석 줄은 무시\n\n" + "\n".join(WORDS) + "\n", encoding="utf-8")
    lst.chmod(0o600)
    e = {k: v for k, v in os.environ.items() if k not in ("CI", "GITHUB_ACTIONS")}
    e["NAME_DENYLIST"] = str(lst)
    return e


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    r = tmp_path / "repo"
    r.mkdir()
    git(r, "init", "-q", "-b", "main")
    (r / "ok.txt").write_text("평범한 줄\n", encoding="utf-8")
    commit(r)
    return r


def run(repo: Path, env: dict, *args: str, script: Path = SCRIPT) -> subprocess.CompletedProcess:
    return subprocess.run([str(script), *args], cwd=repo, env=env, capture_output=True, text=True, timeout=30)


def assert_no_words(result: subprocess.CompletedProcess) -> None:
    shown = (result.stdout + result.stderr).lower()
    for w in WORDS:
        assert w.lower() not in shown


def test_hit_reports_file_and_line_only(repo, env):
    (repo / "a.txt").write_text("첫 줄\n여기 ZORBLAX 가 있다\n", encoding="utf-8")  # 추적 예정(아직 add 안 함)도 본다
    result = run(repo, env)
    assert result.returncode == 1
    assert "  a.txt:2" in result.stdout.splitlines()
    assert result.stdout.splitlines()[-1] == "names: 1건"
    assert "여기" not in result.stdout  # 줄 내용도 내지 않는다
    assert_no_words(result)


def test_no_hit_passes(repo, env):
    result = run(repo, env)
    assert result.returncode == 0
    assert result.stdout.splitlines()[-1] == "names: 0건"


def test_skips_without_list(repo, env, tmp_path):
    env["NAME_DENYLIST"] = str(tmp_path / "없음.txt")
    (repo / "a.txt").write_text("zorblax\n", encoding="utf-8")
    result = run(repo, env)
    assert result.returncode == 0
    assert result.stdout.strip() == "SKIP names — 목록 없음"


def test_skips_in_ci(repo, env):
    (repo / "a.txt").write_text("zorblax\n", encoding="utf-8")
    result = run(repo, {**env, "CI": "true"})
    assert result.returncode == 0
    assert result.stdout.strip() == "SKIP names — CI에서는 돌리지 않음"
    assert_no_words(result)


def test_hides_word_in_path_and_commit_metadata(repo, env):
    (repo / "dir-quuxbert").mkdir()
    (repo / "dir-quuxbert" / "b.txt").write_text("zorblax\n", encoding="utf-8")
    commit(repo, "msg mentions Zorblax")
    for args in ((), ("--history",)):
        result = run(repo, env, *args)
        assert result.returncode == 1
        assert "(이름이 걸린 경로)" in result.stdout
        assert_no_words(result)
    assert "(커밋 메시지)" in run(repo, env, "--history").stdout


def test_history_finds_deleted_lines(repo, env):
    (repo / "c.txt").write_text("하나\nquuxbert 둘\n", encoding="utf-8")
    commit(repo)
    sha = git(repo, "rev-parse", "--short=7", "HEAD").strip()
    (repo / "c.txt").write_text("하나\n", encoding="utf-8")
    commit(repo)
    assert run(repo, env).returncode == 0  # 지금 파일에는 없다
    result = run(repo, env, "--history")
    assert result.returncode == 1
    lines = result.stdout.splitlines()
    assert f"  {sha}:c.txt:2" in lines  # 넣은 커밋
    assert sum(1 for x in lines if x.endswith(":c.txt:2")) == 2  # 넣은 커밋 + 지운 커밋
    assert_no_words(result)


def test_history_ignores_header_like_content(repo, env):
    (repo / "d.txt").write_text("++ zorblax\n", encoding="utf-8")  # diff 에서 '+++ ' 로 시작하는 내용 줄
    commit(repo)
    result = run(repo, env, "--history")
    assert "  " + git(repo, "rev-parse", "--short=7", "HEAD").strip() + ":d.txt:1" in result.stdout.splitlines()


def test_warns_when_list_permission_is_wide(repo, env):
    Path(env["NAME_DENYLIST"]).chmod(0o644)
    result = run(repo, env)
    assert result.returncode == 0
    assert "chmod 600" in result.stderr


def test_staged_checks_added_lines_only(repo, env):
    (repo / "ok.txt").write_text("평범한 줄\n새 줄 zorblax\n", encoding="utf-8")
    git(repo, "add", "ok.txt")
    result = run(repo, env, "--staged")
    assert result.returncode == 1
    assert "  ok.txt:2" in result.stdout.splitlines()
    assert_no_words(result)


def test_pre_commit_blocks_staged_name(repo, env):
    (repo / "e.txt").write_text("quuxbert\n", encoding="utf-8")
    git(repo, "add", "e.txt")
    result = run(repo, env, script=PRE_COMMIT)
    assert result.returncode == 1
    assert "e.txt:1" in result.stdout
    assert_no_words(result)


def test_pre_commit_passes_clean_stage(repo, env):
    (repo / "f.txt").write_text("깨끗한 줄\n", encoding="utf-8")
    git(repo, "add", "f.txt")
    assert run(repo, env, script=PRE_COMMIT).returncode == 0
