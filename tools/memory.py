"""
Memory Tools - Long-term memory using RAG (embed + vector search).
"""

import uuid
from datetime import datetime
from registry.models import ToolDefinition
from services import embedding, memory_bank, vectorstore


# ============================================================
# Tool 1: SAVE MEMORY
# ============================================================

def save_memory(content: str, category: str = "general") -> dict:
    """Save information to long-term memory."""
    vector = embedding.embed_query(content)
    metadata = {
        "category": category,
        "created_at": datetime.now().isoformat(),
    }
    vectorstore.save_memory(text=content, embedding=vector, metadata=metadata)
    return {
        "status": "saved",
        "content_preview": content[:100],
        "category": category,
    }


save_memory_tool = ToolDefinition(
    name="save_memory",
    description=(
        "Save important information to long-term memory for future reference. "
        "Use this to remember facts, user preferences, conversation insights, "
        "or any information that should persist across conversations. "
        "Provide a category to organize memories (e.g., 'user_preference', 'fact', 'task')."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "content": {
                "type": "string",
                "description": "The information to remember.",
            },
            "category": {
                "type": "string",
                "description": "Category for organizing the memory (e.g., 'user_preference', 'fact', 'task', 'general').",
            },
        },
        "required": ["content"],
    },
    required_scopes=["memory:write"],
    handler=save_memory,
)


# ============================================================
# Tool 2: SEARCH MEMORY
# ============================================================

def search_memory(query: str, top_k: int = 5) -> dict:
    """Search long-term memory for relevant information."""
    vector = embedding.embed_query(query)
    results = vectorstore.search_memory(query_vector=vector, top_k=top_k)
    return {
        "query": query,
        "results_count": len(results),
        "memories": results,
    }


search_memory_tool = ToolDefinition(
    name="search_memory",
    description=(
        "Search long-term memory for previously saved information. "
        "Uses semantic search to find the most relevant memories. "
        "Use this to recall facts, user preferences, or past interactions."
    ),
    input_schema={
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "Search query to find relevant memories.",
            },
            "top_k": {
                "type": "integer",
                "description": "Number of results to return (default: 5).",
            },
        },
        "required": ["query"],
    },
    required_scopes=["memory:read"],
    handler=search_memory,
)


# ============================================================
# Tool 3: SAVE TO KNOWLEDGE BASE (chỉ executor sau khi duyệt)
# ============================================================

KB_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_DNS, "kb.web-research-agent")


def save_to_kb(company: str, domain: str, markdown: str) -> dict:
    """Lưu briefing đã duyệt; id = uuid5(domain) nên lưu lại cùng công ty sẽ ghi đè, không tạo bản trùng."""
    domain = domain.strip().lower()
    vector = embedding.embed_query(markdown[:6000])
    point_id = str(uuid.uuid5(KB_NAMESPACE, domain))
    vectorstore.save_memory(
        text=markdown,
        embedding=vector,
        metadata={"category": "company_profile", "company": company, "domain": domain,
                  "created_at": datetime.now().isoformat()},
        point_id=point_id,
    )
    return {"status": "saved", "company": company, "domain": domain, "id": point_id}


save_to_kb_tool = ToolDefinition(
    name="save_to_kb",
    description="Save an approved company briefing to the knowledge base (one entry per company domain).",
    input_schema={
        "type": "object",
        "properties": {
            "company": {"type": "string"},
            "domain": {"type": "string"},
            "markdown": {"type": "string"},
        },
        "required": ["company", "domain", "markdown"],
    },
    required_scopes=["kb:write"],
    handler=save_to_kb,
)


# ============================================================
# Tool 4 + 5: MEMORY BANK (fact theo công ty, gộp/sửa/xóa khi có briefing mới đã duyệt)
# ============================================================

def recall_memories(scope: str, query: str = "") -> dict:
    return {"scope": scope, "facts": [m["text"] for m in memory_bank.recall(scope, query or None)]}


recall_memories_tool = ToolDefinition(
    name="recall_memories",
    description="Facts remembered about one company (scope = its email domain), optionally ranked by a query.",
    input_schema={
        "type": "object",
        "properties": {"scope": {"type": "string"}, "query": {"type": "string"}},
        "required": ["scope"],
    },
    required_scopes=["memory:read"],
    handler=recall_memories,
)


def remember_facts(scope: str, markdown: str, source: str) -> dict:
    return {"scope": scope, "changes": memory_bank.remember(scope, markdown, source)}


remember_facts_tool = ToolDefinition(
    name="remember_facts",
    description="Merge an approved briefing into the company's memory (create, update or delete facts).",
    input_schema={
        "type": "object",
        "properties": {"scope": {"type": "string"}, "markdown": {"type": "string"}, "source": {"type": "string"}},
        "required": ["scope", "markdown", "source"],
    },
    required_scopes=["kb:write"],  # chỉ executor sau khi người duyệt: dữ liệu chưa duyệt không thành memory
    handler=remember_facts,
)


ALL_MEMORY_TOOLS = [save_memory_tool, search_memory_tool, recall_memories_tool]
EXECUTOR_KB_TOOLS = [save_to_kb_tool, remember_facts_tool]
