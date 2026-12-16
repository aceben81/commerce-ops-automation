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
    assert relay.run_once(cfg, launcher, window_open=lambda _: False) == "T-012"
    wt = cfg.worktree_root / "T-012"
    assert git(wt, "rev-parse", "--abbrev-ref", "HEAD").strip() == "feature/T-012-demo"
    assert git(wt, "rev-parse", "HEAD") == git(cfg.repo, "rev-parse", "origin/main")
    assert (wt / "docs" / "tasks" / "T-012-demo.md").read_text(encoding="utf-8") == task_text(
        "- 상태: 대기 <!-- 대기 · 진행 · 검토 · 완료 · 보류 -->"
    )
    assert (cfg.state_dir / "T-012.lock").exists()
    assert len(launcher.calls) == 1
    assert "집음 T-012" in log_text(cfg)
    # 다음 주기: 자기 잠금이 있고 이어 받을 지시가 없으므로 또 띄우지 않고, 로그도 쌓지 않는다(한 번에 한 작업)
    before = log_text(cfg)
    assert relay.run_once(cfg, launcher, window_open=lambda _: False) is None
    assert len(launcher.calls) == 1
    assert log_text(cfg) == before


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


# ---- 이어 받기(T-010 다음 지시 B)

NEXT = "## 다음 지시\n<!-- 앱이 쓴다 -->\n- [ ] 일 하나\n  - 하위 설명 [ ] 은 항목이 아님\n- [ ] 일 둘\n\n"


def started(cfg, launcher=None) -> tuple[Path, Path]:
    """새로 집기까지 마친 상태(메인 폴더 작업 파일은 그대로 `대기`, worktree 사본은 Code 가 진행 → 검토 로 바꾼 뒤)."""
    main = add_task(cfg, "T-012-demo.md", "- 상태: 대기")
    assert relay.run_once(cfg, launcher or FakeLauncher(), window_open=lambda _: False) == "T-012"
    wt_file = cfg.worktree_root / "T-012" / "docs" / "tasks" / "T-012-demo.md"
    wt_file.write_text(task_text("- 상태: 검토") + "- Code 가 쓴 보고 줄\n", encoding="utf-8")
    return main, wt_file


def write_next(main: Path, next_block: str = NEXT) -> None:
    text = main.read_text(encoding="utf-8")
    main.write_text(text.replace("## AI 보고\n", next_block + "## AI 보고\n"), encoding="utf-8")


def branches(cfg) -> str:
    return git(cfg.repo, "branch", "--list")


def test_resume_picks_new_instructions_without_new_branch(cfg):
    main, wt_file = started(cfg)
    before = branches(cfg)
    write_next(main)
    launcher = FakeLauncher()
    assert relay.run_once(cfg, launcher, window_open=lambda _: False) == "T-012"  # 자기 잠금은 막지 않는다
    assert branches(cfg) == before  # 새 가지 · worktree 없음
    assert len(launcher.calls) == 1
    shell = launcher.calls[0][2]
    assert "claude 'T-012 다음 지시 해'" in shell and str(cfg.worktree_root / "T-012") in shell
    for risky in ("--dangerously-skip-permissions", "--permission-mode", "bypassPermissions", "acceptEdits"):
        assert risky not in " ".join(launcher.calls[0])
    wt = wt_file.read_text(encoding="utf-8")
    assert "- [ ] 일 하나" in wt and "- Code 가 쓴 보고 줄" in wt and "- 상태: 검토" in wt  # 다음 지시만 옮기고 보고는 그대로
    assert "이어 받기 T-012" in log_text(cfg)
    # 같은 지시는 두 번 넘기지 않는다
    assert relay.run_once(cfg, launcher, window_open=lambda _: False) is None
    assert len(launcher.calls) == 1


def test_resume_keeps_items_already_done_in_worktree(cfg):
    main, wt_file = started(cfg)
    wt_file.write_text(
        wt_file.read_text(encoding="utf-8").replace("## AI 보고\n", "## 다음 지시\n- [x] 일 하나\n\n## AI 보고\n"),
        encoding="utf-8",
    )
    write_next(main)  # 앱은 메인 폴더에 `[ ] 일 하나` 를 그대로 둔 채 `일 둘` 을 더함
    assert relay.run_once(cfg, FakeLauncher(), window_open=lambda _: False) == "T-012"
    wt = wt_file.read_text(encoding="utf-8")
    assert "- [x] 일 하나" in wt and "- [ ] 일 둘" in wt


@pytest.mark.parametrize(
    "next_block",
    ["", "## 다음 지시\n<!-- 주석만 -->\n\n", "## 다음 지시\n- [x] 끝난 일\n  - [ ] 하위 줄은 세지 않음\n\n"],
)
def test_no_resume_without_open_items(cfg, next_block):
    main, _ = started(cfg)
    write_next(main, next_block)
    launcher = FakeLauncher()
    assert relay.run_once(cfg, launcher, window_open=lambda _: False) is None
    assert launcher.calls == []


def test_no_resume_when_items_already_done_in_worktree(cfg):
    main, wt_file = started(cfg)
    wt_file.write_text(
        wt_file.read_text(encoding="utf-8").replace("## AI 보고\n", "## 다음 지시\n- [x] 일 하나\n- [x] 일 둘\n\n## AI 보고\n"),
        encoding="utf-8",
    )
    write_next(main)
    assert relay.run_once(cfg, FakeLauncher(), window_open=lambda _: False) is None


@pytest.mark.parametrize("blocker", ["other_lock", "other_running"])
def test_no_resume_while_other_task_locked_or_running(cfg, blocker):
    main, _ = started(cfg)
    write_next(main)
    if blocker == "other_lock":
        (cfg.state_dir / "T-005.lock").write_text("x", encoding="utf-8")
    else:
        add_task(cfg, "T-020-other.md", "- 상태: 진행")
    launcher = FakeLauncher()
    assert relay.run_once(cfg, launcher, window_open=lambda _: False) is None
    assert launcher.calls == []
    assert "건너뜀 T-012(이어 받기)" in log_text(cfg)


def test_no_resume_while_worktree_task_in_progress(cfg):
    main, wt_file = started(cfg)
    wt_file.write_text(task_text("- 상태: 진행"), encoding="utf-8")
    write_next(main)
    launcher = FakeLauncher()
    assert relay.run_once(cfg, launcher, window_open=lambda _: False) is None
    assert launcher.calls == [] and "아직 진행" in log_text(cfg)


def test_resume_only_notifies_when_window_open(cfg):
    main, _ = started(cfg)
    write_next(main)
    launcher = FakeLauncher()
    assert relay.run_once(cfg, launcher, window_open=lambda _: True) == "T-012"
    [cmd] = launcher.calls
    assert "display notification" in cmd[2] and "do script" not in " ".join(cmd)  # 새 창 없음, 열린 창에 입력도 안 함
    assert "알림만" in log_text(cfg)


def test_other_task_waits_while_one_is_locked(cfg):
    started(cfg)
    add_task(cfg, "T-013-next.md", "- 상태: 대기")
    launcher = FakeLauncher()
    assert relay.run_once(cfg, launcher, window_open=lambda _: False) is None
    assert launcher.calls == [] and "건너뜀 T-013: 잠금 있음(T-012)" in log_text(cfg)


def test_resume_not_blocked_by_lower_numbered_new_task(cfg):  # AI 리뷰 3차 🟡1
    main, _ = started(cfg)  # T-012 잠금
    add_task(cfg, "T-006-unblocked.md", "- 상태: 대기")  # 보류가 풀린, 번호가 더 작은 새 작업
    write_next(main)
    launcher = FakeLauncher()
    assert relay.run_once(cfg, launcher, window_open=lambda _: False) == "T-012"
    assert "다음 지시 해" in launcher.calls[0][2]
    assert not (cfg.worktree_root / "T-006").exists()  # 새 작업은 T-012 가 끝날 때까지 기다린다
    assert relay.run_once(cfg, launcher, window_open=lambda _: False) is None
    assert "건너뜀 T-006: 잠금 있음(T-012)" in log_text(cfg)


def test_failed_resume_is_retried_next_cycle(cfg):  # AI 리뷰 3차 🟡3
    main, _ = started(cfg)
    write_next(main)

    def broken(cmd):
        raise subprocess.CalledProcessError(1, cmd)

    assert relay.run_once(cfg, broken, window_open=lambda _: False) is None
    assert "다음 주기에 다시 시도" in log_text(cfg)
    launcher = FakeLauncher()
    assert relay.run_once(cfg, launcher, window_open=lambda _: False) == "T-012"
    assert len(launcher.calls) == 1


def test_failed_resume_stops_after_max_tries_and_logs_twice(cfg):  # AI 리뷰 4차 🟡
    main, _ = started(cfg)
    write_next(main)
    tries = []

    def broken(cmd):
        tries.append(cmd)
        raise subprocess.CalledProcessError(1, cmd)

    before = log_text(cfg).count("\n")
    for _ in range(relay.MAX_RESUME_TRIES + 3):
        assert relay.run_once(cfg, broken, window_open=lambda _: False) is None
    assert len(tries) == relay.MAX_RESUME_TRIES  # 그 뒤로는 시도하지 않는다
    new_log = log_text(cfg).splitlines()[before:]
    assert len(new_log) == 2 and "다시 시도" in new_log[0] and "멈춤 T-012" in new_log[1]
    # 앱이 지시를 고치면(새 해시) 다시 시도한다
    main.write_text(main.read_text(encoding="utf-8").replace("- [ ] 일 둘", "- [ ] 일 둘(고침)"), encoding="utf-8")
    launcher = FakeLauncher()
    assert relay.run_once(cfg, launcher, window_open=lambda _: False) == "T-012"
    assert "failed" not in relay.read_lock(cfg.state_dir / "T-012.lock")


def test_code_running_in_reads_lsof_cwd_only(tmp_path, monkeypatch):
    wt = tmp_path / "wt" / "T-012"
    wt.mkdir(parents=True)
    root = str(wt.resolve())
    out = f"p1\nczsh\nn{root}\np2\ncclaude\nn{root}/sub\np3\ncclaude\nn{root}-other\n"

    def fake_run(cmd, **kw):
        assert cmd[:3] == ["lsof", "+c", "0"]  # 명령 이름을 자르지 않고 읽는다
        return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")

    monkeypatch.setattr(relay.subprocess, "run", fake_run)
    assert relay.code_running_in(wt) is True
    for name in ("Claude", "claude-code", "node"):  # 설치 방식에 따른 이름(AI 리뷰 3차 🟡2)
        out = f"p2\nc{name}\nn{root}\n"
        assert relay.code_running_in(wt) is True
    out = f"p1\nczsh\nn{root}\np3\ncclaude\nn{root}-other\n"  # 셸만 남았거나 다른 폴더의 claude
    assert relay.code_running_in(wt) is False
