"""scripts/relay.py 시험. Terminal 조작 · Code 찾기는 가짜로 바꾸고, git 은 임시 origin · 저장소로 실제로 돌린다.
경로는 모두 tmp_path 안."""

import datetime as dt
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


NEW_TAB = "501:/dev/ttys050"  # 가짜 Terminal 이 새 창을 띄우면 돌려주는 이름표 기록


class FakeTerminal:
    """TerminalPort 가짜. 부른 것을 (이름, 인자...) 로 적는다. `fail` 에 든 이름은 CalledProcessError 를 낸다."""

    def __init__(self, tabs=(), fail=(), activity=None, cwds=None):
        self.tabs = list(tabs)
        self.fail = set(fail)
        self.activity = activity or {}  # tty → 마지막 입출력 시각
        self.cwds = cwds or {}  # tty → 그 tty 프로세스들의 작업 폴더
        self.calls: list[tuple] = []

    def _do(self, name, *args):
        self.calls.append((name, *args))
        if name in self.fail:
            raise subprocess.CalledProcessError(1, name)

    def names(self) -> list[str]:
        return [c[0] for c in self.calls if c[0] != "list_tabs"]

    def list_tabs(self):
        self._do("list_tabs")
        return list(self.tabs)

    def open(self, worktree, task_id, prompt=None):
        self._do("open", worktree, prompt or f"{task_id} 해")
        return NEW_TAB

    def run_in(self, tab, worktree, prompt):
        self._do("run_in", tab, worktree, prompt)
        return True

    def bring_front(self, tab):
        self._do("bring_front", tab)

    def close(self, tab):
        self._do("close", tab)
        self.tabs.remove(tab)
        return True

    def notify(self, message):
        self._do("notify", message)

    def last_activity(self, tab):
        return self.activity.get(tab.tty)

    def cwds_on_tty(self, tty):
        return self.cwds.get(tty, [])


def no_code():
    return []


def run(cfg, terminal=None, procs=(), now=None):
    return relay.run_once(cfg, terminal or FakeTerminal(), now=now, find_code=lambda: list(procs))


def log_text(cfg) -> str:
    return cfg.log_file.read_text(encoding="utf-8") if cfg.log_file.exists() else ""


def test_picks_one_waiting_task_and_prepares_worktree(cfg):
    add_task(cfg, "T-012-demo.md", "- 상태: 대기 <!-- 대기 · 진행 · 검토 · 완료 · 보류 -->")
    term = FakeTerminal()
    assert run(cfg, term) == "T-012"
    wt = cfg.worktree_root / "T-012"
    assert git(wt, "rev-parse", "--abbrev-ref", "HEAD").strip() == "feature/T-012-demo"
    assert git(wt, "rev-parse", "HEAD") == git(cfg.repo, "rev-parse", "origin/main")
    assert (wt / "docs" / "tasks" / "T-012-demo.md").read_text(encoding="utf-8") == task_text(
        "- 상태: 대기 <!-- 대기 · 진행 · 검토 · 완료 · 보류 -->"
    )
    assert relay.read_lock(cfg.state_dir / "T-012.lock")["tab"] == NEW_TAB  # 띄운 창의 이름표 기록
    assert term.names() == ["open"] and term.calls[-1] == ("open", wt, "T-012 해")
    assert "집음 T-012" in log_text(cfg)
    # 다음 주기: 자기 잠금이 있고 이어 받을 지시가 없으므로 또 띄우지 않고, 로그도 쌓지 않는다(한 번에 한 작업)
    before = log_text(cfg)
    assert run(cfg, term) is None
    assert term.names() == ["open"]
    assert log_text(cfg) == before


def test_does_nothing_while_a_task_is_in_progress(cfg):
    add_task(cfg, "T-011-running.md", "- 상태: 진행 — 시작함")
    add_task(cfg, "T-012-next.md", "- 상태: 대기")
    term = FakeTerminal()
    assert run(cfg, term) is None
    assert term.calls == [] and not cfg.worktree_root.exists()
    assert "진행 중인 작업 있음(T-011)" in log_text(cfg)


def test_does_nothing_when_any_lock_exists(cfg):
    add_task(cfg, "T-012-next.md", "- 상태: 대기")
    cfg.state_dir.mkdir()
    (cfg.state_dir / "T-005.lock").write_text("x", encoding="utf-8")
    term = FakeTerminal()
    assert run(cfg, term) is None
    assert term.calls == []


def test_off_file_stops_everything(cfg):
    add_task(cfg, "T-012-next.md", "- 상태: 대기")
    cfg.config_dir.mkdir()
    (cfg.config_dir / "relay.off").touch()
    term = FakeTerminal()
    assert run(cfg, term) is None
    assert term.calls == [] and not cfg.state_dir.exists() and log_text(cfg) == ""


def test_picks_lowest_number_first(cfg):
    add_task(cfg, "T-100-later.md", "- 상태: 대기")
    add_task(cfg, "T-020-sooner.md", "- 상태: 대기")
    add_task(cfg, "T-003-done.md", "- 상태: 완료")
    assert run(cfg) == "T-020"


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
    assert cmd[0] == "osascript" and "custom title" not in joined  # 이름표는 제목이 아니라 잠금의 (창 id, tty) 기록
    assert "claude 'T-012 해'" in joined and "wt dir" in joined
    assert cmd[2].endswith("claude 'T-012 해'\"")  # claude 뒤에는 작업 지시만, 옵션 없음
    for risky in ("--dangerously-skip-permissions", "--permission-mode", "bypassPermissions", "acceptEdits", "--allowedTools"):
        assert risky not in joined


def test_cleanup_removes_worktree_and_lock_but_keeps_branch(cfg):
    task = add_task(cfg, "T-012-demo.md", "- 상태: 대기")
    assert run(cfg) == "T-012"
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


def started(cfg) -> tuple[Path, Path]:
    """새로 집기까지 마친 상태(메인 폴더 작업 파일은 그대로 `대기`, worktree 사본은 Code 가 진행 → 검토 로 바꾼 뒤).
    잠금에는 이름표 기록 NEW_TAB 이 있다."""
    main = add_task(cfg, "T-012-demo.md", "- 상태: 대기")
    assert run(cfg) == "T-012"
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
    term = FakeTerminal()  # 이름표 탭 없음(사람이 닫음) → 새 창
    assert run(cfg, term) == "T-012"  # 자기 잠금은 막지 않는다
    assert branches(cfg) == before  # 새 가지 · worktree 없음
    assert term.names() == ["open"]
    assert term.calls[-1] == ("open", cfg.worktree_root / "T-012", "T-012 다음 지시 해")
    wt = wt_file.read_text(encoding="utf-8")
    assert "- [ ] 일 하나" in wt and "- Code 가 쓴 보고 줄" in wt and "- 상태: 검토" in wt  # 다음 지시만 옮기고 보고는 그대로
    assert "이어 받기 T-012" in log_text(cfg)
    # 같은 지시는 두 번 넘기지 않는다
    assert run(cfg, term) is None
    assert term.names() == ["open"]


def test_resume_keeps_items_already_done_in_worktree(cfg):
    main, wt_file = started(cfg)
    wt_file.write_text(
        wt_file.read_text(encoding="utf-8").replace("## AI 보고\n", "## 다음 지시\n- [x] 일 하나\n\n## AI 보고\n"),
        encoding="utf-8",
    )
    write_next(main)  # 앱은 메인 폴더에 `[ ] 일 하나` 를 그대로 둔 채 `일 둘` 을 더함
    assert run(cfg) == "T-012"
    wt = wt_file.read_text(encoding="utf-8")
    assert "- [x] 일 하나" in wt and "- [ ] 일 둘" in wt


@pytest.mark.parametrize(
    "next_block",
    ["", "## 다음 지시\n<!-- 주석만 -->\n\n", "## 다음 지시\n- [x] 끝난 일\n  - [ ] 하위 줄은 세지 않음\n\n"],
)
def test_no_resume_without_open_items(cfg, next_block):
    main, _ = started(cfg)
    write_next(main, next_block)
    term = FakeTerminal()
    assert run(cfg, term) is None
    assert term.names() == []


def test_no_resume_when_items_already_done_in_worktree(cfg):
    main, wt_file = started(cfg)
    wt_file.write_text(
        wt_file.read_text(encoding="utf-8").replace("## AI 보고\n", "## 다음 지시\n- [x] 일 하나\n- [x] 일 둘\n\n## AI 보고\n"),
        encoding="utf-8",
    )
    write_next(main)
    assert run(cfg) is None


@pytest.mark.parametrize("blocker", ["other_lock", "other_running"])
def test_no_resume_while_other_task_locked_or_running(cfg, blocker):
    main, _ = started(cfg)
    write_next(main)
    if blocker == "other_lock":
        (cfg.state_dir / "T-005.lock").write_text("x", encoding="utf-8")
    else:
        add_task(cfg, "T-020-other.md", "- 상태: 진행")
    term = FakeTerminal()
    assert run(cfg, term) is None
    assert term.names() == []
    assert "건너뜀 T-012(이어 받기)" in log_text(cfg)


def test_no_resume_while_worktree_task_in_progress(cfg):
    main, wt_file = started(cfg)
    wt_file.write_text(task_text("- 상태: 진행"), encoding="utf-8")
    write_next(main)
    term = FakeTerminal()
    assert run(cfg, term) is None
    assert term.names() == [] and "아직 진행" in log_text(cfg)


def test_resume_only_notifies_when_window_open(cfg):  # 이름표 없는 창(T-013 이전에 띄운 창 등)에서 Code 가 돎
    main, _ = started(cfg)
    write_next(main)
    term = FakeTerminal()
    assert run(cfg, term, procs=[code_proc(cfg, "/dev/ttys004")]) == "T-012"
    assert term.names() == ["notify"]  # 새 창 없음, 열린 창에 입력도 안 함
    assert "알림만" in log_text(cfg)


def test_other_task_waits_while_one_is_locked(cfg):
    started(cfg)
    add_task(cfg, "T-013-next.md", "- 상태: 대기")
    term = FakeTerminal()
    assert run(cfg, term) is None
    assert term.names() == [] and "건너뜀 T-013: 잠금 있음(T-012)" in log_text(cfg)


def test_resume_not_blocked_by_lower_numbered_new_task(cfg):  # AI 리뷰 3차 🟡1
    main, _ = started(cfg)  # T-012 잠금
    add_task(cfg, "T-006-unblocked.md", "- 상태: 대기")  # 보류가 풀린, 번호가 더 작은 새 작업
    write_next(main)
    term = FakeTerminal()
    assert run(cfg, term) == "T-012"
    assert term.calls[-1][-1] == "T-012 다음 지시 해"
    assert not (cfg.worktree_root / "T-006").exists()  # 새 작업은 T-012 가 끝날 때까지 기다린다
    assert run(cfg, term) is None
    assert "건너뜀 T-006: 잠금 있음(T-012)" in log_text(cfg)


def test_failed_resume_is_retried_next_cycle(cfg):  # AI 리뷰 3차 🟡3
    main, _ = started(cfg)
    write_next(main)
    assert run(cfg, FakeTerminal(fail={"open"})) is None
    assert "다음 주기에 다시 시도" in log_text(cfg)
    term = FakeTerminal()
    assert run(cfg, term) == "T-012"
    assert term.names() == ["open"]


def test_failed_resume_stops_after_max_tries_and_logs_twice(cfg):  # AI 리뷰 4차 🟡
    main, _ = started(cfg)
    write_next(main)
    broken = FakeTerminal(fail={"open"})
    before = log_text(cfg).count("\n")
    for _ in range(relay.MAX_RESUME_TRIES + 3):
        assert run(cfg, broken) is None
    assert broken.names() == ["open"] * relay.MAX_RESUME_TRIES  # 그 뒤로는 시도하지 않는다
    new_log = log_text(cfg).splitlines()[before:]
    assert len(new_log) == 2 and "다시 시도" in new_log[0] and "멈춤 T-012" in new_log[1]
    # 앱이 지시를 고치면(새 해시) 다시 시도한다
    main.write_text(main.read_text(encoding="utf-8").replace("- [ ] 일 둘", "- [ ] 일 둘(고침)"), encoding="utf-8")
    assert run(cfg) == "T-012"
    assert "failed" not in relay.read_lock(cfg.state_dir / "T-012.lock")


# ---- T-013 Code 찾기 · 같은 창 이어 받기 · 끝난 창 닫기 · 중복 방지


def code_proc(cfg, tty: str, task_id: str = "T-012", pid: int = 900):
    return relay.CodeProcess(pid, tty, str((cfg.worktree_root / task_id).resolve()))


MINE = relay.Tab("501", 1, "/dev/ttys050", False, 1)  # NEW_TAB 기록과 맞는 탭(셸만 남음)
MINE_BUSY = relay.Tab("501", 1, "/dev/ttys050", True, 1)  # 같은 탭에서 Code 가 돎


@pytest.mark.parametrize(
    ("args", "is_code"),
    [
        ("claude T-013 다음 지시 해", True),  # 네이티브 설치를 PATH 로 부름(lsof 명령 이름은 버전 숫자)
        ("/Users/u/.local/share/claude/versions/2.1.348 T-012 해", True),  # 네이티브 링크 대상
        ("/Users/u/.local/bin/claude", True),
        ("node /opt/homebrew/bin/claude T-012 해", True),  # npm 설치
        ("/usr/local/bin/node /usr/local/lib/node_modules/@anthropic-ai/claude-code/cli.js", True),
        ("/Users/u/.vscode/extensions/anthropic.claude-code-2.1.346/resources/native-binary/claude --output-format x", True),
        ("/Applications/Claude.app/Contents/MacOS/Claude", False),  # 데스크톱 앱
        ("/Applications/Claude.app/Contents/Helpers/claude", False),  # .app 안의 실행 파일은 이름이 같아도 아님
        ("node /srv/app/server.js", False),  # 다른 node 프로그램
        ("node", False),
        ("-zsh", False),
        ("2.1.348", False),  # 경로 없이 버전 숫자만은 Code 로 보지 않는다
        ("/usr/bin/vim claude", False),
        ("claude-helper --x", False),
    ],
)
def test_is_code_args(args, is_code):
    assert relay.is_code_args(args) is is_code


def test_find_code_processes_reads_ps_then_lsof_for_code_pids_only(tmp_path, monkeypatch):
    wt = tmp_path / "wt" / "T-012"
    wt.mkdir(parents=True)
    root = str(wt.resolve())
    ps = (
        "  101 ttys004  claude T-012 다음 지시 해\n"  # 네이티브
        "  102 ttys005  node /usr/local/bin/claude\n"  # npm
        "  103 ??       /Applications/Claude.app/Contents/MacOS/Claude\n"
        "  104 ttys006  -zsh\n"
        "  105 ttys007  /Users/u/.local/share/claude/versions/2.1.348\n"
    )
    lsof = f"p101\nfcwd\nn{root}\np102\nfcwd\nn{root}/sub\np105\nfcwd\nn{root}-other\n"
    seen = []

    def fake_run(cmd, **kw):
        seen.append(cmd)
        out = ps if cmd[0] == "ps" else lsof
        return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")

    monkeypatch.setattr(relay.subprocess, "run", fake_run)
    procs = relay.find_code_processes()
    assert seen[1][:5] == ["lsof", "-a", "-p", "101,102,105", "-d"]  # Code 인 pid 의 cwd 만 묻는다
    assert [(p.pid, p.tty) for p in relay.code_in(procs, wt)] == [(101, "/dev/ttys004"), (102, "/dev/ttys005")]
    assert relay.code_in(procs, wt.parent / "T-099") == []


def test_parse_tabs_and_label_record_match_exactly():
    out = "501\t1\t/dev/ttys050\tfalse\t1\n77\t2\t/dev/ttys051\ttrue\t2\n이상한 줄\n"
    tabs = relay.parse_tabs(out)
    assert tabs == [MINE, relay.Tab("77", 2, "/dev/ttys051", True, 2)]
    assert relay.labeled_tab(tabs, NEW_TAB) == MINE
    for record in ("", "501:/dev/ttys051", "77:/dev/ttys050", "501:/dev/ttys050; rm", 'x":/dev/ttys050'):
        assert relay.labeled_tab(tabs, record) is None  # 창 id · tty 가 모두 같아야 relay 의 탭


def test_resume_into_labeled_tab_running_code_brings_it_front_and_notifies(cfg):  # 결정 A
    main, _ = started(cfg)
    write_next(main)
    term = FakeTerminal(tabs=[MINE_BUSY])
    assert run(cfg, term, procs=[code_proc(cfg, MINE.tty)]) == "T-012"
    assert term.names() == ["bring_front", "notify"]  # 새 창 없음 · 글자 입력 없음
    assert "이름표 창 앞으로" in log_text(cfg)


def test_resume_into_labeled_tab_with_only_shell_reruns_there(cfg):
    main, _ = started(cfg)
    write_next(main)
    term = FakeTerminal(tabs=[MINE])
    assert run(cfg, term) == "T-012"
    assert term.names() == ["run_in"]
    assert term.calls[-1] == ("run_in", MINE, cfg.worktree_root / "T-012", "T-012 다음 지시 해")


def test_resume_into_labeled_tab_busy_with_other_program_only_notifies(cfg):
    main, _ = started(cfg)
    write_next(main)
    term = FakeTerminal(tabs=[MINE_BUSY])  # Code 가 아닌 것이 돎(예: 사람이 띄운 다른 명령)
    assert run(cfg, term) == "T-012"
    assert term.names() == ["notify"]


def test_resume_without_labeled_tab_opens_new_window_and_records_it(cfg):
    main, _ = started(cfg)
    relay._update_lock(cfg, "T-012", tab=None)
    write_next(main)
    other = relay.Tab("9", 1, "/dev/ttys009", False, 1)  # 이름표 기록과 맞지 않는 창
    term = FakeTerminal(tabs=[other])
    assert run(cfg, term) == "T-012"
    assert term.names() == ["open"]
    assert relay.read_lock(cfg.state_dir / "T-012.lock")["tab"] == NEW_TAB


def test_resume_with_two_code_windows_does_not_open_and_stops_repeating(cfg):
    main, _ = started(cfg)
    write_next(main)
    procs = [code_proc(cfg, "/dev/ttys004", pid=1), code_proc(cfg, "/dev/ttys005", pid=2)]
    term = FakeTerminal(tabs=[MINE_BUSY])
    for _ in range(relay.MAX_RESUME_TRIES + 2):
        assert run(cfg, term, procs=procs) is None
    assert term.names() == ["notify"] * relay.MAX_RESUME_TRIES  # 띄우지 않고 알림만, 그 뒤로 멈춤
    assert "중복" in log_text(cfg) and "멈춤 T-012" in log_text(cfg)
    assert "handed" in relay.read_lock(cfg.state_dir / "T-012.lock")  # 처음 것 그대로(새 지시는 넘긴 것으로 적지 않음)
    assert relay.read_lock(cfg.state_dir / "T-012.lock")["handed"] != relay.section_hash(relay.next_section(main.read_text()))


NOW = dt.datetime(2026, 12, 17, 15, 0)


def finished(cfg, wt_status: str, main_status: str = "- 상태: 대기"):
    """started 뒤 worktree 작업 파일 상태를 바꾸고, 메인 폴더 상태도 바꾼다. 이름표 탭의 셸 작업 폴더는 worktree."""
    main, wt_file = started(cfg)
    wt_file.write_text(task_text(wt_status), encoding="utf-8")
    main.write_text(task_text(main_status), encoding="utf-8")
    return {MINE.tty: [str((cfg.worktree_root / "T-012").resolve())]}


def test_done_closes_only_labeled_shell_tab(cfg):
    cwds = finished(cfg, "- 상태: 검토", "- 상태: 완료")  # 병합 뒤 메인 폴더가 완료
    other_project = relay.Tab("9", 1, "/dev/ttys009", False, 1)
    unlabeled = relay.Tab("10", 1, "/dev/ttys010", False, 1)
    term = FakeTerminal(
        tabs=[MINE, other_project, unlabeled], cwds={**cwds, "/dev/ttys009": ["/x"], "/dev/ttys010": [cwds[MINE.tty][0]]}
    )
    assert run(cfg, term, now=NOW) is None
    assert term.names() == ["close"] and term.calls[-1] == ("close", MINE)
    assert term.tabs == [other_project, unlabeled]  # 이름표 없는 창 · 다른 프로젝트 창은 그대로
    assert "tab" not in relay.read_lock(cfg.state_dir / "T-012.lock")
    assert sum("닫음 T-012(완료)" in line for line in log_text(cfg).splitlines()) == 1
    assert run(cfg, term, now=NOW) is None and term.names() == ["close"]  # 기록을 지웠으므로 다시 보지 않는다


def test_done_with_code_still_running_notifies_once_and_never_closes(cfg):  # 결정 B
    cwds = finished(cfg, "- 상태: 완료")
    term = FakeTerminal(tabs=[MINE_BUSY], cwds=cwds)
    procs = [code_proc(cfg, MINE.tty)]
    for _ in range(3):
        assert run(cfg, term, procs=procs, now=NOW) is None
    [notice] = [c for c in term.calls if c[0] == "notify"]
    assert term.names() == ["notify"] and "/exit" in notice[1]
    # 사람이 /exit 하면 셸만 남은 탭을 다음 주기에 닫는다
    term.tabs = [MINE]
    assert run(cfg, term, now=NOW) is None
    assert term.names() == ["notify", "close"]


@pytest.mark.parametrize(("idle_min", "closes"), [(29, False), (30, False), (31, True)])
def test_review_closes_only_after_idle_minutes(cfg, idle_min, closes):
    cwds = finished(cfg, "- 상태: 검토")
    term = FakeTerminal(tabs=[MINE], cwds=cwds, activity={MINE.tty: NOW - dt.timedelta(minutes=idle_min)})
    assert run(cfg, term, now=NOW) is None
    assert term.names() == (["close"] if closes else [])


def test_review_idle_minutes_is_configurable(cfg):
    cwds = finished(cfg, "- 상태: 검토")
    cfg = relay.Config(**{**cfg.__dict__, "idle_close_min": 5})
    term = FakeTerminal(tabs=[MINE], cwds=cwds, activity={MINE.tty: NOW - dt.timedelta(minutes=6)})
    assert run(cfg, term, now=NOW) is None
    assert term.names() == ["close"]


@pytest.mark.parametrize(("value", "minutes"), [(None, 30), ("", 30), ("10", 10), ("0", 30), ("-5", 30), ("abc", 30)])
def test_idle_close_min_from_env(value, minutes):
    assert relay.idle_close_min_from_env(value) == minutes


@pytest.mark.parametrize(
    "case",
    ["in_progress", "review_with_open_items", "two_tabs_in_window", "shell_moved_elsewhere", "relay_off", "unknown_activity"],
)
def test_tab_is_not_closed(cfg, case):
    cwds = finished(cfg, "- 상태: 진행" if case == "in_progress" else "- 상태: 검토")
    tab = MINE
    if case == "review_with_open_items":
        wt_file = cfg.worktree_root / "T-012" / "docs" / "tasks" / "T-012-demo.md"
        wt_file.write_text(task_text("- 상태: 검토").replace("## AI 보고\n", NEXT + "## AI 보고\n"), encoding="utf-8")
    if case == "two_tabs_in_window":
        tab = relay.Tab("501", 1, "/dev/ttys050", False, 2)
    if case == "shell_moved_elsewhere":
        cwds = {MINE.tty: ["/somewhere/else"]}
    if case == "relay_off":
        cfg.config_dir.mkdir()
        (cfg.config_dir / "relay.off").touch()
    activity = {} if case == "unknown_activity" else {MINE.tty: NOW - dt.timedelta(hours=5)}
    term = FakeTerminal(tabs=[tab], cwds=cwds, activity=activity)
    assert run(cfg, term, now=NOW) is None
    assert "close" not in term.names()


def test_labeled_tab_closed_by_person_only_drops_record(cfg):
    finished(cfg, "- 상태: 완료")
    term = FakeTerminal(tabs=[relay.Tab("9", 1, "/dev/ttys009", False, 1)])
    assert run(cfg, term, now=NOW) is None
    assert term.names() == [] and "tab" not in relay.read_lock(cfg.state_dir / "T-012.lock")


def test_no_terminal_query_without_label_records(cfg):
    add_task(cfg, "T-003-done.md", "- 상태: 완료")
    term = FakeTerminal()
    assert run(cfg, term) is None
    assert term.calls == []  # 이름표 기록이 없으면 Terminal 에 묻지도 않는다


@pytest.mark.parametrize("code_running", [False, True])
def test_new_instructions_win_over_closing_in_same_cycle(cfg, code_running):  # AI 리뷰 1차 🟡4
    cwds = finished(cfg, "- 상태: 검토")  # 메인 폴더는 대기, worktree 는 검토 · 오래 입출력 없음
    write_next(cfg.repo / "docs" / "tasks" / "T-012-demo.md")  # 앱이 새 다음 지시를 씀
    tab = MINE_BUSY if code_running else MINE
    term = FakeTerminal(tabs=[tab], cwds=cwds, activity={MINE.tty: NOW - dt.timedelta(hours=5)})
    procs = [code_proc(cfg, MINE.tty)] if code_running else []
    assert run(cfg, term, procs=procs, now=NOW) == "T-012"
    # 닫거나 "끝남 /exit" 알림 없이, 같은 탭으로 이어 받는다(새 창 아님)
    assert term.names() == (["bring_front", "notify"] if code_running else ["run_in"])
    assert not any("/exit" in str(c) for c in term.calls)
