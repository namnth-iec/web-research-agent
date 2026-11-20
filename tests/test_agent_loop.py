"""Vòng lặp Agent + LLMGateway với LLM giả: không gọi API thật, không tốn tiền."""

from types import SimpleNamespace as NS

import anthropic
import pytest

import llm_gateway
from agent import MAX_TURNS, Agent, AgentError
from llm_gateway import LLMGateway, calc_cost
from registry import registry as registry_module
from registry.models import ToolDefinition

ECHO = ToolDefinition(
    name="echo",
    description="Echo text back",
    input_schema={"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
    required_scopes=["memory:read"],
    handler=lambda text: {"echo": text},
)


def reply(stop_reason, *blocks, model="claude-opus-5-5"):
    return NS(stop_reason=stop_reason, content=list(blocks), model=model, usage=NS(input_tokens=10, output_tokens=5))


def text(value):
    return NS(type="text", text=value)


def tool_use(name, args):
    return NS(type="tool_use", name=name, input=args, id="tu_1")


def make_agent(*responses):
    """Agent dùng LLM giả trả lần lượt `responses`; phần tử cuối lặp lại mãi."""
    queue = list(responses)
    calls = []

    def fake_invoke(model, **params):
        calls.append(model)
        return queue.pop(0) if len(queue) > 1 else queue[0]

    gateway = LLMGateway()
    gateway.invoke = fake_invoke
    return Agent("test", "sys", [ECHO], api_key="sk-admin-001", gateway=gateway), calls


@pytest.fixture(autouse=True)
def reset_rate_limit():
    registry_module.rate_limiter._buckets.clear()


def test_end_turn_returns_text():
    agent, calls = make_agent(reply("end_turn", text("xin chào")))
    assert agent.run("hi") == "xin chào"
    assert len(calls) == 1


def test_tool_use_runs_tool_through_registry_then_answers():
    agent, _ = make_agent(reply("tool_use", tool_use("echo", {"text": "a"})), reply("end_turn", text("xong")))
    assert agent.run("hi") == "xong"

    tool_result = agent.conversation_history[2]["content"][0]
    assert tool_result["tool_use_id"] == "tu_1"
    assert tool_result["is_error"] is False
    assert any(log["run_id"] == agent.last_run_id and log["tool"] == "echo" for log in agent.get_audit_log())


def test_failed_tool_is_marked_is_error():
    # Thiếu field bắt buộc → Registry chặn ở bước validate schema.
    agent, _ = make_agent(reply("tool_use", tool_use("echo", {})), reply("end_turn", text("ok")))
    agent.run("hi")
    assert agent.conversation_history[2]["content"][0]["is_error"] is True


def test_max_tokens_raises_and_keeps_history_valid():
    agent, _ = make_agent(reply("max_tokens", text("bị cắt")))
    with pytest.raises(AgentError, match="max_tokens"):
        agent.run("hi")
    assert agent.conversation_history[-1]["role"] == "user"


def test_stops_after_max_turns():
    agent, calls = make_agent(reply("tool_use", tool_use("echo", {"text": "a"})))
    with pytest.raises(AgentError, match="vượt"):
        agent.run("hi")
    assert len(calls) == MAX_TURNS


def test_fallback_model_on_connection_error(monkeypatch):
    monkeypatch.setattr(llm_gateway, "LLM_FALLBACK_MODEL", "claude-sonnet-5-5")
    calls = []

    def fake_invoke(model, **params):
        calls.append(model)
        if model == llm_gateway.LLM_MODEL:
            raise anthropic.APIConnectionError(request=None)
        return reply("end_turn", text("ok"), model=model)

    gateway = LLMGateway()
    gateway.invoke = fake_invoke
    assert gateway.create(agent="t", messages=[]).model == "claude-sonnet-5-5"
    assert calls == [llm_gateway.LLM_MODEL, "claude-sonnet-5-5"]


def test_no_fallback_on_request_bug(monkeypatch):
    monkeypatch.setattr(llm_gateway, "LLM_FALLBACK_MODEL", "claude-sonnet-5-5")
    calls = []

    def fake_invoke(model, **params):
        calls.append(model)
        raise ValueError("request sai")

    gateway = LLMGateway()
    gateway.invoke = fake_invoke
    with pytest.raises(ValueError):
        gateway.create(agent="t", messages=[])
    assert calls == [llm_gateway.LLM_MODEL]


def test_calc_cost():
    assert calc_cost("claude-opus-5-5", 1_000_000, 1_000_000) == 24.0
    assert calc_cost("model-la", 1_000_000, 0) == 4.0  # model lạ tính theo giá Opus
