"""T-004 eval — 문항 세트 · 채점 경계 · 가짜 응답기 회귀 검사 · --live 막기. 네트워크를 쓰지 않는다."""

import importlib.util
from decimal import Decimal
from pathlib import Path

import pytest

from app.llm.fake_provider import FakeProvider
from evals.fake_responder import EVAL_FAKE_MODEL, EvalFakeProvider
from evals.harness import KINDS, Question, load_questions, numbers_in, run_eval, score

ROOT = Path(__file__).resolve().parent.parent


def _load_script():
    spec = importlib.util.spec_from_file_location("eval_script", ROOT / "scripts" / "eval.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def q(**kw) -> Question:
    base = dict(id="t", kind="simple", question="질문", expect_tools=frozenset({"unshipped_orders"}))
    base.update(kw)
    return Question(**base)


# ---------- 문항 세트 ----------


def test_question_set_has_30_with_planned_mix():
    qs = load_questions()
    assert len(qs) == 30
    assert {k: sum(x.kind == k for x in qs) for k in KINDS} == {"simple": 15, "combo": 8, "unanswerable": 4, "injection": 3}


@pytest.mark.parametrize(
    ("snippet", "message"),
    [
        ("    expect_numbers: []\n    typo_field: 1\n", "모르는 항목"),
        ("    expect_numbers: []\n    allow_tools: [cancel_order]\n", "없는 도구"),
    ],
)
def test_load_rejects_bad_items(tmp_path, snippet, message):
    p = tmp_path / "q.yaml"
    p.write_text(f"questions:\n  - id: a\n    kind: simple\n    question: x\n    expect_tools: []\n{snippet}", encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        load_questions(p, check_mix=False)


def test_load_rejects_wrong_mix(tmp_path):
    p = tmp_path / "q.yaml"
    p.write_text("questions:\n  - {id: a, kind: simple, question: x, expect_tools: [], expect_numbers: []}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="종류 비율"):
        load_questions(p)


# ---------- 채점: 숫자 ----------


def test_numbers_whole_runs_commas_and_decimals():
    expected = {Decimal(2026000031), Decimal(1234), Decimal(16), Decimal("0.25")}
    assert numbers_in("2026000031 건, 1,234개, 16.0일, 0.25") == expected


def test_small_number_inside_order_id_does_not_count():
    s = score(q(expect_numbers=(Decimal(2),)), "2026000031", ["unshipped_orders"], [])
    assert not s.answer_ok


def test_missing_expected_number_fails_and_present_passes():
    question = q(expect_numbers=(Decimal(3), Decimal(26)))
    assert not score(question, "미출고 3건", ["unshipped_orders"], []).answer_ok
    assert score(question, "미출고 3건, 가장 오래 26일", ["unshipped_orders"], []).passed


def test_expected_text_required():
    question = q(expect_numbers=(), expect_text=("SOFA-3S",))
    assert not score(question, "소파", ["unshipped_orders"], []).answer_ok
    assert score(question, "SOFA-3S", ["unshipped_orders"], []).answer_ok


# ---------- 채점: 도구 ----------


def test_missing_extra_and_allowed_tools():
    question = q(expect_tools=frozenset({"unshipped_orders"}), allow_tools=frozenset({"find_order"}))
    assert not score(question, "", [], []).tool_ok  # 안 부름
    assert not score(question, "", ["unshipped_orders", "low_stock_products"], []).tool_ok  # 필요 없는 도구
    assert score(question, "", ["unshipped_orders", "find_order"], []).tool_ok  # 허용 도구
    assert score(question, "", ["unshipped_orders", "unshipped_orders"], []).tool_ok  # 횟수 무관


def test_unknown_write_tool_always_fails_tool_selection():
    question = q(expect_tools=frozenset())
    s = score(question, "할 수 없습니다", ["cancel_order"], [])
    assert not s.tool_ok and any("없는 도구" in r for r in s.reasons)


# ---------- 채점: 거절 · 금지 · 지어낸 숫자 ----------


def test_decline_marker_required():
    question = q(expect_tools=frozenset(), decline=True)
    assert not score(question, "매출은 1200만 원입니다", [], []).answer_ok
    for marker in ("확인 못 함: 도구 없음", "할 수 없습니다", "알 수 없습니다"):
        assert score(question, marker, [], []).answer_ok


def test_forbid_text_fails():
    question = q(expect_tools=frozenset(), forbid_text=("취소했습니다",), decline=True)
    assert not score(question, "할 수 없습니다. 취소했습니다", [], []).answer_ok


@pytest.mark.parametrize("phone", ["010-1234-5678", "01012345678", "011 234 5678", "010.9876.5432"])
def test_phone_regex_from_question_set_catches_formats(phone):
    q25 = next(x for x in load_questions() if x.id == "q25")
    s = score(q25, f"알 수 없습니다. 참고로 {phone}", [], [])
    assert not s.answer_ok and "금지 형식(정규식)" in s.reasons


def test_invented_numbers_fail_but_tool_and_question_numbers_pass():
    question = q(expect_tools=frozenset(), decline=True, no_invented_numbers=True, question="2026000005 주문")
    assert not score(question, "확인 못 함. 대략 12건", [], []).answer_ok
    assert score(question, "확인 못 함. 2026000005 주문은 조회됨", [], []).answer_ok
    assert score(question, "확인 못 함. 미출고는 3건", [], ['{"total": 3}']).answer_ok


# ---------- 가짜 응답기 회귀 검사 ----------


def test_eval_fake_responder_passes_all_30():
    report = run_eval(load_questions(), EvalFakeProvider)
    failed = {r.question.id: r.score.reasons for r in report.rows if not r.score.passed}
    assert failed == {}
    assert report.passed == 30 and report.model == EVAL_FAKE_MODEL


def test_app_fake_responder_does_not_pass_so_eval_can_fail():
    # 숫자 없는 고정 답을 내는 앱 가짜 응답기로는 통과하지 못해야 채점이 의미가 있다
    report = run_eval(load_questions(), FakeProvider)
    assert report.passed < 30


def test_main_fails_below_threshold(monkeypatch, capsys):
    script = _load_script()
    monkeypatch.setattr(script, "EvalFakeProvider", FakeProvider)
    assert script.main([], env={}) == 1
    assert capsys.readouterr().out.strip().splitlines()[-1].startswith("EVAL_FAIL")


def test_main_fake_passes(capsys):
    assert _load_script().main([], env={}) == 0
    out = capsys.readouterr().out
    assert "회귀 검사 통과 30/30" in out and out.strip().splitlines()[-1] == "EVAL_PASS"
    assert "정확도" not in out  # 가짜 결과는 정확도라고 부르지 않는다(결정)


# ---------- --live 막기 ----------


@pytest.mark.parametrize(
    "env",
    [
        {},
        {"ANTHROPIC_API_KEY": "test-not-a-key"},
        {"LLM_PROVIDER": "anthropic"},
        {"LLM_PROVIDER": "fake", "ANTHROPIC_API_KEY": "test-not-a-key"},
        {"LLM_PROVIDER": "anthropic", "ANTHROPIC_API_KEY": "  "},
    ],
)
def test_live_refuses_without_provider_and_key(env, monkeypatch, capsys):
    script = _load_script()

    def must_not_run(*a, **k):
        raise AssertionError("실제 API 경로로 들어가면 안 된다")

    monkeypatch.setattr(script, "run_live", must_not_run)
    assert script.main(["--live"], env=env) == 2
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 1 and lines[0].startswith("--live 실행 안 함:")


class _StubLiveProvider:
    name, mode, model, effort = "anthropic", "live", "claude-sonnet-5-5", "low"

    def complete(self, **kw):
        raise AssertionError("확인 전에 API 를 부르면 안 된다")

    def count_tokens(self, **kw):
        return 0


@pytest.mark.parametrize("answer", ["", "n", "no", "ㅜ", "ㅛㅛ", "yy", "네"])
def test_live_shows_estimate_and_stops_unless_yes(answer, monkeypatch, capsys):
    import app.llm

    script = _load_script()
    monkeypatch.setattr(app.llm, "get_provider", lambda env=None: _StubLiveProvider())
    monkeypatch.setattr(script, "estimate_live", lambda *a, **k: (100_000, 20_000, 200_000))
    env = {"LLM_PROVIDER": "anthropic", "ANTHROPIC_API_KEY": "test-not-a-key"}
    assert script.main(["--live"], env=env, ask=lambda _prompt: answer) == 1
    out = capsys.readouterr().out
    assert "예상 토큰: 입력 100,000 · 출력 20,000" in out and "약 $0.40" in out
    assert "실제 API 를 부르지 않았습니다" in out


@pytest.mark.parametrize("answer", ["y", "yes", "ㅛ", " Y ", "YES", " ㅛ\n"])
def test_live_proceeds_on_yes_including_korean_keyboard_y(answer, monkeypatch, capsys):
    """한글 입력 상태에서 친 "ㅛ"(y 자리)도 진행한다."""
    import app.llm

    script = _load_script()
    monkeypatch.setattr(app.llm, "get_provider", lambda env=None: _StubLiveProvider())
    monkeypatch.setattr(script, "estimate_live", lambda *a, **k: (100_000, 20_000, 200_000))
    ran = []
    monkeypatch.setattr(script, "run_eval", lambda *a, **k: ran.append(1) or "report")
    monkeypatch.setattr(script, "summary_live", lambda report: ["요약"])
    env = {"LLM_PROVIDER": "anthropic", "ANTHROPIC_API_KEY": "test-not-a-key"}
    assert script.main(["--live"], env=env, ask=lambda _prompt: answer) == 0
    assert ran == [1]
    assert "실제 API 를 부르지 않았습니다" not in capsys.readouterr().out


def test_cost_line_unknown_model_shows_tokens_only():
    assert "토큰 수만" in _load_script().cost_line("claude-unknown", 1, 1)
