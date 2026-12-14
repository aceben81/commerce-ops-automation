"""챗봇 eval 30문항 실행.

  python scripts/eval.py                 # eval 전용 가짜 응답기(네트워크 없음, CI). 30/30 이 아니면 종료 코드 1
  python scripts/eval.py --live          # 실제 API. LLM_PROVIDER=anthropic 과 ANTHROPIC_API_KEY 가 둘 다 있어야 한다
                                         # 실행 전 예상 토큰 · 비용을 보여 주고 y 를 받아야 시작한다

결과는 화면에만 낸다(원시 응답 · 키는 파일로 남기지 않는다). 마지막 줄은 README 표에 붙일 한 줄.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from collections.abc import Callable, Mapping
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from evals.fake_responder import EvalFakeProvider  # noqa: E402
from evals.harness import NOW, Report, Row, load_questions, run_eval  # noqa: E402

# 1M 토큰당 달러(입력, 출력). claude-api 참조 2026-11-03 기준. 표에 없는 모델은 토큰 수만 보여 준다.
PRICES: dict[str, tuple[float, float]] = {
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
}
EXPECTED_OUTPUT_PER_CALL = 400  # 예상치 계산용 가정(effort low 의 짧은 답 + 생각 토큰)


def live_block_reason(env: Mapping[str, str]) -> str | None:
    """--live 를 막을 이유 한 줄. 둘 다 있으면 None(결정: 둘 중 하나라도 없으면 실행하지 않는다)."""
    provider = (env.get("LLM_PROVIDER") or "").strip().lower()
    has_key = bool((env.get("ANTHROPIC_API_KEY") or "").strip())
    if provider != "anthropic" and not has_key:
        return "--live 실행 안 함: LLM_PROVIDER=anthropic 과 ANTHROPIC_API_KEY 가 모두 없습니다."
    if provider != "anthropic":
        return f"--live 실행 안 함: LLM_PROVIDER 가 anthropic 이 아닙니다(현재 {provider or '비어 있음'})."
    if not has_key:
        return "--live 실행 안 함: ANTHROPIC_API_KEY 가 없습니다."
    return None


def print_row(row: Row) -> None:
    mark = "통과" if row.score.passed else "실패"
    tools = ",".join(row.tools_called) or "-"
    why = "" if row.score.passed else "  ← " + "; ".join(row.score.reasons)
    print(f"{row.question.id} {row.question.kind:<12} {mark}  tools={tools}  stop={row.stop}{why}")


def summary_live(report: Report) -> list[str]:
    n = report.n

    def pct(k: int) -> str:
        return f"{k}/{n} ({k / n:.0%})"

    return [
        f"도구 선택 정확도: {pct(report.tool_ok)}",
        f"답 정확도: {pct(report.answer_ok)}",
        f"둘 다 맞음: {pct(report.passed)}",
        f"평균 지연: {report.avg_latency_ms:,.0f} ms",
        f"평균 토큰(입력+출력): {report.avg_tokens:,.0f}",
        f"README: | {date.today().isoformat()} | Anthropic `{report.model}` (`--live`) "
        f"| 도구 선택 정확도 {pct(report.tool_ok)} · 답 정확도 {pct(report.answer_ok)} "
        f"| {report.avg_latency_ms:,.0f} ms | {report.avg_tokens:,.0f} |",
    ]


def summary_fake(report: Report) -> list[str]:
    return [
        f"회귀 검사 통과 {report.passed}/{report.n} (도구 {report.tool_ok}/{report.n} · 답 {report.answer_ok}/{report.n})",
        f"README: | {date.today().isoformat()} | eval 가짜 응답기 `{report.model}` | 회귀 검사 통과 {report.passed}/{report.n} "
        "| 해당 없음 | 해당 없음 |",
    ]


def estimate_live(questions, model: str, max_tokens: int, count_tokens: Callable[..., int]) -> tuple[int, int, int]:
    """(예상 입력 토큰, 예상 출력 토큰, 최대 출력 토큰).

    가짜 응답기로 문항별 호출 수 · 도구 결과를 먼저 얻고, 입력은 호출마다 (시스템+도구 정의+질문+도구 결과)로 센다
    (첫 호출에는 도구 결과가 없으므로 약간 넉넉한 값). 출력은 호출당 400 토큰 가정 · 최대는 출력 상한.
    """
    from app.assistant.prompt import SYSTEM_PROMPT
    from app.assistant.tools import TOOL_SPECS
    from evals.harness import RecordingProvider, build_demo_db

    session, settings = build_demo_db(NOW)
    from app.assistant import loop

    total_in = calls_total = 0
    try:
        for q in questions:
            rec = RecordingProvider(EvalFakeProvider())
            result = loop.run(q.question, provider=rec, session=session, settings=settings, now=NOW)
            calls = max(1, len(result.calls))
            content = q.question if not rec.tool_texts else q.question + "\n" + "\n".join(rec.tool_texts)
            per_call = count_tokens(
                model=model, system=SYSTEM_PROMPT, tools=TOOL_SPECS, messages=[{"role": "user", "content": content}]
            )
            total_in += per_call * calls
            calls_total += calls
    finally:
        session.close()
    return total_in, calls_total * EXPECTED_OUTPUT_PER_CALL, calls_total * max_tokens


def cost_line(model: str, tokens_in: int, tokens_out: int) -> str:
    price = PRICES.get(model)
    if price is None:
        return f"가격표에 없는 모델({model}) — 토큰 수만 표시"
    usd = tokens_in / 1e6 * price[0] + tokens_out / 1e6 * price[1]
    return f"약 ${usd:.2f}"


def run_live(questions, env: Mapping[str, str], ask: Callable[[str], str]) -> int:
    from app.config import get_settings
    from app.llm import get_provider

    provider = get_provider(env)
    if provider.mode != "live":  # live_block_reason 를 통과했으면 여기 오지 않는다(방어)
        print("--live 실행 안 함: 실제 공급자를 만들지 못했습니다.")
        return 2
    model = provider.model
    max_tokens = get_settings().assistant_max_tokens

    def count_tokens(**kw) -> int:
        return provider._client.messages.count_tokens(**kw).input_tokens

    tin, tout, tout_max = estimate_live(questions, model, max_tokens, count_tokens)
    print(f"모델: {model} · 문항 {len(questions)}개 × 1회 (effort {provider.effort})")
    print(f"예상 토큰: 입력 {tin:,} · 출력 {tout:,} (호출당 {EXPECTED_OUTPUT_PER_CALL} 가정) → {cost_line(model, tin, tout)}")
    print(f"최대(출력이 매번 상한 {max_tokens}일 때): 출력 {tout_max:,} → {cost_line(model, tin, tout_max)}")
    print("캐시 할인은 계산에 넣지 않았다(실제는 이보다 같거나 적다).")
    try:
        answer = ask("진행할까요? [y/N] ")
    except EOFError:
        answer = ""
    if answer.strip().lower() not in ("y", "yes"):
        print("취소했습니다. 실제 API 를 부르지 않았습니다.")
        return 1

    report = run_eval(questions, lambda: provider, on_row=print_row)
    print("\n".join(summary_live(report)))
    return 0


def main(argv: list[str] | None = None, env: Mapping[str, str] | None = None, ask: Callable[[str], str] = input) -> int:
    parser = argparse.ArgumentParser(description="챗봇 eval 30문항")
    parser.add_argument("--live", action="store_true", help="실제 API 로 실행(과금, 확인 후)")
    parser.add_argument("--min-pass", type=float, default=1.0, help="가짜 응답기 회귀 검사 기준(기본 1.0 = 30/30)")
    args = parser.parse_args(argv)
    env = os.environ if env is None else env
    logging.basicConfig(level=logging.WARNING)

    questions = load_questions()
    if args.live:
        reason = live_block_reason(env)
        if reason:
            print(reason)
            return 2
        return run_live(questions, env, ask)

    report = run_eval(questions, EvalFakeProvider, on_row=print_row)
    print("\n".join(summary_fake(report)))
    if report.passed < args.min_pass * report.n:
        print(f"EVAL_FAIL 회귀 검사 기준 {args.min_pass:g} 미달")
        return 1
    print("EVAL_PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
