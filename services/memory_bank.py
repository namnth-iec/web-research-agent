"""Memory Bank tự dựng (cùng ý tưởng với Memory Bank của Google Agent Platform).

Briefing đã duyệt → LLM so với các fact đã lưu của cùng scope (domain công ty) → tạo / sửa / xóa fact (xóa khi
mâu thuẫn với thông tin mới) → code kiểm từng thao tác rồi ghi Qdrant + một revision trong SQLite.

Chỉ executor gọi remember() sau khi người duyệt bấm Approve: email và trang web thô không bao giờ thành memory
(chống memory poisoning).
"""

import threading
import uuid
from collections import defaultdict
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from services import app_db, embedding, vectorstore

CATEGORY = "fact"
# shortcut: mọi fact cùng scope đều là ứng viên gộp (tối đa 200); scope lớn hơn thì lọc ứng viên bằng similarity.
MAX_FACTS = 200


class MemoryOp(BaseModel):
    action: Literal["create", "update", "delete"]
    target: int | None = Field(None, description="Số thứ tự của fact đã lưu (update/delete); null khi create.")
    text: str = Field("", description="Nội dung đầy đủ của fact (create/update); để trống khi delete.")


class MemoryOps(BaseModel):
    ops: list[MemoryOp]


SYSTEM = """You maintain long-term memory about ONE company for a B2B sales team. You get the facts already stored
(numbered) and a newly approved briefing. Return the operations that keep memory correct and short:
- create: a durable fact from the briefing that memory lacks. One fact per op, one sentence, keep names, numbers, dates.
- update: a stored fact the briefing refines or changes. target = its number, text = the full new fact.
- delete: a stored fact the briefing clearly contradicts or shows is no longer true. target = its number.
Skip facts already stored, meeting logistics that expire soon, and anything not about this company.
Return an empty list when nothing changes.
{rule}
Write facts in Vietnamese."""

_locks: defaultdict[str, threading.Lock] = defaultdict(threading.Lock)
_locks_guard = threading.Lock()


def recall(scope: str, query: str | None = None, top_k: int = 10) -> list[dict]:
    """Fact của một scope; có query thì xếp theo độ giống, không thì trả hết."""
    where = {"category": CATEGORY, "scope": scope}
    if query:
        return vectorstore.search_memory(embedding.embed_query(query), top_k, where)
    return vectorstore.list_all_memories(MAX_FACTS, where)


def remember(scope: str, text: str, source: str, gateway=None) -> list[dict]:
    """Gộp `text` (briefing đã duyệt) vào memory của `scope`. Trả các thay đổi đã áp dụng."""
    from agent import structured_call  # import muộn: agent → tools.memory → services.memory_bank
    from agents.pipeline_agents import UNTRUSTED_RULE, untrusted

    with _locks_guard:
        lock = _locks[scope]
    with lock:  # hai lần duyệt cùng công ty chạy song song sẽ gộp đè lên nhau
        stored = recall(scope)
        numbered = "\n".join(f"{i}. {m['text']}" for i, m in enumerate(stored)) or "(empty)"
        content = f"Stored facts:\n{numbered}\n\nApproved briefing:\n" + untrusted(source, text[:12000])
        ops = structured_call("memory_bank", SYSTEM.format(rule=UNTRUSTED_RULE), content, MemoryOps, gateway,
                              effort="low").ops
        return _apply(scope, stored, ops, source)


def _apply(scope: str, stored: list[dict], ops: list[MemoryOp], source: str) -> list[dict]:
    """Bỏ thao tác sai thay vì đoán: target không tồn tại, thiếu nội dung, hay đụng một fact hai lần."""
    changes, touched = [], set()
    for op in ops:
        text = op.text.strip()
        if op.action == "create":
            if text:
                changes.append({"action": "create", "id": str(uuid.uuid4()), "text": text, "previous": None})
            continue
        old = stored[op.target] if op.target is not None and 0 <= op.target < len(stored) else None
        if old is None or old["id"] in touched or (op.action == "update" and not text):
            continue
        touched.add(old["id"])
        changes.append({"action": op.action, "id": old["id"], "text": text, "previous": old["text"]})

    writes = [c for c in changes if c["action"] != "delete"]
    vectors = embedding.embed_texts([c["text"] for c in writes]) if writes else []
    now = datetime.now().isoformat(timespec="seconds")
    for change, vector in zip(writes, vectors):
        vectorstore.save_memory(change["text"], vector, point_id=change["id"],
                                metadata={"category": CATEGORY, "scope": scope, "source": source, "updated_at": now})
    deleted = [c["id"] for c in changes if c["action"] == "delete"]
    if deleted:
        vectorstore.delete_memories(deleted)
    for c in changes:
        app_db.add_memory_revision(c["id"], scope, c["action"], c["text"], c["previous"], source)
    return [{k: c[k] for k in ("action", "id", "text")} for c in changes]
