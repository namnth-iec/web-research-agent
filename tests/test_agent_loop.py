"""Vòng lặp Agent + LLMGateway với LLM giả: không gọi API thật, không tốn tiền."""

from types import SimpleNamespace as NS

import anthropic
import pytest

import llm_gateway
from agent import MAX_TURNS, Agent, AgentError, structured_call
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
    return Agent("memory", "sys", [ECHO], gateway=gateway), calls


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
        if model == llm_gateway.model_for("t"):
            raise anthropic.APIConnectionError(request=None)
        return reply("end_turn", text("ok"), model=model)

    gateway = LLMGateway()
    gateway.invoke = fake_invoke
    assert gateway.create(agent="t", messages=[]).model == "claude-sonnet-5-5"
    assert calls == [llm_gateway.model_for("t"), "claude-sonnet-5-5"]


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
    assert calls == [llm_gateway.model_for("t")]


def test_calc_cost(monkeypatch):
    monkeypatch.setattr(llm_gateway, "LLM_PRICE_INPUT", 0)
    monkeypatch.setattr(llm_gateway, "LLM_PRICE_OUTPUT", 0)
    assert calc_cost("claude-opus-5-5", 1_000_000, 1_000_000) == 24.0
    assert calc_cost("model-la", 1_000_000, 0) == 4.0  # model lạ tính theo giá Opus


# ── Provider không có structured output (DeepSeek qua endpoint Anthropic) ──

class _Lead(__import__("pydantic").BaseModel):
    company: str


class _FakeClient:
    def __init__(self, *texts, stop="end_turn"):
        self.texts, self.calls = list(texts), []
        self.messages = NS(create=self._create)
        self.stop = stop

    def _create(self, **params):
        self.calls.append(params)
        return reply(self.stop, text(self.texts.pop(0)))


def _prompt_gateway(monkeypatch, client):
    monkeypatch.setattr(llm_gateway, "LLM_STRUCTURED_OUTPUT", "prompt")
    return LLMGateway(client=client)


def test_prompt_json_parses_fenced_json(monkeypatch):
    client = _FakeClient('```json\n{"company": "FPT Software"}\n```')
    out = _prompt_gateway(monkeypatch, client).create(agent="t", system="sys", messages=[{"role": "user", "content": "x"}],
                                                      output_format=_Lead)
    assert out.parsed_output == _Lead(company="FPT Software")
    assert "JSON Schema" in client.calls[0]["system"] and "output_format" not in client.calls[0]


def test_prompt_json_retries_once_on_wrong_schema(monkeypatch):
    client = _FakeClient('{"name": "Long"}', '{"company": "FPT"}')
    out = _prompt_gateway(monkeypatch, client).create(agent="t", messages=[{"role": "user", "content": "x"}], output_format=_Lead)
    assert out.parsed_output.company == "FPT" and len(client.calls) == 2


def test_prompt_json_gives_up_after_retry(monkeypatch):
    client = _FakeClient("không phải json", "vẫn không")
    agent = Agent("t", "sys", [], gateway=_prompt_gateway(monkeypatch, client), output_format=_Lead)
    with pytest.raises(AgentError, match="JSON"):
        agent.run("hi")


def test_low_effort_disables_thinking_only_on_prompt_providers(monkeypatch):
    client = _FakeClient('{"company": "A"}', '{"company": "B"}')
    gateway = _prompt_gateway(monkeypatch, client)
    structured_call("t", "sys", "x", _Lead, gateway, effort="low")
    structured_call("t", "sys", "x", _Lead, gateway)  # report agent: effort mặc định, giữ thinking
    assert client.calls[0]["thinking"] == {"type": "disabled"} and "thinking" not in client.calls[1]
    monkeypatch.setattr(llm_gateway, "LLM_STRUCTURED_OUTPUT", "native")
    claude = NS(calls=[])
    claude.messages = NS(parse=lambda **p: claude.calls.append(p) or reply("end_turn", text("{}")))
    LLMGateway(client=claude).create(agent="t", messages=[], output_format=_Lead, output_config={"effort": "low"})
    assert "thinking" not in claude.calls[0]


def test_custom_price_for_unknown_model(monkeypatch):
    monkeypatch.setattr(llm_gateway, "LLM_PRICE_INPUT", 0.5)
    monkeypatch.setattr(llm_gateway, "LLM_PRICE_OUTPUT", 1.0)
    assert calc_cost("deepseek-flash", 1_000_000, 1_000_000) == 1.5
    assert calc_cost("claude-opus-5-5", 1_000_000, 0) == 4.0


def test_model_per_agent(monkeypatch):
    monkeypatch.setenv("LLM_MODEL_REPORT", "VAI-1.3")
    assert llm_gateway.model_for("report") == "VAI-1.3"
    assert llm_gateway.model_for("email") == llm_gateway.model_for("t")  # không đặt riêng → LLM_MODEL


def test_vai_model_goes_through_openai_adapter(monkeypatch):
    from pydantic import BaseModel

    class Lead(BaseModel):
        company: str

    sent = {}

    def fake_create(**kwargs):
        sent.update(kwargs)
        return NS(model="VAI-1.3", usage=NS(prompt_tokens=7, completion_tokens=3),
                  choices=[NS(finish_reason="stop", message=NS(content='{"company": "Samsung"}', tool_calls=None))])

    monkeypatch.setenv("LLM_MODEL_EMAIL", "VAI-1.3")
    gateway = LLMGateway(openai_client=NS(chat=NS(completions=NS(create=fake_create))))
    assert structured_call("email", "sys", "mail", Lead, gateway).company == "Samsung"
    assert sent["model"] == "VAI-1.3"
    assert sent["messages"][0] == {"role": "system", "content": "sys"}
    assert sent["response_format"]["json_schema"]["name"] == "Lead"


def test_vai_model_runs_tool_loop(monkeypatch):
    sent = []

    def call(content=None, tool_calls=None, finish="stop"):
        return NS(model="VAI-1.3", usage=NS(prompt_tokens=7, completion_tokens=3),
                  choices=[NS(finish_reason=finish, message=NS(content=content, tool_calls=tool_calls))])

    answers = [call(tool_calls=[NS(id="call_1", function=NS(name="echo", arguments='{"text": "ping"}'))],
                    finish="tool_calls"),
               call(content="xong")]

    def fake_create(**kwargs):
        sent.append(kwargs)
        return answers.pop(0)

    monkeypatch.setenv("LLM_MODEL_MEMORY", "VAI-1.3")
    gateway = LLMGateway(openai_client=NS(chat=NS(completions=NS(create=fake_create))))
    assert Agent("memory", "sys", [ECHO], gateway=gateway).run("hi") == "xong"
    assert sent[0]["tools"][0]["function"]["name"] == "echo"
    assistant, tool = sent[1]["messages"][-2:]
    assert assistant["tool_calls"][0]["function"] == {"name": "echo", "arguments": '{"text": "ping"}'}
    assert tool == {"role": "tool", "tool_call_id": "call_1", "content": '{"result": {"echo": "ping"}}'}


def test_deepseek_model_uses_own_client_with_prompt_json(monkeypatch):
    from pydantic import BaseModel

    class Lead(BaseModel):
        company: str

    sent = []

    def fake_create(**kwargs):
        sent.append(kwargs)
        return reply("end_turn", text('{"company": "Vinamilk"}'), model="deepseek-flash")

    monkeypatch.setattr(llm_gateway, "DEEPSEEK_API_KEY", "k")
    monkeypatch.setenv("LLM_MODEL_EMAIL", "deepseek-flash")
    gateway = LLMGateway(client=NS(), deepseek_client=NS(messages=NS(create=fake_create)))  # client Claude không được gọi
    assert structured_call("email", "sys", "mail", Lead, gateway, effort="low").company == "Vinamilk"
    assert sent[0]["model"] == "deepseek-flash"
    assert "JSON Schema" in sent[0]["system"] and sent[0]["thinking"] == {"type": "disabled"}


def test_create_uses_requested_model():
    calls = []
    gateway = LLMGateway()
    gateway.invoke = lambda model, **p: calls.append(model) or reply("end_turn", text("ok"), model=model)
    agent = Agent("chat", "sys", [], gateway=gateway, model="VAI-1.3")
    assert agent.run("hi") == "ok" and calls == ["VAI-1.3"] and agent.last_model == "VAI-1.3"
