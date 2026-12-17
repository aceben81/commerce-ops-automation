#!/usr/bin/env python3
"""relay: 상태가 정확히 `대기`인 작업 파일 하나를 집어 Claude Code 창을 띄운다(맥 전용, launchd 가 5분마다 부름).

- 읽는 곳: 이 저장소(메인 폴더)의 docs/tasks/T-NNN-*.md 만. 번호순으로 한 개만 집는다.
- 아무것도 하지 않는 경우: relay.off 파일이 있음 · 다른 작업의 잠금이 있음 · 다른 작업이 `진행` (한 번에 한 작업).
- 새로 집기(그 작업의 잠금 없음): 잠금 → `git worktree add`(origin/main 기준, 저장소 밖 폴더 · feature/T-NNN-* 가지)
  → 작업 파일 복사 → Terminal 창에서 `claude "T-NNN 해"`. 권한 모드는 기본(옵션 없음). 상태를 `진행`으로 바꾸는 것은 Code 가 한다.
- 이름표: relay 가 띄운 창의 (창 id, tty) 를 잠금 파일 `tab=` 줄에 적는다. 이 기록과 맞는 탭만 relay 의 창으로 본다
  (Terminal 의 custom title 은 Code 가 제목을 바꾸면 같이 바뀌어 이름표로 쓸 수 없다).
- 이어 받기(그 작업의 잠금 · worktree 가 있음 + 메인 폴더 작업 파일 "## 다음 지시"에 아직 넘기지 않은 `[ ]` 항목):
  새 가지 · worktree 없이, 메인 폴더의 "## 다음 지시" 칸만 worktree 작업 파일에 옮긴다(다른 칸 · worktree 쪽 `[x]` 는 그대로).
  이름표 탭에서 Code 가 돌면 그 탭을 앞으로 + 맥 알림만(글자를 넣지 않음). 이름표 탭에 셸만 남았으면 그 탭에서
  `claude "T-NNN 다음 지시 해"` 를 다시 실행. 이름표 없는 창에서 Code 가 돌면 알림만, Code 가 없으면 새 창(이름표 기록).
  그 worktree 의 Code 가 둘 이상이면 띄우지 않고 로그 + 알림(실패 횟수에 넣어 되풀이하지 않음).
  worktree 작업 파일 상태가 `진행` 이면 넘기지 않는다. 넘긴 지시 칸의 해시를 잠금 파일에 적어 같은 지시를 두 번 넘기지 않는다.
- 끝난 창 닫기(매 주기, relay.off 면 안 함): 이름표 기록이 있는 작업만. 작업 파일(worktree 쪽, 없으면 메인 폴더) 상태가 `완료`,
  또는 `검토` 이고 남은 다음 지시가 없으며 그 탭 tty 가 RELAY_IDLE_CLOSE_MIN 분(기본 30) 넘게 입출력이 없을 때.
  Code 가 아직 돌면 죽이지 않고 알림 한 번("/exit 하면 닫음"). 셸만 남은 탭은 그 창에 탭이 하나뿐이고 셸 작업 폴더가
  그 worktree 일 때만 창을 닫는다. 이름표 기록과 맞지 않는 창 · 탭은 읽기만 한다.
- 정리(사람, 병합 뒤): `scripts/relay.py --cleanup T-NNN` — worktree(강제 아님) · 잠금만 지운다. 가지는 남긴다.
- 로그: 언제 · 어떤 T · 건너뛴 이유만(작업 내용 · 비밀값 없음).
- 다른 프로젝트와 라벨 · 로그 · 잠금 · 폴더를 공유하지 않는다(모두 commerce-ops 전용 경로). Code 확인은 실행 파일 경로 · 인자로
  Code 인 프로세스만 고른 뒤 그 작업 폴더가 이 worktree 인 것만 본다.
표준 라이브러리만 쓴다.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import os
import re
import shlex
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TASK_NAME = re.compile(r"^(T-\d+)-[^/]+\.md$")
TASK_ID = re.compile(r"^T-\d+$")
HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
STATUS_LINE = re.compile(r"^\s*-\s*상태:(.*)$", re.MULTILINE)
NEXT_HEADING = "## 다음 지시"
MAX_RESUME_TRIES = 3  # 같은 다음 지시로 창 · 알림이 실패해도 다시 시도하는 최대 횟수
IDLE_CLOSE_MIN = 30  # `검토` 작업의 이름표 탭을 닫기 전에 기다리는 입출력 없는 시간(분). 환경변수 RELAY_IDLE_CLOSE_MIN
WINDOW_ID = re.compile(r"^\d+$")
TTY_PATH = re.compile(r"^/dev/ttys\d+$")
VERSIONED_CLAUDE = re.compile(r"/claude/versions/[^/]+$")
CHECK_ITEM = re.compile(r"^(\s*-\s*\[)([ xX])(\]\s*)(.*)$")


@dataclass(frozen=True)
class Config:
    repo: Path
    state_dir: Path  # 잠금 파일
    config_dir: Path  # relay.off
    log_file: Path
    worktree_root: Path
    idle_close_min: int = IDLE_CLOSE_MIN

    @classmethod
    def default(cls) -> Config:
        home = Path.home()
        return cls(
            repo=REPO,
            state_dir=home / ".local" / "state" / "commerce-ops",
            config_dir=home / ".config" / "commerce-ops",
            log_file=home / "Library" / "Logs" / "commerce-ops-relay.log",
            worktree_root=REPO.parent / "commerce-ops-wt",
            idle_close_min=idle_close_min_from_env(os.environ.get("RELAY_IDLE_CLOSE_MIN")),
        )


def idle_close_min_from_env(value: str | None) -> int:
    """RELAY_IDLE_CLOSE_MIN 값. 비었거나 1 보다 작은 정수가 아니면 기본값."""
    if value and value.strip().isdigit() and int(value) >= 1:
        return int(value)
    return IDLE_CLOSE_MIN


@dataclass(frozen=True)
class Task:
    task_id: str  # T-010
    path: Path
    status: str  # 상태 칸 전체(주석 · 꾸밈 제외)

    @property
    def number(self) -> int:
        return int(self.task_id[2:])

    @property
    def branch(self) -> str:
        return f"feature/{self.path.stem}"

    @property
    def first_word(self) -> str:
        return first_word(self.status)


def read_status(text: str) -> str:
    """상태 줄 값에서 HTML 주석 · `*` 꾸밈 · 앞뒤 공백을 뺀 것. 상태 줄이 없으면 빈 문자열."""
    m = STATUS_LINE.search(HTML_COMMENT.sub("", text))
    return m.group(1).replace("*", "").strip() if m else ""


def list_tasks(repo: Path) -> list[Task]:
    tasks = []
    for path in (repo / "docs" / "tasks").glob("T-*.md"):
        m = TASK_NAME.match(path.name)
        if not m:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        tasks.append(Task(m.group(1), path, read_status(text)))
    return sorted(tasks, key=lambda t: t.number)


def is_waiting(task: Task) -> bool:
    """정확히 `대기`(뒤에 설명 없음)만. 조건이 있는 작업은 `보류 — 이유` 로 둔다."""
    return task.status == "대기"


def first_word(status: str) -> str:
    words = re.split(r"[\s—(]+", status, maxsplit=1)
    return words[0] if words else ""


def _section_span(text: str, heading: str) -> tuple[int, int] | None:
    """`heading` 줄 다음부터 다음 `## ` 머리줄 앞까지의 글자 범위. 칸이 없으면 None."""
    m = re.search(rf"^{re.escape(heading)}[ \t]*$", text, re.MULTILINE)
    if not m:
        return None
    body_start = m.end() + 1 if m.end() < len(text) else m.end()
    nxt = re.search(r"^##\s", text[body_start:], re.MULTILINE)
    return body_start, (body_start + nxt.start()) if nxt else len(text)


def next_section(text: str) -> str:
    """ "## 다음 지시" 칸 본문(없으면 빈 문자열)."""
    span = _section_span(text, NEXT_HEADING)
    return text[span[0] : span[1]] if span else ""


def _items(body: str) -> list[tuple[bool, str]]:
    """주석을 뺀 본문의 체크 항목 (체크됨, 항목 글).
    들여쓴 하위 줄은 항목이 아니다."""
    out = []
    for line in HTML_COMMENT.sub("", body).splitlines():
        m = CHECK_ITEM.match(line)
        if m and not line.startswith((" ", "\t")):
            out.append((m.group(2) in "xX", m.group(4).strip()))
    return out


def merge_next_section(main_body: str, worktree_body: str) -> str:
    """메인 폴더의 다음 지시 칸을 기준으로, worktree 쪽에서 이미 `[x]` 인 같은 항목은 `[x]` 로 둔다."""
    done = {text for checked, text in _items(worktree_body) if checked}
    lines = []
    for line in main_body.splitlines(keepends=True):
        m = CHECK_ITEM.match(line.rstrip("\n"))
        if m and m.group(2) == " " and m.group(4).strip() in done and not line.startswith((" ", "\t")):
            line = f"{m.group(1)}x{m.group(3)}{m.group(4)}" + ("\n" if line.endswith("\n") else "")
        lines.append(line)
    return "".join(lines)


def replace_next_section(text: str, body: str) -> str:
    """`text` 의 다음 지시 칸 본문을 `body` 로 바꾼다. 칸이 없으면 "## AI 보고" 앞(없으면 끝)에 새로 넣는다."""
    if body and not body.endswith("\n"):
        body += "\n"
    span = _section_span(text, NEXT_HEADING)
    if span:
        return text[: span[0]] + body + text[span[1] :]
    block = f"{NEXT_HEADING}\n{body}\n"
    m = re.search(r"^## AI 보고[ \t]*$", text, re.MULTILINE)
    if m:
        return text[: m.start()] + block + text[m.start() :]
    return text + ("" if text.endswith("\n") else "\n") + "\n" + block


def pending_count(body: str) -> int:
    return sum(1 for checked, _ in _items(body) if not checked)


def section_hash(body: str) -> str:
    return hashlib.sha256(body.strip().encode("utf-8")).hexdigest()[:16]


def read_lock(lock: Path) -> dict[str, str]:
    """잠금 파일의 `key=value` 줄. 읽지 못하면 빈 dict."""
    try:
        lines = lock.read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}
    return dict(line.split("=", 1) for line in lines if "=" in line)


def write_lock(lock: Path, values: dict[str, str]) -> None:
    lock.write_text("".join(f"{k}={v}\n" for k, v in values.items()), encoding="utf-8")


def _as_str(value: str) -> str:
    """AppleScript 문자열 안에 넣을 수 있게 역슬래시 · 큰따옴표를 이스케이프한다."""
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _launch_shell(worktree: Path, prompt: str) -> str:
    return f"cd {shlex.quote(str(worktree))} && claude {shlex.quote(prompt)}"


LAUNCH_TAIL = """tell application "Terminal"
  activate
  set ttyName to ""
  repeat 10 times
    set ttyName to tty of t
    if ttyName is not "" then exit repeat
    delay 0.3
  end repeat
  set wid to ""
  repeat with w in windows
    try
      repeat with x in tabs of w
        if ttyName is not "" and tty of x is ttyName then set wid to (id of w) as text
      end repeat
    end try
  end repeat
end tell
return wid & (character id 9) & ttyName"""


def build_launch_command(worktree: Path, task_id: str, prompt: str | None = None) -> list[str]:
    """Terminal 새 창에서 worktree 로 들어가 `claude "<지시>"` 를 실행하고, 그 탭의 `창 id<TAB>tty` 를 돌려주는 osascript 명령.
    권한 모드 옵션은 붙이지 않는다."""
    shell = _launch_shell(worktree, prompt or f"{task_id} 해")
    return ["osascript", "-e", f'tell application "Terminal" to set t to do script "{_as_str(shell)}"', "-e", LAUNCH_TAIL]


def build_notify_command(message: str) -> list[str]:
    """맥 알림만 띄우는 명령. 열린 Code 창에 글자를 넣지 않는다."""
    return ["osascript", "-e", f'display notification "{_as_str(message)}" with title "commerce-ops relay"']


def resume_message(task_id: str) -> str:
    return f"{task_id} 다음 지시가 있습니다. 열려 있는 창에 '{task_id} 다음 지시 해' 를 입력하세요."


LIST_TABS_SCRIPT = """set sep to character id 9
set out to ""
if application "Terminal" is running then
  tell application "Terminal"
    repeat with w in windows
      try
        set wid to id of w
        set n to count of tabs of w
        repeat with i from 1 to n
          set t to tab i of w
          set out to out & wid & sep & i & sep & (tty of t) & sep & (busy of t) & sep & n & linefeed
        end repeat
      end try
    end repeat
  end tell
end if
return out"""


def _tab_script(tab: Tab, action: str) -> str:
    """이름표 기록의 창 id · tty 와 맞는 탭을 다시 찾은 뒤에만 `action` 을 한다(그 사이 바뀌었으면 "skipped")."""
    if not (WINDOW_ID.match(tab.window_id) and TTY_PATH.match(tab.tty)):
        raise ValueError("이름표 기록 형식이 아님")
    return f"""tell application "Terminal"
  set w to window id {tab.window_id}
  repeat with t in tabs of w
    if tty of t is "{tab.tty}" then
{action}
    end if
  end repeat
end tell
return "skipped\""""


@dataclass(frozen=True)
class Tab:
    window_id: str
    index: int
    tty: str  # /dev/ttysNNN
    busy: bool  # 셸 말고 다른 프로세스가 돎
    tabs_in_window: int


@dataclass(frozen=True)
class CodeProcess:
    pid: int
    tty: str  # /dev/ttysNNN, 없으면 ""
    cwd: str


def parse_tabs(out: str) -> list[Tab]:
    tabs = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) != 5 or not parts[1].isdigit() or not parts[4].isdigit():
            continue
        tabs.append(Tab(parts[0], int(parts[1]), parts[2], parts[3] == "true", int(parts[4])))
    return tabs


def parse_record(value: str) -> tuple[str, str] | None:
    """잠금 파일 `tab=<창 id>:<tty>` 값. 형식이 아니면 None(그런 기록은 아무 탭과도 맞지 않는다)."""
    wid, _, tty = value.partition(":")
    return (wid, tty) if WINDOW_ID.match(wid) and TTY_PATH.match(tty) else None


def labeled_tab(tabs: list[Tab], record: str) -> Tab | None:
    """relay 가 띄운 탭(이름표 기록과 창 id · tty 가 모두 같은 것). 없으면 None."""
    parsed = parse_record(record)
    if not parsed:
        return None
    hits = [t for t in tabs if (t.window_id, t.tty) == parsed]
    return hits[0] if len(hits) == 1 else None


class TerminalPort:
    """Terminal 조작(osascript). 시험은 같은 메서드를 가진 가짜로 바꾼다."""

    def _run(self, cmd: list[str]) -> str:
        return subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=30).stdout

    def list_tabs(self) -> list[Tab]:
        return parse_tabs(self._run(["osascript", "-e", LIST_TABS_SCRIPT]))

    def open(self, worktree: Path, task_id: str, prompt: str | None = None) -> str:
        """새 창을 띄우고 이름표 기록(`창 id:tty`)을 돌려준다. 읽지 못하면 빈 문자열."""
        wid, _, tty = self._run(build_launch_command(worktree, task_id, prompt)).strip().partition("\t")
        record = f"{wid}:{tty}"
        return record if parse_record(record) else ""

    def run_in(self, tab: Tab, worktree: Path, prompt: str) -> bool:
        """셸만 남은 이름표 탭에서 `cd <worktree> && claude "<지시>"`. 탭이 바빠졌으면 하지 않는다."""
        shell = _as_str(_launch_shell(worktree, prompt))
        action = f'      if busy of t then return "skipped"\n      do script "{shell}" in t\n      return "done"'
        return self._run(["osascript", "-e", _tab_script(tab, action)]).strip() == "done"

    def bring_front(self, tab: Tab) -> None:
        action = '      set selected of t to true\n      set index of w to 1\n      activate\n      return "done"'
        self._run(["osascript", "-e", _tab_script(tab, action)])

    def close(self, tab: Tab) -> bool:
        """그 창에 탭이 하나뿐이고 셸만 남았을 때만 창을 닫는다."""
        action = '      if busy of t or (count of tabs of w) is not 1 then return "skipped"\n      close w\n      return "done"'
        return self._run(["osascript", "-e", _tab_script(tab, action)]).strip() == "done"

    def notify(self, message: str) -> None:
        self._run(build_notify_command(message))

    def last_activity(self, tab: Tab) -> dt.datetime | None:
        """tty 장치의 마지막 입출력 시각(atime · mtime 중 늦은 것, 한국 시간 naive)."""
        try:
            st = os.stat(tab.tty)
        except OSError:
            return None
        return dt.datetime.fromtimestamp(max(st.st_atime, st.st_mtime))

    def cwds_on_tty(self, tty: str) -> list[str]:
        """그 tty 에서 도는 프로세스들의 작업 폴더."""
        if not TTY_PATH.match(tty):
            return []
        try:
            pids = self._run(["ps", "-t", tty.removeprefix("/dev/"), "-o", "pid="]).split()
            if not pids:
                return []
            out = subprocess.run(
                ["lsof", "-a", "-p", ",".join(pids), "-d", "cwd", "-Fpn"], capture_output=True, text=True, timeout=30
            ).stdout
        except (OSError, subprocess.SubprocessError):
            return []
        return list(parse_lsof_cwd(out).values())


def log(cfg: Config, message: str, now: dt.datetime | None = None) -> None:
    now = now or dt.datetime.now()
    cfg.log_file.parent.mkdir(parents=True, exist_ok=True)
    with cfg.log_file.open("a", encoding="utf-8") as f:
        f.write(f"{now:%Y-%m-%d %H:%M:%S} {message}\n")


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=120)


CodeFinder = Callable[[], list[CodeProcess]]


def is_code_args(args: str) -> bool:
    """ps 의 실행 인자가 Claude Code(CLI) 인가.

    - 첫 인자 파일 이름이 정확히 `claude`(PATH 로 부른 네이티브 · npm 설치)
    - 첫 인자가 `.../claude/versions/<버전>`(네이티브 설치 링크 대상. lsof 명령 이름은 `2.1.348` 처럼 버전만 나온다)
    - 첫 인자가 `node` 이고 둘째 인자가 `.../claude` 또는 `@anthropic-ai/claude-code/cli.*`(npm 설치)
    `.app/` 안의 실행 파일(Claude 데스크톱 앱 등)은 Code 가 아니다.
    """
    words = args.split()
    if not words or ".app/" in words[0]:
        return False
    exe = words[0]
    name = exe.rsplit("/", 1)[-1]
    if name == "claude" or VERSIONED_CLAUDE.search(exe):
        return True
    if name == "node" and len(words) > 1:
        script = words[1]
        return script.rsplit("/", 1)[-1] == "claude" or "@anthropic-ai/claude-code/cli." in script
    return False


def parse_ps(out: str) -> list[tuple[int, str, str]]:
    """`ps -axo pid=,tty=,args=` 출력 → (pid, tty(/dev/ttysNNN 또는 ""), args)."""
    rows = []
    for line in out.splitlines():
        parts = line.split(None, 2)
        if len(parts) < 3 or not parts[0].isdigit():
            continue
        tty = parts[1]
        rows.append((int(parts[0]), f"/dev/{tty}" if tty.startswith("tty") else "", parts[2]))
    return rows


def parse_lsof_cwd(out: str) -> dict[int, str]:
    """`lsof -Fpn -d cwd` 출력 → {pid: 작업 폴더}."""
    cwds: dict[int, str] = {}
    pid = None
    for line in out.splitlines():
        if line.startswith("p") and line[1:].isdigit():
            pid = int(line[1:])
        elif line.startswith("n") and pid is not None:
            cwds[pid] = line[1:]
    return cwds


def find_code_processes() -> list[CodeProcess]:
    """Code 인 프로세스(실행 파일 경로 · 인자로 고름)와 그 tty · 작업 폴더. ps · lsof 로 읽기만 한다."""
    try:
        ps = subprocess.run(["ps", "-axo", "pid=,tty=,args="], capture_output=True, text=True, timeout=30).stdout
        code = [(pid, tty) for pid, tty, args in parse_ps(ps) if is_code_args(args)]
        if not code:
            return []
        pids = ",".join(str(pid) for pid, _ in code)
        out = subprocess.run(["lsof", "-a", "-p", pids, "-d", "cwd", "-Fpn"], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    cwds = parse_lsof_cwd(out)
    return [CodeProcess(pid, tty, cwds[pid]) for pid, tty in code if pid in cwds]


def _under(path: str, worktree: Path) -> bool:
    root = str(worktree.resolve())
    return path == root or path.startswith(root + "/")


def code_in(procs: list[CodeProcess], worktree: Path) -> list[CodeProcess]:
    """이 worktree(또는 그 아래)를 작업 폴더로 둔 Code 프로세스."""
    return [p for p in procs if _under(p.cwd, worktree)]


def _now(now: dt.datetime | None) -> str:
    return f"{(now or dt.datetime.now()):%Y-%m-%d %H:%M:%S}"


def run_once(
    cfg: Config,
    terminal: TerminalPort | None = None,
    now: dt.datetime | None = None,
    find_code: CodeFinder = find_code_processes,
) -> str | None:
    """한 주기. 새로 집었거나 이어 받은 작업 번호, 아니면 None."""
    if (cfg.config_dir / "relay.off").exists():
        return None  # 꺼 둠: 아무것도 하지 않는다(로그도 남기지 않음 · 창도 닫지 않음)
    terminal = terminal or TerminalPort()
    tasks = list_tasks(cfg.repo)
    close_finished(cfg, tasks, terminal, now, find_code)
    waiting = [t for t in tasks if is_waiting(t)]
    if not waiting:
        return None  # 집을 것 없음: 5분마다 로그가 쌓이지 않게 조용히 끝낸다
    locks = set(p.stem for p in cfg.state_dir.glob("T-*.lock")) if cfg.state_dir.is_dir() else set()
    # 1) 이어 받기를 먼저 본다: 잠금이 걸린 작업은 이미 진행 중인 한 작업이므로, 번호가 더 작은 새 대기 작업에 막히지 않게 한다.
    #    자기 잠금만 있고 이어 받을 지시가 없으면 조용히 넘어간다(작업 중인 보통 상태).
    for task in waiting:
        if task.task_id not in locks or not _has_new_instructions(cfg, task):
            continue
        others = sorted(locks - {task.task_id}) + [
            t.task_id for t in tasks if t.first_word == "진행" and t.task_id != task.task_id
        ]
        if others:
            log(cfg, f"건너뜀 {task.task_id}(이어 받기): 다른 작업 {', '.join(others)}", now)
            return None
        return _resume(cfg, task, terminal, now, find_code)
    # 2) 새로 집기: 잠금 · 진행 중인 작업이 하나도 없을 때 번호가 가장 작은 것 하나.
    new = [t for t in waiting if t.task_id not in locks]
    if not new:
        return None
    pick = new[0]
    if locks:
        log(cfg, f"건너뜀 {pick.task_id}: 잠금 있음({', '.join(sorted(locks))})", now)
        return None
    running = [t.task_id for t in tasks if t.first_word == "진행"]
    if running:
        log(cfg, f"건너뜀 {pick.task_id}: 진행 중인 작업 있음({', '.join(running)})", now)
        return None
    return _start(cfg, pick, terminal, now)


def _worktree_task_file(cfg: Config, task: Task) -> Path:
    return cfg.worktree_root / task.task_id / "docs" / "tasks" / task.path.name


def _has_new_instructions(cfg: Config, task: Task) -> bool:
    """worktree 가 있고, 메인 폴더 다음 지시 칸이 아직 넘기지 않은 것이며, worktree 기준으로 `[ ]` 항목이 남아 있는가."""
    if not (cfg.worktree_root / task.task_id).is_dir():
        return False
    main_body = next_section(task.path.read_text(encoding="utf-8"))
    if not main_body.strip():
        return False
    lock_values = read_lock(cfg.state_dir / f"{task.task_id}.lock")
    current = section_hash(main_body)
    if lock_values.get("handed") == current:
        return False
    failed_hash, _, failed_count = lock_values.get("failed", "").partition(":")
    if failed_hash == current and failed_count.isdigit() and int(failed_count) >= MAX_RESUME_TRIES:
        return False  # 같은 지시로 여러 번 실패: 사람이 확인할 때까지(지시를 바꾸거나 잠금의 failed 줄을 지움) 멈춘다
    wt_file = _worktree_task_file(cfg, task)
    wt_body = next_section(wt_file.read_text(encoding="utf-8")) if wt_file.is_file() else ""
    return pending_count(merge_next_section(main_body, wt_body)) > 0


def _update_lock(cfg: Config, task_id: str, **values: str | None) -> None:
    """잠금 파일의 줄을 바꾼다. 값이 None 이면 그 줄을 지운다."""
    lock = cfg.state_dir / f"{task_id}.lock"
    current = read_lock(lock)
    for key, value in values.items():
        if value is None:
            current.pop(key, None)
        else:
            current[key] = value
    write_lock(lock, current)


def _start(cfg: Config, pick: Task, terminal: TerminalPort, now: dt.datetime | None) -> str | None:
    # 1) 잠금(먼저 만든 쪽만 진행)
    cfg.state_dir.mkdir(parents=True, exist_ok=True)
    lock = cfg.state_dir / f"{pick.task_id}.lock"
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        log(cfg, f"건너뜀 {pick.task_id}: 잠금 있음({pick.task_id})", now)
        return None
    os.close(fd)
    # 처음부터 들어 있던 다음 지시는 "T-NNN 해" 가 같이 읽으므로 넘긴 것으로 적는다.
    handed = section_hash(next_section(pick.path.read_text(encoding="utf-8")))
    write_lock(lock, {"picked": _now(now), "branch": pick.branch, "handed": handed})

    # 2) origin/main 기준 worktree · 가지. 실패하면 잠금을 남겨 다음 주기에 되풀이하지 않는다(사람이 확인 후 --cleanup).
    worktree = cfg.worktree_root / pick.task_id
    for step, args in (
        ("fetch", ("fetch", "--quiet", "origin", "main")),
        ("worktree add", ("worktree", "add", "-q", "-b", pick.branch, str(worktree), "origin/main")),
    ):
        if _git(cfg.repo, *args).returncode != 0:
            log(cfg, f"실패 {pick.task_id}: git {step} 실패 — 잠금 남김, 확인 후 scripts/relay.py --cleanup {pick.task_id}", now)
            return None

    # 3) 작업 파일 복사(main 에 아직 커밋 안 된 작업 파일도 가져가도록)
    dest = _worktree_task_file(cfg, pick)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(pick.path, dest)

    # 4) 창 띄우기 + 이름표 기록
    try:
        record = terminal.open(worktree, pick.task_id)
    except (OSError, subprocess.SubprocessError):
        log(cfg, f"실패 {pick.task_id}: 창 띄우기 실패 — 잠금 남김, worktree {worktree}", now)
        return None
    if record:
        _update_lock(cfg, pick.task_id, tab=record)
    log(cfg, f"집음 {pick.task_id}: {pick.branch} · worktree {worktree}", now)
    return pick.task_id


class _Duplicate(Exception):
    """같은 worktree 에 Code 가 둘 이상: 띄우지 않고 실패로 센다."""


def _hand_over(cfg: Config, task: Task, terminal: TerminalPort, find_code: CodeFinder) -> str:
    """이어 받기에서 창을 어떻게 다룰지 정하고 한다. 로그에 쓸 설명을 돌려준다."""
    worktree = cfg.worktree_root / task.task_id
    prompt = f"{task.task_id} 다음 지시 해"
    procs = code_in(find_code(), worktree)
    if len(procs) >= 2:
        terminal.notify(f"{task.task_id} Code 창이 {len(procs)}개 열려 있습니다. 하나만 남기고 닫아 주세요.")
        raise _Duplicate(f"Code 창 {len(procs)}개")
    tab = labeled_tab(terminal.list_tabs(), read_lock(cfg.state_dir / f"{task.task_id}.lock").get("tab", ""))
    if tab and any(p.tty == tab.tty for p in procs):
        terminal.bring_front(tab)  # 결정 A: 글자를 넣지 않고 앞으로 + 알림만
        terminal.notify(resume_message(task.task_id))
        return "이름표 창 앞으로 · 알림만"
    if procs:  # 이름표 없는 창(또는 다른 탭)에서 Code 가 돎: 새 창 없이 알림만
        terminal.notify(resume_message(task.task_id))
        return "다른 창에서 Code 가 돌아 알림만"
    if tab and not tab.busy:
        if terminal.run_in(tab, worktree, prompt):
            return "이름표 창에서 다시 실행"
        raise subprocess.SubprocessError("이름표 탭이 바뀜")
    if tab:  # 이름표 탭에서 Code 아닌 다른 프로그램이 돎: 글자를 넣지 않는다
        terminal.notify(resume_message(task.task_id))
        return "이름표 창이 다른 일 중이라 알림만"
    record = terminal.open(worktree, task.task_id, prompt)
    if record:
        _update_lock(cfg, task.task_id, tab=record)
    return f"창 띄움 · worktree {worktree}"


def _resume(cfg: Config, task: Task, terminal: TerminalPort, now: dt.datetime | None, find_code: CodeFinder) -> str | None:
    wt_file = _worktree_task_file(cfg, task)
    main_text = task.path.read_text(encoding="utf-8")
    main_body = next_section(main_text)
    if wt_file.is_file():
        wt_text = wt_file.read_text(encoding="utf-8")
        if first_word(read_status(wt_text)) == "진행":
            log(cfg, f"건너뜀 {task.task_id}(이어 받기): worktree 작업 파일이 아직 진행", now)
            return None
        # worktree 작업 파일이 기준: 다음 지시 칸만 바꾸고 AI 보고 등 나머지는 그대로 둔다.
        wt_file.write_text(replace_next_section(wt_text, merge_next_section(main_body, next_section(wt_text))), encoding="utf-8")
    else:
        wt_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(task.path, wt_file)

    try:
        how = _hand_over(cfg, task, terminal, find_code)
    except (OSError, subprocess.SubprocessError, ValueError, _Duplicate) as exc:
        # 넘긴 것으로 적지 않고 실패 횟수만 센다 → 같은 지시는 MAX_RESUME_TRIES 번까지 다음 주기에 다시 시도한다.
        # 로그는 첫 실패와 멈출 때만 남긴다(5분마다 쌓이지 않게).
        values = read_lock(cfg.state_dir / f"{task.task_id}.lock")
        current = section_hash(main_body)
        failed_hash, _, failed_count = values.get("failed", "").partition(":")
        count = (int(failed_count) if failed_hash == current and failed_count.isdigit() else 0) + 1
        _update_lock(cfg, task.task_id, failed=f"{current}:{count}")
        reason = f"중복 — {exc}" if isinstance(exc, _Duplicate) else "창 · 알림 실패"
        if count == 1:
            log(cfg, f"실패 {task.task_id}(이어 받기): {reason} — 다음 주기에 다시 시도", now)
        elif count >= MAX_RESUME_TRIES:
            log(
                cfg, f"멈춤 {task.task_id}(이어 받기): {count}번 실패 — 사람이 확인(지시를 고치거나 잠금의 failed 줄을 지움)", now
            )
        return None
    # 창 · 알림이 성공한 뒤에만 넘긴 것으로 적는다(같은 지시를 두 번 넘기지 않게).
    _update_lock(cfg, task.task_id, handed=section_hash(main_body), resumed=_now(now), failed=None, close_notified=None)
    log(cfg, f"이어 받기 {task.task_id}: {how}", now)
    return task.task_id


def _close_reason(cfg: Config, task: Task, tab: Tab, terminal: TerminalPort, now: dt.datetime) -> str | None:
    """이름표 탭을 닫아도 되는 작업 상태면 그 상태(`완료` · `검토`), 아니면 None."""
    if is_waiting(task) and _has_new_instructions(cfg, task):
        return None  # 이번 주기에 이어 받을 지시가 있으면 닫지 않는다(닫고 바로 새 창을 띄우지 않게, AI 리뷰 1차 🟡4)
    wt_file = _worktree_task_file(cfg, task)
    wt_text = wt_file.read_text(encoding="utf-8") if wt_file.is_file() else ""
    main_word = task.first_word
    word = first_word(read_status(wt_text)) if wt_text else main_word
    if "완료" in (main_word, word):
        return "완료"
    if word != "검토" or pending_count(next_section(wt_text)) > 0:
        return None
    last = terminal.last_activity(tab)
    if last is None or now - last <= dt.timedelta(minutes=cfg.idle_close_min):  # N분 "넘게" 멈춰야 닫는다
        return None
    return "검토"


def close_finished(
    cfg: Config, tasks: list[Task], terminal: TerminalPort, now: dt.datetime | None, find_code: CodeFinder
) -> None:
    """끝난 작업의 이름표 탭을 닫는다. relay 가 띄운 탭(잠금의 tab 기록과 맞는 것)만 본다. Code 는 죽이지 않는다."""
    if not cfg.state_dir.is_dir():
        return
    by_id = {t.task_id: t for t in tasks}
    recorded = []
    for lock in sorted(cfg.state_dir.glob("T-*.lock")):
        record = read_lock(lock).get("tab", "")
        if record and lock.stem in by_id:
            recorded.append((by_id[lock.stem], record))
    if not recorded:
        return  # 이름표 기록이 없으면 Terminal 도 묻지 않는다
    now = now or dt.datetime.now()
    try:
        tabs = terminal.list_tabs()
    except (OSError, subprocess.SubprocessError):
        return  # 다음 주기에 다시 본다
    procs = None
    for task, record in recorded:
        tab = labeled_tab(tabs, record)
        if tab is None:
            _update_lock(cfg, task.task_id, tab=None, close_notified=None)  # 사람이 닫음: 기록만 지운다
            continue
        reason = _close_reason(cfg, task, tab, terminal, now)
        if reason is None:
            continue
        if procs is None:
            procs = find_code()
        worktree = cfg.worktree_root / task.task_id
        code_here = [p for p in procs if p.tty == tab.tty]
        try:
            if code_here or tab.busy:
                if read_lock(cfg.state_dir / f"{task.task_id}.lock").get("close_notified") != reason:
                    terminal.notify(f"{task.task_id} 끝남({reason}) — 창에서 /exit 하면 relay 가 창을 닫습니다.")
                    _update_lock(cfg, task.task_id, close_notified=reason)
                    log(cfg, f"닫기 알림 {task.task_id}({reason}): Code 가 아직 돌아 /exit 안내만", now)
                continue
            if tab.tabs_in_window != 1 or not any(_under(c, worktree) for c in terminal.cwds_on_tty(tab.tty)):
                continue  # 탭이 여럿인 창 · 셸이 다른 폴더로 옮겨 간 탭은 닫지 않는다
            if terminal.close(tab):
                _update_lock(cfg, task.task_id, tab=None, close_notified=None)
                log(cfg, f"닫음 {task.task_id}({reason}): 이름표 창", now)
        except (OSError, subprocess.SubprocessError, ValueError):
            continue


def cleanup(cfg: Config, task_id: str) -> int:
    if not TASK_ID.match(task_id):
        print(f"작업 번호 형식이 아닙니다: {task_id} (예: T-010)", file=sys.stderr)
        return 2
    still_waiting = [t for t in list_tasks(cfg.repo) if t.task_id == task_id and is_waiting(t)]
    if still_waiting:  # 잠금을 지우면 다음 주기에 같은 작업을 또 집는다
        print(
            f"메인 폴더의 {still_waiting[0].path.name} 상태가 아직 `대기` 입니다. "
            "git pull(병합된 작업 파일 받기) 또는 상태를 바꾼 뒤 다시 정리하세요.",
            file=sys.stderr,
        )
        return 1
    worktree = cfg.worktree_root / task_id
    if worktree.exists():
        result = _git(cfg.repo, "worktree", "remove", str(worktree))  # 강제 아님: 안 올린 변경이 있으면 멈춘다
        if result.returncode != 0:
            print(f"worktree 를 지우지 못했습니다(커밋 안 한 변경?): {worktree}\n{result.stderr.strip()}", file=sys.stderr)
            return 1
    lock = cfg.state_dir / f"{task_id}.lock"
    lock.unlink(missing_ok=True)
    log(cfg, f"정리 {task_id}: worktree · 잠금 지움")
    print(f"정리 {task_id}: worktree · 잠금 지움(가지는 남김)")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cleanup", metavar="T-NNN", help="병합 뒤 그 작업의 worktree · 잠금을 지운다")
    args = parser.parse_args(argv)
    cfg = Config.default()
    if args.cleanup:
        return cleanup(cfg, args.cleanup)
    run_once(cfg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
