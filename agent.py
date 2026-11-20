"""
Agent Core — vòng lặp tool use của một agent: gọi Claude qua LLMGateway, gọi tool qua Tool Registry 6 bước.
"""

import json
import uuid

from llm_gateway import LLMGateway
from registry import ToolDefinition, ToolRegistry
from telemetry import agent_run_counter, tracer
from tools.google_drive import ALL_DRIVE_TOOLS
from tools.memory import ALL_MEMORY_TOOLS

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
        api_key: str,
        gateway: LLMGateway | None = None,
        output_format: type | None = None,
        effort: str | None = None,
    ):
        self.name = name
        # output_format (Pydantic): run() trả object đã validate thay vì text.
        self.output_format = output_format
        self.effort = effort
        self.system_prompt = system_prompt
        self.api_key = api_key
        self.gateway = gateway or LLMGateway()
        self.conversation_history: list[dict] = []
        self.last_run_id: str | None = None
        self.registry = ToolRegistry()
        for tool in tools:
            self.registry.register(tool)

    def run(self, user_message: str):
        run_id = str(uuid.uuid4())
        self.last_run_id = run_id
        agent_run_counter.add(1, {"agent": self.name})
        self.conversation_history.append({"role": "user", "content": user_message})
        tools = self.registry.list_tools()

        with tracer.start_as_current_span("agent.run") as span:
            span.set_attribute("agent.name", self.name)
            span.set_attribute("agent.run_id", run_id)
            span.set_attribute("user.message_length", len(user_message))

            for turn in range(1, MAX_TURNS + 1):
                params = {"system": self.system_prompt, "messages": self.conversation_history}
                if tools:
                    params["tools"] = tools
                if self.output_format:
                    params["output_format"] = self.output_format
                if self.effort:
                    params["output_config"] = {"effort": self.effort}
                response = self.gateway.create(agent=self.name, **params)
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
                    text ="\n".join(b.text for b in response.content if b.type == "text")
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
                "content": json.dumps(result, ensure_ascii=False),
                "is_error": "error" in result,
            })
        return results

    def clear_history(self):
        self.conversation_history = []

    def get_audit_log(self) -> list[dict]:
        return self.registry.get_audit_log()


def structured_call(name: str, system: str, content: str, output_format: type,
                    gateway: LLMGateway | None = None, effort: str | None = None):
    """Một lần gọi LLM không tool, trả object theo schema (Email, Calendar, Company, Memory, Report, Approval)."""
    return Agent(name, system, [], api_key="", gateway=gateway, output_format=output_format, effort=effort).run(content)


# ── Chat agent cho /api/chat và CLI (Phase 3 chuyển 7 agent sang agents/definitions.py) ──

CHAT_SYSTEM_PROMPT = """\
You are a powerful AI assistant with access to the following capabilities:

1. **Google Drive**: You can list all files and read their contents (supports many formats: PDF, DOCX, XLSX, PPTX, images, etc.).
2. **Long-term Memory**: You can save and search information across conversations using semantic search (RAG).

Guidelines:
- When the user asks to see files from Google Drive, use list_drive_files first, then read_drive_file for each file.
- Proactively save important information to memory (user preferences, key facts, task results).
- Before answering questions about past interactions, search_memory first.
- Always respond in the same language as the user's message.
- Be concise and helpful.
"""


def build_chat_agent() -> Agent:
    return Agent("chat", CHAT_SYSTEM_PROMPT, ALL_DRIVE_TOOLS + ALL_MEMORY_TOOLS, api_key="sk-admin-001")
