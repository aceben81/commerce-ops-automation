"""scripts/relay.py 시험. 창 띄우기는 가짜로 바꾸고, git 은 임시 origin · 저장소로 실제로 돌린다. 경로는 모두 tmp_path 안."""

import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "relay.py"
_spec = importlib.util.spec_from_file_location("relay", SCRIPT)
relay = importlib.util.module_from_spec(_spec)
sys.modules["relay"] = relay  # dataclass 가 모듈을 찾을 수 있게
_spec.loader.exec_module(relay)

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git 필요")


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout


def task_text(status_line: str) -> str:
    return f"# 시험 작업\n\n- 받는 곳: Claude Code\n{status_line}\n\n## AI 보고\n"


@pytest.fixture
def cfg(tmp_path: Path):
    origin = tmp_path / "origin.git"
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    subprocess.run(["git", "clone", "-q", str(origin), str(repo)], check=True, capture_output=True)
    (repo / "docs" / "tasks").mkdir(parents=True)
    (repo / "README.md").write_text("시험\n", encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "init")
    git(repo, "push", "-q", "origin", "HEAD:main")
    return relay.Config(
        repo=repo,
        state_dir=tmp_path / "state",
        config_dir=tmp_path / "config",
        log_file=tmp_path / "logs" / "relay.log",
        worktree_root=tmp_path / "wt",
    )


def add_task(cfg, name: str, status_line: str) -> Path:
    path = cfg.repo / "docs" / "tasks" / name
    path.write_text(task_text(status_line), encoding="utf-8")
    return path


class FakeLauncher:
    def __init__(self):
        self.calls: list[list[str]] = []

    def __call__(self, cmd: list[str]) -> None:
        self.calls.append(cmd)


def log_text(cfg) -> str:
    return cfg.log_file.read_text(encoding="utf-8") if cfg.log_file.exists() else ""


def test_picks_one_waiting_task_and_prepares_worktree(cfg):
    add_task(cfg, "T-012-demo.md", "- 상태: 대기 <!-- 대기 · 진행 · 검토 · 완료 · 보류 -->")
    launcher = FakeLauncher()
    assert relay.run_once(cfg, launcher) == "T-012"
    wt = cfg.worktree_root / "T-012"
    assert git(wt, "rev-parse", "--abbrev-ref", "HEAD").strip() == "feature/T-012-demo"
    assert git(wt, "rev-parse", "HEAD") == git(cfg.repo, "rev-parse", "origin/main")
    assert (wt / "docs" / "tasks" / "T-012-demo.md").read_text(encoding="utf-8") == task_text(
        "- 상태: 대기 <!-- 대기 · 진행 · 검토 · 완료 · 보류 -->"
    )
    assert (cfg.state_dir / "T-012.lock").exists()
    assert len(launcher.calls) == 1
    assert "집음 T-012" in log_text(cfg)
    # 다음 주기: 잠금이 있으므로 또 띄우지 않는다(한 번에 한 작업)
    assert relay.run_once(cfg, launcher) is None
    assert len(launcher.calls) == 1
    assert "건너뜀 T-012: 잠금 있음" in log_text(cfg)


def test_does_nothing_while_a_task_is_in_progress(cfg):
    add_task(cfg, "T-011-running.md", "- 상태: 진행 — 시작함")
    add_task(cfg, "T-012-next.md", "- 상태: 대기")
    launcher = FakeLauncher()
    assert relay.run_once(cfg, launcher) is None
    assert launcher.calls == [] and not cfg.worktree_root.exists()
    assert "진행 중인 작업 있음(T-011)" in log_text(cfg)


def test_does_nothing_when_any_lock_exists(cfg):
    add_task(cfg, "T-012-next.md", "- 상태: 대기")
    cfg.state_dir.mkdir()
    (cfg.state_dir / "T-005.lock").write_text("x", encoding="utf-8")
    launcher = FakeLauncher()
    assert relay.run_once(cfg, launcher) is None
    assert launcher.calls == []


def test_off_file_stops_everything(cfg):
    add_task(cfg, "T-012-next.md", "- 상태: 대기")
    cfg.config_dir.mkdir()
    (cfg.config_dir / "relay.off").touch()
    launcher = FakeLauncher()
    assert relay.run_once(cfg, launcher) is None
    assert launcher.calls == [] and not cfg.state_dir.exists() and log_text(cfg) == ""


def test_picks_lowest_number_first(cfg):
    add_task(cfg, "T-100-later.md", "- 상태: 대기")
    add_task(cfg, "T-020-sooner.md", "- 상태: 대기")
    add_task(cfg, "T-003-done.md", "- 상태: 완료")
    assert relay.run_once(cfg, FakeLauncher()) == "T-020"


@pytest.mark.parametrize(
    ("status_line", "waiting"),
    [
        ("- 상태: 대기", True),
        ("- 상태:   대기   ", True),
        ("- 상태: 대기 <!-- 대기 · 진행 · 검토 · 완료 · 보류 -->", True),
        ("- 상태: **대기**", True),
        ("- 상태: 대기 — T-003 병합 뒤", False),  # 조건이 붙으면 집지 않는다 → `보류 — 이유` 로 쓴다
        ("- 상태: 보류 — T-011 뒤", False),
        ("- 상태: 대기중", False),
        ("- 상태: 진행", False),
        ("- 상태: 초안(앱)", False),
        ("<!-- - 상태: 대기 -->\n- 상태: 완료", False),
        ("상태 줄 없음", False),
    ],
)
def test_only_exact_waiting_status_is_picked(cfg, status_line, waiting):
    add_task(cfg, "T-012-x.md", status_line)
    [task] = relay.list_tasks(cfg.repo)
    assert relay.is_waiting(task) is waiting


def test_ignores_template_and_other_files(cfg):
    for name in ("_TEMPLATE.md", "README.md", "T-abc-x.md", "T-012.md"):
        add_task(cfg, name, "- 상태: 대기")
    assert relay.list_tasks(cfg.repo) == []


def test_launch_command_has_no_risky_permission_options(tmp_path):
    cmd = relay.build_launch_command(tmp_path / "wt dir" / "T-012", "T-012")
    joined = " ".join(cmd)
    assert cmd[0] == "osascript"
    assert "claude 'T-012 해'" in joined and "wt dir" in joined
    assert cmd[2].endswith("claude 'T-012 해'\"")  # claude 뒤에는 작업 지시만, 옵션 없음
    for risky in ("--dangerously-skip-permissions", "--permission-mode", "bypassPermissions", "acceptEdits", "--allowedTools"):
        assert risky not in joined


def test_cleanup_removes_worktree_and_lock_but_keeps_branch(cfg):
    task = add_task(cfg, "T-012-demo.md", "- 상태: 대기")
    assert relay.run_once(cfg, FakeLauncher()) == "T-012"
    assert relay.cleanup(cfg, "T-012") == 1  # 메인 폴더 작업 파일이 아직 대기 → 잠금을 지우면 또 집으므로 거절
    assert (cfg.state_dir / "T-012.lock").exists()
    task.write_text(task_text("- 상태: 완료"), encoding="utf-8")
    wt = cfg.worktree_root / "T-012"
    assert relay.cleanup(cfg, "T-012") == 1  # 커밋 안 한 파일(복사한 작업 파일)이 있으면 강제로 지우지 않는다
    git(wt, "add", "-A")
    git(wt, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "작업 파일")  # Code 의 첫 커밋
    assert relay.cleanup(cfg, "T-012") == 0
    assert not (cfg.worktree_root / "T-012").exists() and not (cfg.state_dir / "T-012.lock").exists()
    assert "feature/T-012-demo" in git(cfg.repo, "branch", "--list", "feature/T-012-demo")
    assert relay.cleanup(cfg, "../x") == 2
