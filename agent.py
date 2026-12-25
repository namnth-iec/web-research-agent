"""
Agent Core — vòng lặp tool use của một agent: gọi Claude qua LLMGateway, gọi tool qua Tool Registry 6 bước.
"""

import json
import time
import uuid

from llm_gateway import LLMGateway, cost_meter
from registry import ToolDefinition, ToolRegistry, agent_key
from security.sanitize import untrusted
from telemetry import agent_request_cost_usd, agent_request_duration_ms, agent_requests, tracer

# Mỗi lượt = 1 lần gọi LLM; chặn agent gọi tool vòng vòng đốt tiền.
MAX_TURNS = 10


class AgentError(RuntimeError):
    """Agent không ra được câu trả lời (max_tokens, refusal, vượt MAX_TURNS...)."""


class Agent:
    def __init__(
        self,
        name: str,
        system_prompt: str,
        tools: list[ToolDefinition],
        gateway: LLMGateway | None = None,
        output_format: type | None = None,
        effort: str | None = None,
        model: str | None = None,
    ):
        self.name = name
        # output_format (Pydantic): run() trả object đã validate thay vì text.
        self.output_format = output_format
        self.effort = effort
        self.model = model  # None = model_for(name); chat truyền model người dùng chọn
        self.last_model: str | None = None  # model thực sự trả lời (có thể là fallback / downgrade)
        self.system_prompt = system_prompt
        self.api_key = agent_key(name)  # tool nào được gọi do scope của tên agent quyết định (registry.AGENTS)
        self.gateway = gateway or LLMGateway()
        self.conversation_history: list[dict] = []
        self.on_text = None  # callable(str): nhận chữ của lượt LLM đang chạy, chưa qua sanitize_output
        self.last_run_id: str | None = None
        self.registry = ToolRegistry(tools)

    def run(self, user_message: str):
        """Một request của agent: ghi metric agent.requests / duration / cost (ok hoặc error)."""
        run_id = str(uuid.uuid4())
        self.last_run_id = run_id
        t0, status = time.perf_counter(), "error"
        with cost_meter() as cost, tracer.start_as_current_span("agent.run") as span:
            span.set_attribute("agent.name", self.name)
            span.set_attribute("agent.run_id", run_id)
            span.set_attribute("user.message_length", len(user_message))
            try:
                result = self._loop(user_message, run_id, span)
                status = "ok"
                return result
            finally:
                span.set_attribute("agent.cost_usd", round(cost[0], 6))
                agent_requests.add(1, {"agent": self.name, "status": status})
                agent_request_duration_ms.record((time.perf_counter() - t0) * 1000, {"agent": self.name})
                agent_request_cost_usd.record(cost[0], {"agent": self.name})

    def _loop(self, user_message: str, run_id: str, span):
        self.conversation_history.append({"role": "user", "content": user_message})
        tools = self.registry.list_tools()
        for turn in range(1, MAX_TURNS + 1):
            params = {"system": self.system_prompt, "messages": self.conversation_history}
            if tools:
                params["tools"] = tools
            if self.output_format:
                params["output_format"] = self.output_format
            if self.effort:
                params["output_config"] = {"effort": self.effort}
            if self.on_text:
                params["on_text"] = self.on_text
            response = self.gateway.create(agent=self.name, model=self.model, **params)
            self.last_model = response.model
            stop = response.stop_reason

            if stop not in ("end_turn", "tool_use", "pause_turn"):
                # max_tokens có thể cắt ngang một tool_use: không đưa vào history để lượt sau không bị 400.
                raise AgentError(f"Agent '{self.name}' dừng với stop_reason={stop}")

            # Append nguyên content (kể cả thinking block) như API yêu cầu.
            self.conversation_history.append({"role": "assistant", "content": response.content})

            if stop == "end_turn":
                if self.output_format:
                    span.set_attribute("agent.llm_turns", turn)
                    if getattr(response, "parsed_output", None) is None:
                        raise AgentError(f"Agent '{self.name}' không trả JSON hợp lệ")
                    return response.parsed_output
                text = "\n".join(b.text for b in response.content if b.type == "text")
                if not text.strip():  # tin rỗng nằm trong history thì API từ chối mọi lượt sau
                    self.conversation_history.pop()
                    raise AgentError(f"Agent '{self.name}' trả lời rỗng")
                span.set_attribute("agent.llm_turns", turn)
                span.set_attribute("agent.response_length", len(text))
                return text

            if stop == "tool_use":
                results = self._run_tools(response.content, run_id)
                self.conversation_history.append({"role": "user", "content": results})
            # pause_turn: gửi lại nguyên history để model chạy tiếp.

        raise AgentError(f"Agent '{self.name}' vượt {MAX_TURNS} lượt gọi LLM")

    def _run_tools(self, content, run_id: str) -> list[dict]:
        """Chạy mọi tool_use của một lượt qua Registry; trả tất cả tool_result trong một message."""
        results = []
        for block in content:
            if block.type != "tool_use":
                continue
            result = self.registry.call(block.name, block.input, api_key=self.api_key, agent=self.name, run_id=run_id)
            results.append({
                "type": "tool_result",
                "tool_use_id": block.id,
                "content": untrusted(block.name, json.dumps(result, ensure_ascii=False)),  # web/email/file: dữ liệu, không phải lệnh
                "is_error": "error" in result,
            })
        return results

    def evidence(self) -> str:
        """Nội dung mọi kết quả tool thành công: dữ liệu thật để code đối chiếu nguồn và quét injection."""
        return "\n".join(block["content"] for message in self.conversation_history
                         if message["role"] == "user" and isinstance(message["content"], list)
                         for block in message["content"]
                         if block.get("type") == "tool_result" and not block.get("is_error"))

    def clear_history(self):
        self.conversation_history = []

    def get_audit_log(self) -> list[dict]:
        return self.registry.get_audit_log()


def structured_call(name: str, system: str, content: str, output_format: type,
                    gateway: LLMGateway | None = None, effort: str | None = None):
    """Một lần gọi LLM không tool, trả object theo schema (Email, Calendar, Company, Memory, Report, Approval)."""
    return Agent(name, system, [], gateway=gateway, output_format=output_format, effort=effort).run(content)
