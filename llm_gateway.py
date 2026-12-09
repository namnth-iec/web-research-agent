"""
LLM Gateway — mọi lần gọi Claude của mọi agent đi qua đây.

Gom về một chỗ: chọn model + fallback, span `llm.call`, metric token/cost/latency theo agent.
`invoke` là hàm gọi API thật; test gán lại để giả lập model mà không tốn tiền (mẫu LlmGateway của Đôla).
"""

import contextvars
import json
import threading
import time
from contextlib import contextmanager
from types import SimpleNamespace

import anthropic
import openai
from anthropic.types import TextBlock, ToolUseBlock
from pydantic import ValidationError
from opentelemetry import trace

from config import (
    DAILY_BUDGET_USD,
    LLM_EFFORT,
    DEEPSEEK_API_KEY,
    DEEPSEEK_BASE_URL,
    LLM_DOWNGRADE_MODEL,
    LLM_FALLBACK_MODEL,
    LLM_PRICE_INPUT,
    LLM_PRICE_OUTPUT,
    LLM_STRUCTURED_OUTPUT,
    VIETTEL_API_KEY,
    VIETTEL_BASE_URL,
    model_for,
)
from services import app_db
from telemetry import (
    llm_call_counter,
    llm_cost_usd,
    llm_input_tokens,
    llm_latency_ms,
    llm_output_tokens,
    security_events,
    tracer,
)

# USD / 1M token (input, output) — bảng giá Anthropic, cập nhật 2026-11.
PRICING = {
    "claude-opus-5-5": (4.00, 20.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-4-6": (3.00, 15.00),
    # Viettel: 3,600 / 7,100 credit (1 credit = 1 VNĐ) / 1M token, quy đổi 26,000 VNĐ/USD
    "VAI-1.3": (0.138, 0.273),
}
# Model chưa có trong bảng: tính theo giá Opus để dashboard không báo thiếu chi phí.
_DEFAULT_PRICE = PRICING["claude-opus-5-5"]

# Model có server-side fallback khi bị refusal (beta server-side-fallback-2026-07-01).
_SERVER_FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5", "claude-opus-5", "claude-fable-5-1", "claude-fable-5-2"}

# Briefing dài (Samsung) + thinking vượt 16000. Trên ~21k token SDK đòi streaming nếu client dùng timeout mặc định.
MAX_TOKENS = 32000


class BudgetExceeded(RuntimeError):
    """Đã tiêu hết DAILY_BUDGET_USD hôm nay: chặn trước khi gọi LLM."""


# Mỗi cost_meter() đang mở trong context hiện tại (agent.run, pipeline.run) cộng thêm chi phí của mọi lần gọi LLM.
# Thread chạy bằng contextvars.copy_context() (orchestrator.submit) thấy cùng các meter đó.
_meters: contextvars.ContextVar[tuple] = contextvars.ContextVar("llm_cost_meters", default=())
_lock = threading.Lock()


@contextmanager
def cost_meter():
    """with cost_meter() as m: ... → m[0] là tổng USD đã gọi LLM bên trong khối with."""
    meter = [0.0]
    token = _meters.set(_meters.get() + (meter,))
    try:
        yield meter
    finally:
        _meters.reset(token)


def _record_spend(cost: float):
    with _lock:
        for meter in _meters.get():
            meter[0] += cost
    app_db.add_spend(cost)  # lưu DB: khởi động lại app không reset ngân sách ngày


def _budget_models(agent: str, models: list[str]) -> list[str]:
    """Vượt DAILY_BUDGET_USD: chuyển sang LLM_DOWNGRADE_MODEL (vd VAI-1.3 trả trước) nếu có, không thì chặn
    trước khi gọi LLM."""
    if not DAILY_BUDGET_USD or app_db.spent_today() < DAILY_BUDGET_USD:
        return models
    action = "downgraded" if LLM_DOWNGRADE_MODEL else "blocked"
    security_events.add(1, {"source": agent, "rule": "daily_budget", "action": action})
    if not LLM_DOWNGRADE_MODEL:
        raise BudgetExceeded(f"Đã dùng hết ngân sách LLM hôm nay (${DAILY_BUDGET_USD:.2f}), thử lại vào ngày mai")
    return [LLM_DOWNGRADE_MODEL]


def calc_cost(model: str, input_tokens: int, output_tokens: int) -> float:
    custom = (LLM_PRICE_INPUT, LLM_PRICE_OUTPUT) if (LLM_PRICE_INPUT or LLM_PRICE_OUTPUT) else _DEFAULT_PRICE
    price_in, price_out = PRICING.get(model, custom)
    return (input_tokens * price_in + output_tokens * price_out) / 1_000_000


_JSON_RULE = (
    "\n\nWhen you give your final answer, reply with ONLY one JSON object - no markdown fences, no text before "
    "or after - that validates against this JSON Schema:\n{schema}"
)


def _parse_json(response, output_format):
    """Lấy JSON object trong text cuối của model rồi validate bằng Pydantic. Lỗi thì raise ValueError/ValidationError."""
    text = "\n".join(b.text for b in response.content if b.type == "text")
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("Không thấy JSON object trong câu trả lời")
    return output_format.model_validate(json.loads(text[start:end + 1]))


def _should_fallback(error: Exception) -> bool:
    """Chỉ lỗi phía hạ tầng mới đổi model; request sai (400) thì đổi model cũng lỗi y như cũ."""
    if isinstance(error, (anthropic.APIConnectionError, openai.APIConnectionError)):
        return True
    return isinstance(error, (anthropic.APIStatusError, openai.APIStatusError)) and (
        error.status_code == 429 or error.status_code >= 500)


def _is_deepseek(model: str) -> bool:
    return model.lower().startswith("deepseek")


def _is_openai_model(model: str) -> bool:
    return model.upper().startswith("VAI-")


def _field(block, key):
    return block.get(key) if isinstance(block, dict) else getattr(block, key, None)


def _to_openai_messages(system: str, messages: list[dict]) -> list[dict]:
    """History kiểu Anthropic (text / tool_use / tool_result block) → messages của chat.completions."""
    out = [{"role": "system", "content": system}] if system else []
    for message in messages:
        content = message["content"]
        if isinstance(content, str):
            out.append({"role": message["role"], "content": content})
            continue
        texts = "\n".join(_field(b, "text") for b in content if _field(b, "type") == "text")
        calls = [b for b in content if _field(b, "type") == "tool_use"]
        out += [{"role": "tool", "tool_call_id": _field(b, "tool_use_id"), "content": _field(b, "content")}
                for b in content if _field(b, "type") == "tool_result"]
        if calls:
            out.append({"role": "assistant", "content": texts or None, "tool_calls": [
                {"id": _field(c, "id"), "type": "function",
                 "function": {"name": _field(c, "name"), "arguments": json.dumps(_field(c, "input"), ensure_ascii=False)}}
                for c in calls]})
        elif texts:
            out.append({"role": message["role"], "content": texts})
    return out


def _tool_input(arguments: str | None) -> dict:
    """arguments model trả về hỏng JSON thì đưa {}: Registry validate báo thiếu field để model gọi lại."""
    try:
        value = json.loads(arguments or "{}")
    except json.JSONDecodeError:
        return {}
    return value if isinstance(value, dict) else {}


class LLMGateway:
    def __init__(self, client: anthropic.Anthropic | None = None, openai_client: openai.OpenAI | None = None,
                 deepseek_client: anthropic.Anthropic | None = None):
        self._client = client
        self._openai = openai_client
        self._deepseek = deepseek_client
        # Test gán lại hàm này để giả lập model.
        self.invoke = self._invoke

    @property
    def client(self) -> anthropic.Anthropic:
        if self._client is None:
            self._client = anthropic.Anthropic(timeout=600)
        return self._client

    def _anthropic(self, model: str) -> anthropic.Anthropic:
        """Client theo model: deepseek-* đi endpoint DeepSeek khi có DEEPSEEK_API_KEY, còn lại client mặc định."""
        if not (_is_deepseek(model) and DEEPSEEK_API_KEY):
            return self.client
        if self._deepseek is None:
            self._deepseek = anthropic.Anthropic(api_key=DEEPSEEK_API_KEY, base_url=DEEPSEEK_BASE_URL, timeout=600)
        return self._deepseek

    def _invoke(self, model: str, **params):
        return self._invoke_openai(model, **params) if _is_openai_model(model) else self._invoke_claude(model, **params)

    def _invoke_openai(self, model: str, **params):
        """Gọi chat.completions (kể cả tool calling) rồi trả response cùng dạng Anthropic (TextBlock/ToolUseBlock,
        stop_reason, usage, parsed_output) để Agent, Registry, metric và fallback sang Claude dùng chung."""
        if self._openai is None:
            self._openai = openai.OpenAI(api_key=VIETTEL_API_KEY, base_url=VIETTEL_BASE_URL, timeout=600)
        extra = {}
        if params.get("tools"):
            extra["tools"] = [{"type": "function", "function": {
                "name": t["name"], "description": t["description"], "parameters": t["input_schema"]}}
                for t in params["tools"]]
        output_format = params.get("output_format")
        if output_format:
            extra["response_format"] = {"type": "json_schema", "json_schema": {
                "name": output_format.__name__, "schema": output_format.model_json_schema()}}
        raw = self._openai.chat.completions.create(
            model=model, messages=_to_openai_messages(params.get("system", ""), params["messages"]), **extra)
        choice = raw.choices[0]
        message = choice.message
        content = [TextBlock(type="text", text=message.content)] if message.content else []
        content += [ToolUseBlock(type="tool_use", id=c.id, name=c.function.name, input=_tool_input(c.function.arguments))
                    for c in message.tool_calls or []]
        response = SimpleNamespace(
            content=content,
            # Vài provider trả finish_reason "stop" dù có tool_calls: có tool_calls thì luôn là tool_use.
            stop_reason="tool_use" if message.tool_calls
            else {"stop": "end_turn", "length": "max_tokens"}.get(choice.finish_reason, choice.finish_reason),
            model=raw.model or model,
            usage=SimpleNamespace(input_tokens=raw.usage.prompt_tokens, output_tokens=raw.usage.completion_tokens),
            parsed_output=None,
        )
        if output_format and response.stop_reason == "end_turn":
            try:
                response.parsed_output = _parse_json(response, output_format)
            except (ValueError, ValidationError):
                pass  # Agent báo AgentError "không trả JSON hợp lệ"
        return response

    def _invoke_claude(self, model: str, **params):
        params.setdefault("max_tokens", MAX_TOKENS)
        params.setdefault("output_config", {"effort": LLM_EFFORT})
        # Provider tương thích Anthropic (DeepSeek) bỏ qua effort; agent "low" (trích xuất, phân loại) tắt hẳn thinking
        # thì token đầu ra giảm ~90%. Claude giữ nguyên effort.
        prompt_json = LLM_STRUCTURED_OUTPUT == "prompt" or _is_deepseek(model)
        if prompt_json and params["output_config"].get("effort") == "low":
            params["thinking"] = {"type": "disabled"}
        if "output_format" in params and prompt_json:
            return self._invoke_prompt_json(model, params.pop("output_format"), params)
        client = self._anthropic(model)
        # Có output_format (Pydantic) thì dùng parse: SDK gộp schema vào output_config và trả parsed_output.
        method = "parse" if "output_format" in params else "create"
        if model in _SERVER_FALLBACK_MODELS:
            return getattr(client.beta.messages, method)(
                model=model, betas=["server-side-fallback-2026-07-01"], fallbacks="default", **params
            )
        return getattr(client.messages, method)(model=model, **params)

    def _invoke_prompt_json(self, model: str, output_format, params: dict):
        """Provider không hỗ trợ output_config.format (vd DeepSeek): đưa schema vào system prompt, tự validate,
        sai thì cho model sửa 1 lần. Trả response có thêm parsed_output giống messages.parse."""
        schema = json.dumps(output_format.model_json_schema(), ensure_ascii=False)
        params["system"] = params.get("system", "") + _JSON_RULE.format(schema=schema)
        response = self._anthropic(model).messages.create(model=model, **params)
        response.parsed_output = None
        if response.stop_reason != "end_turn":  # tool_use / max_tokens: chưa phải câu trả lời cuối
            return response
        try:
            response.parsed_output = _parse_json(response, output_format)
        except (ValueError, ValidationError) as error:
            retry_messages = params["messages"] + [
                {"role": "assistant", "content": response.content},
                {"role": "user", "content": f"Câu trả lời chưa đúng schema ({str(error)[:500]}). "
                                            "Trả lời lại CHỈ bằng một JSON object đúng schema."},
            ]
            retry = self._anthropic(model).messages.create(model=model, **{**params, "messages": retry_messages})
            try:
                retry.parsed_output = _parse_json(retry, output_format) if retry.stop_reason == "end_turn" else None
            except (ValueError, ValidationError):
                retry.parsed_output = None
            # shortcut: chỉ tính token của lần retry vào metric, lần đầu bị bỏ qua (hiếm khi xảy ra)
            return retry
        return response

    def create(self, agent: str, model: str | None = None, **params):
        """Gọi LLM cho `agent` bằng `model` (người dùng chọn) hoặc model_for(agent). Lỗi hạ tầng ở model chính thì
        thử LLM_FALLBACK_MODEL một lần."""
        primary = model or model_for(agent)
        models = _budget_models(agent, [primary] + ([LLM_FALLBACK_MODEL] if LLM_FALLBACK_MODEL else []))
        for index, model in enumerate(models):
            t0 = time.perf_counter()
            with tracer.start_as_current_span("llm.call") as span:
                span.set_attribute("agent.name", agent)
                span.set_attribute("llm.model", model)
                span.set_attribute("llm.used_fallback", index > 0)
                try:
                    response = self.invoke(model, **params)
                except Exception as error:
                    llm_call_counter.add(1, {"agent": agent, "model": model, "stop_reason": "error"})
                    if index + 1 < len(models) and _should_fallback(error):
                        span.record_exception(error)
                        span.set_status(trace.StatusCode.ERROR, str(error)[:200])
                        continue
                    raise

                elapsed_ms = (time.perf_counter() - t0) * 1000
                served = response.model or model  # server-side fallback có thể đổi model
                in_tok, out_tok = response.usage.input_tokens, response.usage.output_tokens
                cost = calc_cost(served, in_tok, out_tok)

                span.set_attribute("llm.served_model", served)
                span.set_attribute("llm.stop_reason", response.stop_reason or "")
                span.set_attribute("llm.input_tokens", in_tok)
                span.set_attribute("llm.output_tokens", out_tok)
                span.set_attribute("llm.cost_usd", round(cost, 6))
                span.set_attribute("llm.latency_ms", round(elapsed_ms))

                attrs = {"agent": agent, "model": served, "stop_reason": response.stop_reason or ""}
                llm_call_counter.add(1, attrs)
                llm_input_tokens.add(in_tok, attrs)
                llm_output_tokens.add(out_tok, attrs)
                llm_latency_ms.record(elapsed_ms, attrs)
                llm_cost_usd.add(cost, attrs)
                _record_spend(cost)
                return response
