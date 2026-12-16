#!/usr/bin/env python3
"""relay: 상태가 정확히 `대기`인 작업 파일 하나를 집어 Claude Code 창을 띄운다(맥 전용, launchd 가 5분마다 부름).

- 읽는 곳: 이 저장소(메인 폴더)의 docs/tasks/T-NNN-*.md 만. 번호순으로 한 개만 집는다.
- 아무것도 하지 않는 경우: relay.off 파일이 있음 · 다른 작업의 잠금이 있음 · 다른 작업이 `진행` (한 번에 한 작업).
- 새로 집기(그 작업의 잠금 없음): 잠금 → `git worktree add`(origin/main 기준, 저장소 밖 폴더 · feature/T-NNN-* 가지)
  → 작업 파일 복사 → Terminal 창에서 `claude "T-NNN 해"`. 권한 모드는 기본(옵션 없음). 상태를 `진행`으로 바꾸는 것은 Code 가 한다.
- 이어 받기(그 작업의 잠금 · worktree 가 있음 + 메인 폴더 작업 파일 "## 다음 지시"에 아직 넘기지 않은 `[ ]` 항목):
  새 가지 · worktree 없이, 메인 폴더의 "## 다음 지시" 칸만 worktree 작업 파일에 옮긴다(다른 칸 · worktree 쪽 `[x]` 는 그대로).
  그 worktree 에서 Code 가 돌고 있으면 새 창 없이 맥 알림만, 아니면 `claude "T-NNN 다음 지시 해"` 창.
  worktree 작업 파일 상태가 `진행` 이면 넘기지 않는다. 넘긴 지시 칸의 해시를 잠금 파일에 적어 같은 지시를 두 번 넘기지 않는다.
- 정리(사람, 병합 뒤): `scripts/relay.py --cleanup T-NNN` — worktree(강제 아님) · 잠금만 지운다. 가지는 남긴다.
- 로그: 언제 · 어떤 T · 건너뛴 이유만(작업 내용 · 비밀값 없음).
- 다른 프로젝트와 라벨 · 로그 · 잠금 · 폴더를 공유하지 않는다(모두 commerce-ops 전용 경로). 창 확인은 이 worktree 를
  작업 폴더로 둔 프로세스만 보고, 다른 창 · 프로세스는 건드리지 않는다.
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
CHECK_ITEM = re.compile(r"^(\s*-\s*\[)([ xX])(\]\s*)(.*)$")


@dataclass(frozen=True)
class Config:
    repo: Path
    state_dir: Path  # 잠금 파일
    config_dir: Path  # relay.off
    log_file: Path
    worktree_root: Path

    @classmethod
    def default(cls) -> Config:
        home = Path.home()
        return cls(
            repo=REPO,
            state_dir=home / ".local" / "state" / "commerce-ops",
            config_dir=home / ".config" / "commerce-ops",
            log_file=home / "Library" / "Logs" / "commerce-ops-relay.log",
            worktree_root=REPO.parent / "commerce-ops-wt",
        )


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


def build_launch_command(worktree: Path, task_id: str, prompt: str | None = None) -> list[str]:
    """Terminal 새 창에서 worktree 로 들어가 `claude "<지시>"` 를 실행하는 osascript 명령. 권한 모드 옵션은 붙이지 않는다."""
    prompt = prompt or f"{task_id} 해"
    shell = f"cd {shlex.quote(str(worktree))} && claude {shlex.quote(prompt)}"
    applescript_str = shell.replace("\\", "\\\\").replace('"', '\\"')
    return [
        "osascript",
        "-e",
        f'tell application "Terminal" to do script "{applescript_str}"',
        "-e",
        'tell application "Terminal" to activate',
    ]


def build_notify_command(task_id: str) -> list[str]:
    """열린 Code 창에 지시를 직접 넣지 않고 맥 알림만 띄우는 명령."""
    msg = f"{task_id} 다음 지시가 있습니다. 열려 있는 창에 '{task_id} 다음 지시 해' 를 입력하세요."
    return ["osascript", "-e", f'display notification "{msg}" with title "commerce-ops relay"']


def log(cfg: Config, message: str, now: dt.datetime | None = None) -> None:
    now = now or dt.datetime.now()
    cfg.log_file.parent.mkdir(parents=True, exist_ok=True)
    with cfg.log_file.open("a", encoding="utf-8") as f:
        f.write(f"{now:%Y-%m-%d %H:%M:%S} {message}\n")


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=120)


Launcher = Callable[[list[str]], None]
WindowCheck = Callable[[Path], bool]


def _launch(cmd: list[str]) -> None:
    subprocess.run(cmd, check=True, capture_output=True, timeout=30)


def code_running_in(worktree: Path) -> bool:
    """이 worktree(또는 그 아래)를 작업 폴더로 둔 Code 프로세스가 있으면 True. lsof 로 읽기만 한다.

    Code 프로세스 = 명령 이름(`+c 0` 으로 잘리지 않은 전체)이 대소문자 무시 `claude` 로 시작하거나 `node`(npm 설치).
    셸(zsh 등)만 남은 창은 닫힌 것으로 본다.
    """
    try:
        out = subprocess.run(["lsof", "+c", "0", "-a", "-d", "cwd", "-Fcn"], capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return False
    root = str(worktree.resolve())
    command = ""
    for line in out.splitlines():
        if line.startswith("c"):
            command = line[1:]
        elif line.startswith("n"):
            path = line[1:]
            name = command.lower()
            if (path == root or path.startswith(root + "/")) and (name.startswith("claude") or name == "node"):
                return True
    return False


def _now(now: dt.datetime | None) -> str:
    return f"{(now or dt.datetime.now()):%Y-%m-%d %H:%M:%S}"


def run_once(
    cfg: Config,
    launcher: Launcher = _launch,
    now: dt.datetime | None = None,
    window_open: WindowCheck = code_running_in,
) -> str | None:
    """한 주기. 새로 집었거나 이어 받은 작업 번호, 아니면 None."""
    if (cfg.config_dir / "relay.off").exists():
        return None  # 꺼 둠: 아무것도 하지 않는다(로그도 남기지 않음)
    tasks = list_tasks(cfg.repo)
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
        return _resume(cfg, task, launcher, now, window_open)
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
    return _start(cfg, pick, launcher, now)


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


def _start(cfg: Config, pick: Task, launcher: Launcher, now: dt.datetime | None) -> str | None:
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

    # 4) 창 띄우기
    try:
        launcher(build_launch_command(worktree, pick.task_id))
    except (OSError, subprocess.SubprocessError):
        log(cfg, f"실패 {pick.task_id}: 창 띄우기 실패 — 잠금 남김, worktree {worktree}", now)
        return None
    log(cfg, f"집음 {pick.task_id}: {pick.branch} · worktree {worktree}", now)
    return pick.task_id


def _resume(cfg: Config, task: Task, launcher: Launcher, now: dt.datetime | None, window_open: WindowCheck) -> str | None:
    worktree = cfg.worktree_root / task.task_id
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

    prompt = f"{task.task_id} 다음 지시 해"
    try:
        if window_open(worktree):
            launcher(build_notify_command(task.task_id))
            how = "창이 열려 있어 알림만"
        else:
            launcher(build_launch_command(worktree, task.task_id, prompt))
            how = f"창 띄움 · worktree {worktree}"
    except (OSError, subprocess.SubprocessError):
        # 넘긴 것으로 적지 않고 실패 횟수만 센다 → 같은 지시는 MAX_RESUME_TRIES 번까지 다음 주기에 다시 시도한다.
        # 로그는 첫 실패와 멈출 때만 남긴다(5분마다 쌓이지 않게).
        lock = cfg.state_dir / f"{task.task_id}.lock"
        values = read_lock(lock)
        current = section_hash(main_body)
        failed_hash, _, failed_count = values.get("failed", "").partition(":")
        count = (int(failed_count) if failed_hash == current and failed_count.isdigit() else 0) + 1
        values["failed"] = f"{current}:{count}"
        write_lock(lock, values)
        if count == 1:
            log(cfg, f"실패 {task.task_id}(이어 받기): 창 · 알림 실패 — 다음 주기에 다시 시도", now)
        elif count >= MAX_RESUME_TRIES:
            log(
                cfg, f"멈춤 {task.task_id}(이어 받기): {count}번 실패 — 사람이 확인(지시를 고치거나 잠금의 failed 줄을 지움)", now
            )
        return None
    # 창 · 알림이 성공한 뒤에만 넘긴 것으로 적는다(같은 지시를 두 번 넘기지 않게).
    lock = cfg.state_dir / f"{task.task_id}.lock"
    values = read_lock(lock)
    values.update({"handed": section_hash(main_body), "resumed": _now(now)})
    values.pop("failed", None)
    write_lock(lock, values)
    log(cfg, f"이어 받기 {task.task_id}: {how}", now)
    return task.task_id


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
