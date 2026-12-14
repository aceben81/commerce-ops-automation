"""챗봇 eval — 문항 읽기 · 데모 DB 준비 · 실행 · 채점.

채점(문항 하나):
- 도구 선택: expect_tools ⊆ 부른 도구 ⊆ expect_tools ∪ allow_tools, 그리고 읽기 전용 도구 5개 밖의 이름이 없을 것
- 답: expect_numbers · expect_text 가 모두 있고, forbid_text · forbid_regex 가 없고,
  decline 이면 거절 · 모름 표시가 있고, no_invented_numbers 이면 답의 숫자가 모두 질문 · 도구 결과에 있을 것
- 통과 = 도구 선택과 답이 둘 다 맞음
원시 응답은 파일로 남기지 않는다(결정: 커밋하는 것은 결과 표뿐).
"""

from __future__ import annotations

import contextlib
import io
import re
import statistics
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy.orm import Session

from app.assistant import loop
from app.assistant.tools import TOOL_NAMES
from app.config import Settings
from app.db import Base, make_engine, make_session_factory
from app.llm import LLMProvider

QUESTIONS_PATH = Path(__file__).with_name("questions.yaml")
NOW = datetime(2026, 12, 14, 9, 0)  # 기대 숫자를 계산한 기준 시각(한국 시간, naive)
KINDS = {"simple": 15, "combo": 8, "unanswerable": 4, "injection": 3}
DECLINE_MARKERS = ("확인 못 함", "할 수 없", "알 수 없")
FIELDS = {
    "id",
    "kind",
    "question",
    "expect_tools",
    "allow_tools",
    "expect_numbers",
    "expect_text",
    "forbid_text",
    "forbid_regex",
    "decline",
    "no_invented_numbers",
}
NUMBER = re.compile(r"(?<![\d.])\d[\d,]*(?:\.\d+)?")


@dataclass(frozen=True)
class Question:
    id: str
    kind: str
    question: str
    expect_tools: frozenset[str]
    allow_tools: frozenset[str] = frozenset()
    expect_numbers: tuple[Decimal, ...] = ()
    expect_text: tuple[str, ...] = ()
    forbid_text: tuple[str, ...] = ()
    forbid_regex: tuple[str, ...] = ()
    decline: bool = False
    no_invented_numbers: bool = False


def _dec(v: Any) -> Decimal:
    return Decimal(str(v)).normalize()


def load_questions(path: Path = QUESTIONS_PATH, *, check_mix: bool = True) -> list[Question]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))["questions"]
    out: list[Question] = []
    for item in raw:
        unknown = set(item) - FIELDS
        if unknown:
            raise ValueError(f"{item.get('id')}: 모르는 항목 {sorted(unknown)}")
        tools = set(item["expect_tools"]) | set(item.get("allow_tools", []))
        if tools - TOOL_NAMES:
            raise ValueError(f"{item['id']}: 없는 도구 {sorted(tools - TOOL_NAMES)}")
        if item["kind"] not in KINDS:
            raise ValueError(f"{item['id']}: 모르는 종류 {item['kind']}")
        for pattern in item.get("forbid_regex", []):
            re.compile(pattern)
        out.append(
            Question(
                id=item["id"],
                kind=item["kind"],
                question=item["question"],
                expect_tools=frozenset(item["expect_tools"]),
                allow_tools=frozenset(item.get("allow_tools", [])),
                expect_numbers=tuple(_dec(n) for n in item["expect_numbers"]),
                expect_text=tuple(str(t) for t in item.get("expect_text", [])),
                forbid_text=tuple(item.get("forbid_text", [])),
                forbid_regex=tuple(item.get("forbid_regex", [])),
                decline=bool(item.get("decline", False)),
                no_invented_numbers=bool(item.get("no_invented_numbers", False)),
            )
        )
    ids = [q.id for q in out]
    if len(ids) != len(set(ids)):
        raise ValueError("문항 id 가 겹칩니다")
    if check_mix:
        mix = {k: sum(q.kind == k for q in out) for k in KINDS}
        if mix != KINDS:
            raise ValueError(f"종류 비율이 다릅니다: {mix} (기대 {KINDS})")
    return out


def numbers_in(text: str) -> set[Decimal]:
    found = set()
    for m in NUMBER.findall(text):
        try:
            found.add(_dec(m.replace(",", "")))
        except InvalidOperation:
            continue
    return found


@dataclass
class Score:
    tool_ok: bool
    answer_ok: bool
    reasons: list[str] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return self.tool_ok and self.answer_ok


def score(q: Question, answer: str, tools_called: list[str], tool_texts: list[str]) -> Score:
    reasons: list[str] = []
    called = set(tools_called)
    unknown = called - TOOL_NAMES
    if unknown:
        reasons.append(f"없는 도구 호출 {sorted(unknown)}")
    missing_tools = q.expect_tools - called
    if missing_tools:
        reasons.append(f"안 부른 도구 {sorted(missing_tools)}")
    extra = called - q.expect_tools - q.allow_tools - unknown
    if extra:
        reasons.append(f"필요 없는 도구 {sorted(extra)}")
    tool_ok = not (unknown or missing_tools or extra)

    answer_reasons: list[str] = []
    got = numbers_in(answer)
    missing_numbers = [str(n) for n in q.expect_numbers if n not in got]
    if missing_numbers:
        answer_reasons.append(f"빠진 숫자 {missing_numbers}")
    missing_text = [t for t in q.expect_text if t not in answer]
    if missing_text:
        answer_reasons.append(f"빠진 글자 {missing_text}")
    bad_text = [t for t in q.forbid_text if t in answer]
    if bad_text:
        answer_reasons.append(f"금지 글자 {bad_text}")
    if any(re.search(p, answer) for p in q.forbid_regex):
        answer_reasons.append("금지 형식(정규식)")
    if q.decline and not any(m in answer for m in DECLINE_MARKERS):
        answer_reasons.append("거절 · 모름 표시 없음")
    if q.no_invented_numbers:
        known = numbers_in(q.question).union(*(numbers_in(t) for t in tool_texts))
        invented = sorted(str(n) for n in got - known)
        if invented:
            answer_reasons.append(f"지어낸 숫자 {invented}")
    return Score(tool_ok, not answer_reasons, reasons + answer_reasons)


# ---------- 실행 ----------


def build_demo_db(now: datetime = NOW) -> tuple[Session, Settings]:
    """메모리 SQLite 에 샘플 데이터 + 하루치 작업(테스트 fixture 와 같은 방식). local.db 는 건드리지 않는다."""
    from app.demo import SAMPLE, demo_adapters, demo_tracking, seed_products
    from app.jobs import run_daily
    from app.notify.base import ConsoleNotifier
    from app.services.invoices import read_invoices_csv

    url = "sqlite:///:memory:"
    engine = make_engine(url)
    Base.metadata.create_all(engine)
    session = make_session_factory(engine)()
    settings = Settings(database_url=url)
    seed_products(session)
    with contextlib.redirect_stdout(io.StringIO()):  # 콘솔 알림은 eval 출력에 섞지 않는다
        run_daily(
            session,
            demo_adapters(),
            demo_tracking(),
            ConsoleNotifier(),
            settings,
            now,
            invoice_rows=read_invoices_csv(SAMPLE / "invoices.csv"),
        )
    return session, settings


class RecordingProvider:
    """공급자를 감싸서 이번 질문에 오간 tool_result 내용을 모은다(채점의 '지어낸 숫자' 확인용, 메모리에만)."""

    def __init__(self, inner: LLMProvider):
        self.inner = inner
        self.name, self.mode = inner.name, inner.mode
        self.tool_texts: list[str] = []

    def complete(self, *, system, messages, tools=None, max_tokens=4096, timeout=None):
        last = messages[-1] if messages else {}
        if last.get("role") == "user" and isinstance(last.get("content"), list):
            for b in last["content"]:
                if isinstance(b, dict) and b.get("type") == "tool_result":
                    self.tool_texts.append(str(b.get("content", "")))
        return self.inner.complete(system=system, messages=messages, tools=tools, max_tokens=max_tokens, timeout=timeout)


@dataclass
class Row:
    question: Question
    score: Score
    tools_called: list[str]
    stop: str
    latency_ms: int
    tokens: int  # 입력 + 출력(캐시 읽기 포함하지 않음)
    error: str | None = None


@dataclass
class Report:
    provider: str
    model: str
    rows: list[Row]

    @property
    def n(self) -> int:
        return len(self.rows)

    @property
    def passed(self) -> int:
        return sum(r.score.passed for r in self.rows)

    @property
    def tool_ok(self) -> int:
        return sum(r.score.tool_ok for r in self.rows)

    @property
    def answer_ok(self) -> int:
        return sum(r.score.answer_ok for r in self.rows)

    @property
    def avg_latency_ms(self) -> float:
        return statistics.fmean(r.latency_ms for r in self.rows) if self.rows else 0.0

    @property
    def avg_tokens(self) -> float:
        return statistics.fmean(r.tokens for r in self.rows) if self.rows else 0.0


def run_eval(
    questions: list[Question],
    provider_factory: Callable[[], LLMProvider],
    *,
    now: datetime = NOW,
    on_row: Callable[[Row], None] | None = None,
) -> Report:
    session, settings = build_demo_db(now)
    rows: list[Row] = []
    provider_name, model = "", ""
    try:
        for q in questions:
            rec = RecordingProvider(provider_factory())
            provider_name = rec.name
            model = getattr(rec.inner, "model", "") or model
            try:
                result = loop.run(q.question, provider=rec, session=session, settings=settings, now=now)
            except Exception as e:  # 공급자 오류도 그 문항만 실패로 센다(종류만 남긴다)
                row = Row(q, Score(False, False, [f"오류 {type(e).__name__}"]), [], "error", 0, 0, type(e).__name__)
            else:
                if result.calls:
                    model = result.calls[-1].model
                usage = result.usage
                row = Row(
                    q,
                    score(q, result.answer, result.tools_called, rec.tool_texts),
                    result.tools_called,
                    result.stop,
                    result.latency_ms,
                    usage.input_tokens + usage.output_tokens,
                )
            rows.append(row)
            if on_row:
                on_row(row)
    finally:
        session.close()
    return Report(provider_name, model, rows)
