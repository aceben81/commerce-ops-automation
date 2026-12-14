"""LLM 공급자 시험. 네트워크 없이 돈다(실제 API 시험은 --live 일 때만)."""

import logging
import os
from types import SimpleNamespace

import anthropic
import httpx2
import pytest
from anthropic.types import Message

from app.llm import DEMO_NOTICE, NO_KEY_NOTICE, REFUSAL_MESSAGE, LLMError, get_provider
from app.llm.anthropic_provider import DEFAULT_EFFORT, DEFAULT_MODEL, AnthropicProvider
from app.llm.bedrock_provider import BedrockProvider
from app.llm.fake_provider import DEFAULT_ANSWER, FakeProvider

TOOLS = [
    {"name": n, "description": n, "input_schema": {"type": "object", "properties": {}}}
    for n in ("unshipped_orders", "delayed_shipments", "low_stock_products", "reorder_suggestions")
]


# ---------- 가짜 응답기: 시나리오 재생 ----------


def test_fake_replays_question_tool_answer():
    p = FakeProvider()
    messages = [{"role": "user", "content": "오늘 미출고 몇 건?"}]

    first = p.complete(system="s", messages=messages, tools=TOOLS)
    assert first.stop_reason == "tool_use"
    assert [c.name for c in first.tool_calls] == ["unshipped_orders"]
    assert first.mode == "demo" and first.provider == "fake"

    call = first.tool_calls[0]
    messages += [
        {"role": "assistant", "content": first.assistant_content},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": call.id, "content": "[]"}]},
    ]
    second = p.complete(system="s", messages=messages, tools=TOOLS)
    assert second.stop_reason == "end_turn"
    assert second.tool_calls == []
    assert "미출고" in second.text


@pytest.mark.parametrize(
    ("question", "tool"),
    [
        ("배송 지연 목록 보여줘", "delayed_shipments"),
        ("품절 임박 상품은?", "low_stock_products"),
        ("발주 얼마나 해야 해?", "reorder_suggestions"),
    ],
)
def test_fake_picks_tool_by_keyword(question, tool):
    r = FakeProvider().complete(system="s", messages=[{"role": "user", "content": question}], tools=TOOLS)
    assert [c.name for c in r.tool_calls] == [tool]


def test_fake_unknown_question_gets_default_answer_without_tools():
    r = FakeProvider().complete(system="s", messages=[{"role": "user", "content": "안녕"}], tools=TOOLS)
    assert r.stop_reason == "end_turn"
    assert r.tool_calls == []
    assert r.text == DEFAULT_ANSWER


def test_fake_does_not_call_tool_not_offered():
    r = FakeProvider().complete(system="s", messages=[{"role": "user", "content": "미출고 몇 건?"}], tools=TOOLS[1:])
    assert r.tool_calls == []
    assert r.text == DEFAULT_ANSWER


def test_fake_same_input_same_output():
    """같은 입력이면 같은 결과(새 공급자 기준)."""
    msgs = [{"role": "user", "content": "미출고?"}]
    a = FakeProvider().complete(system="s", messages=msgs, tools=TOOLS)
    b = FakeProvider().complete(system="s", messages=msgs, tools=TOOLS)
    assert a == b


# ---------- 공급자 선택 규칙 ----------


def test_select_default_is_fake_with_notice(caplog):
    with caplog.at_level(logging.INFO, logger="app.llm"):
        p = get_provider({})
    assert isinstance(p, FakeProvider)
    assert NO_KEY_NOTICE in caplog.text


def test_select_fake_explicit():
    assert isinstance(get_provider({"LLM_PROVIDER": "fake", "ANTHROPIC_API_KEY": "sk-test"}), FakeProvider)


@pytest.mark.parametrize("key", [None, "", "   "])
def test_select_anthropic_without_key_falls_back_to_fake(caplog, key):
    env = {"LLM_PROVIDER": "anthropic"}
    if key is not None:
        env["ANTHROPIC_API_KEY"] = key
    with caplog.at_level(logging.INFO, logger="app.llm"):
        p = get_provider(env)
    assert isinstance(p, FakeProvider)
    assert p.mode == "demo"
    assert NO_KEY_NOTICE in caplog.text


def test_select_anthropic_with_key_is_live_and_key_not_logged(caplog):
    with caplog.at_level(logging.INFO, logger="app.llm"):
        p = get_provider({"LLM_PROVIDER": "Anthropic", "ANTHROPIC_API_KEY": "sk-test-not-real"})
    assert isinstance(p, AnthropicProvider)
    assert p.mode == "live"
    assert (p.model, p.effort) == (DEFAULT_MODEL, DEFAULT_EFFORT)
    assert "sk-test-not-real" not in caplog.text


def test_select_anthropic_model_and_effort_from_env():
    p = get_provider(
        {"LLM_PROVIDER": "anthropic", "ANTHROPIC_API_KEY": "sk-test", "LLM_MODEL": "claude-opus-5-5", "LLM_EFFORT": "medium"}
    )
    assert (p.model, p.effort) == ("claude-opus-5-5", "medium")


def test_select_bedrock_is_skeleton():
    p = get_provider({"LLM_PROVIDER": "bedrock"})
    assert isinstance(p, BedrockProvider)
    with pytest.raises(LLMError) as e:
        p.complete(system="s", messages=[{"role": "user", "content": "q"}])
    assert e.value.kind == "not_implemented"


def test_select_unknown_value_raises():
    with pytest.raises(ValueError):
        get_provider({"LLM_PROVIDER": "openai"})


def test_bad_effort_raises():
    with pytest.raises(ValueError):
        AnthropicProvider(client=object(), effort="turbo")


def test_demo_notice_text():
    assert DEMO_NOTICE == "데모 모드 — 실제 AI 아님(API 키 미연결)"


# ---------- Anthropic 응답 변환(SDK 호출은 가짜, 네트워크 없음) ----------


class FakeMessages:
    def __init__(self, response=None, error=None):
        self.response, self.error, self.calls = response, error, []

    def create(self, **params):
        self.calls.append(params)
        if self.error:
            raise self.error
        return self.response


def _message(content, stop_reason, stop_details=None):
    return Message.model_validate(
        {
            "id": "msg_test",
            "type": "message",
            "role": "assistant",
            "model": "claude-sonnet-5-5",
            "content": content,
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "stop_details": stop_details,
            "usage": {"input_tokens": 120, "output_tokens": 30, "cache_read_input_tokens": 100},
        }
    )


def _provider(messages_api, ticks=(10.0, 10.25)):
    it = iter(ticks)
    return AnthropicProvider(client=SimpleNamespace(messages=messages_api), clock=lambda: next(it))


def test_anthropic_converts_text_and_tool_use():
    api = FakeMessages(
        _message(
            [
                {"type": "thinking", "thinking": "", "signature": "sig-1"},
                {"type": "text", "text": "조회해 볼게요."},
                {"type": "tool_use", "id": "toolu_1", "name": "unshipped_orders", "input": {"days": 2}},
            ],
            "tool_use",
        )
    )
    r = _provider(api).complete(system="sys", messages=[{"role": "user", "content": "미출고?"}], tools=TOOLS, max_tokens=500)

    assert r.text == "조회해 볼게요."
    assert [(c.id, c.name, c.input) for c in r.tool_calls] == [("toolu_1", "unshipped_orders", {"days": 2})]
    assert r.stop_reason == "tool_use"
    assert (r.usage.input_tokens, r.usage.output_tokens, r.usage.cache_read_input_tokens) == (120, 30, 100)
    assert r.latency_ms == 250
    assert (r.mode, r.provider, r.model) == ("live", "anthropic", "claude-sonnet-5-5")
    assert r.refusal_category is None and not r.refused
    # thinking 블록까지 dict 로 그대로 담는다(다음 턴에 돌려보냄)
    assert r.assistant_content[0] == {"type": "thinking", "thinking": "", "signature": "sig-1"}
    assert all(isinstance(b, dict) for b in r.assistant_content)


def test_anthropic_request_params():
    api = FakeMessages(_message([{"type": "text", "text": "ok"}], "end_turn"))
    _provider(api).complete(system="sys", messages=[{"role": "user", "content": "q"}], tools=TOOLS, max_tokens=500)
    sent = api.calls[0]
    assert sent["model"] == DEFAULT_MODEL
    assert sent["output_config"] == {"effort": "low"}
    assert sent["max_tokens"] == 500 and sent["system"] == "sys" and sent["tools"] == TOOLS
    # 2026-10-21 에서 400 이 나는 값 · 결정으로 빼기로 한 값은 보내지 않는다
    for k in ("temperature", "top_p", "top_k", "thinking", "tool_choice", "fallbacks", "betas"):
        assert k not in sent


def test_anthropic_no_tools_key_when_none():
    api = FakeMessages(_message([{"type": "text", "text": "ok"}], "end_turn"))
    _provider(api).complete(system="s", messages=[{"role": "user", "content": "q"}])
    assert "tools" not in api.calls[0]


def test_anthropic_refusal_becomes_fixed_message():
    api = FakeMessages(
        _message(
            [
                {"type": "text", "text": "부분 출력"},
                {"type": "tool_use", "id": "toolu_x", "name": "unshipped_orders", "input": {}},
            ],
            "refusal",
            {"type": "refusal", "category": "cyber", "explanation": "x"},
        )
    )
    r = _provider(api).complete(system="s", messages=[{"role": "user", "content": "q"}])
    assert r.refused
    assert r.text == REFUSAL_MESSAGE
    assert r.tool_calls == []
    assert r.refusal_category == "cyber"


def test_anthropic_refusal_without_details():
    api = FakeMessages(_message([], "refusal"))
    r = _provider(api).complete(system="s", messages=[{"role": "user", "content": "q"}])
    assert r.text == REFUSAL_MESSAGE
    assert r.refusal_category == "unknown"


def _status_error(cls, status):
    req = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    resp = httpx2.Response(status, request=req, json={"type": "error", "error": {"type": "x", "message": "m"}})
    return cls("m", response=resp, body=None)


@pytest.mark.parametrize(
    ("error", "kind"),
    [
        (_status_error(anthropic.AuthenticationError, 401), "auth"),
        (_status_error(anthropic.RateLimitError, 429), "rate_limit"),
        (_status_error(anthropic.BadRequestError, 400), "bad_request"),
        (_status_error(anthropic.InternalServerError, 500), "server"),
        (anthropic.APIConnectionError(request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages")), "connection"),
    ],
)
def test_anthropic_errors_become_llm_error(error, kind):
    with pytest.raises(LLMError) as e:
        _provider(FakeMessages(error=error)).complete(system="s", messages=[{"role": "user", "content": "q"}])
    assert e.value.kind == kind


def test_anthropic_timeout_is_per_call_without_retry_and_becomes_timeout_error():
    timeout_error = anthropic.APITimeoutError(request=httpx2.Request("POST", "https://api.anthropic.com/v1/messages"))
    api = FakeMessages(error=timeout_error)
    options = []

    def with_options(**kw):
        options.append(kw)
        return SimpleNamespace(messages=api)

    p = AnthropicProvider(client=SimpleNamespace(messages=None, with_options=with_options), clock=lambda: 0.0)
    with pytest.raises(LLMError) as e:
        p.complete(system="s", messages=[{"role": "user", "content": "q"}], timeout=4.5)
    assert e.value.kind == "timeout"
    assert options == [{"timeout": 4.5, "max_retries": 0}]
    assert len(api.calls) == 1


def test_anthropic_count_tokens_sends_model_and_returns_input_tokens():
    sent = []

    class CountOnly:
        def count_tokens(self, **params):
            sent.append(params)
            if params["system"] == "fail":
                raise _status_error(anthropic.AuthenticationError, 401)
            return SimpleNamespace(input_tokens=1234)

        def create(self, **params):
            raise AssertionError("토큰 세기는 messages.create 를 부르지 않는다")

    p = _provider(CountOnly())
    msgs = [{"role": "user", "content": "q"}]
    assert p.count_tokens(system="sys", messages=msgs, tools=TOOLS) == 1234
    assert sent[0] == {"model": DEFAULT_MODEL, "system": "sys", "messages": msgs, "tools": TOOLS}
    p.count_tokens(system="s", messages=msgs)
    assert "tools" not in sent[1]
    with pytest.raises(LLMError) as e:  # SDK 예외는 LLMError 로만 나간다
        p.count_tokens(system="fail", messages=msgs)
    assert e.value.kind == "auth"


def test_anthropic_without_key_raises(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(LLMError) as e:
        AnthropicProvider()
    assert e.value.kind == "auth"


# ---------- 실제 API(키가 있고 --live 일 때만) ----------


@pytest.mark.live
def test_live_anthropic_minimal_call():
    if not os.getenv("ANTHROPIC_API_KEY"):
        pytest.skip("ANTHROPIC_API_KEY 없음")
    r = AnthropicProvider().complete(
        system="한 단어로만 답한다.", messages=[{"role": "user", "content": "1+1은? 숫자만."}], max_tokens=200
    )
    assert r.mode == "live"
    assert r.stop_reason in {"end_turn", "max_tokens", "refusal"}
    assert r.usage.input_tokens > 0
