#!/usr/bin/env python3
"""relay: 상태가 정확히 `대기`인 작업 파일 하나를 집어 Claude Code 창을 띄운다(맥 전용, launchd 가 5분마다 부름).

- 읽는 곳: 이 저장소의 docs/tasks/T-NNN-*.md 만. 번호순으로 한 개만 집는다.
- 아무것도 하지 않는 경우: relay.off 파일이 있음 · 잠금 파일이 하나라도 있음 · 상태가 `진행`인 작업이 있음 (한 번에 한 작업).
- 집으면: 잠금 → `git worktree add`(origin/main 기준, 저장소 밖 폴더 · feature/T-NNN-* 가지) → 작업 파일 복사
  → Terminal 창에서 `claude "T-NNN 해"`. 권한 모드는 기본(옵션 없음). 상태를 `진행`으로 바꾸는 것은 Code 가 한다.
- 정리(사람, 병합 뒤): `scripts/relay.py --cleanup T-NNN` — worktree(강제 아님) · 잠금만 지운다. 가지는 남긴다.
- 로그: 언제 · 어떤 T · 건너뛴 이유만(작업 내용 · 비밀값 없음).
- 다른 프로젝트와 라벨 · 로그 · 잠금 · 폴더를 공유하지 않는다(모두 commerce-ops 전용 경로).
표준 라이브러리만 쓴다.
"""

from __future__ import annotations

import argparse
import datetime as dt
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
        words = re.split(r"[\s—(]+", self.status, maxsplit=1)
        return words[0] if words else ""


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


def build_launch_command(worktree: Path, task_id: str) -> list[str]:
    """Terminal 새 창에서 worktree 로 들어가 `claude "T-NNN 해"` 를 실행하는 osascript 명령. 권한 모드 옵션은 붙이지 않는다."""
    shell = f"cd {shlex.quote(str(worktree))} && claude {shlex.quote(f'{task_id} 해')}"
    applescript_str = shell.replace("\\", "\\\\").replace('"', '\\"')
    return [
        "osascript",
        "-e",
        f'tell application "Terminal" to do script "{applescript_str}"',
        "-e",
        'tell application "Terminal" to activate',
    ]


def log(cfg: Config, message: str, now: dt.datetime | None = None) -> None:
    now = now or dt.datetime.now()
    cfg.log_file.parent.mkdir(parents=True, exist_ok=True)
    with cfg.log_file.open("a", encoding="utf-8") as f:
        f.write(f"{now:%Y-%m-%d %H:%M:%S} {message}\n")


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=120)


Launcher = Callable[[list[str]], None]


def _launch(cmd: list[str]) -> None:
    subprocess.run(cmd, check=True, capture_output=True, timeout=30)


def run_once(cfg: Config, launcher: Launcher = _launch, now: dt.datetime | None = None) -> str | None:
    """한 주기. 집은 작업 번호, 아니면 None."""
    if (cfg.config_dir / "relay.off").exists():
        return None  # 꺼 둠: 아무것도 하지 않는다(로그도 남기지 않음)
    tasks = list_tasks(cfg.repo)
    waiting = [t for t in tasks if is_waiting(t)]
    if not waiting:
        return None  # 집을 것 없음: 5분마다 로그가 쌓이지 않게 조용히 끝낸다
    pick = waiting[0]
    locks = sorted(p.stem for p in cfg.state_dir.glob("T-*.lock")) if cfg.state_dir.is_dir() else []
    if locks:
        log(cfg, f"건너뜀 {pick.task_id}: 잠금 있음({', '.join(locks)})", now)
        return None
    running = [t.task_id for t in tasks if t.first_word == "진행"]
    if running:
        log(cfg, f"건너뜀 {pick.task_id}: 진행 중인 작업 있음({', '.join(running)})", now)
        return None

    # 1) 잠금(먼저 만든 쪽만 진행)
    cfg.state_dir.mkdir(parents=True, exist_ok=True)
    lock = cfg.state_dir / f"{pick.task_id}.lock"
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        log(cfg, f"건너뜀 {pick.task_id}: 잠금 있음({pick.task_id})", now)
        return None
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(f"{(now or dt.datetime.now()):%Y-%m-%d %H:%M:%S} {pick.branch}\n")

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
    dest = worktree / "docs" / "tasks" / pick.path.name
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
