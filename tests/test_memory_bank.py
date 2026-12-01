"""Memory Bank với Qdrant in-memory + LLM giả: kiểm tra gộp (tạo/sửa/xóa), scope, revision, bỏ thao tác sai."""

import sqlite3

import pytest
from qdrant_client import QdrantClient

import agent
from config import EMBEDDING_DIM
from services import app_db, embedding, memory_bank, vectorstore
from services.memory_bank import MemoryOp, MemoryOps


@pytest.fixture
def llm(tmp_path, monkeypatch):
    """Trả list: test đẩy MemoryOps vào, mỗi lần remember() lấy ra một cái."""
    monkeypatch.setattr(vectorstore, "_client", QdrantClient(":memory:"))
    monkeypatch.setattr(app_db, "APP_DB_PATH", str(tmp_path / "app.db"))
    monkeypatch.setattr(embedding, "embed_texts", lambda texts: [[1.0] + [0.0] * (EMBEDDING_DIM - 1) for _ in texts])
    replies = []
    monkeypatch.setattr(agent, "structured_call", lambda *a, **k: replies.pop(0))
    return replies


def facts(scope):
    return sorted(m["text"] for m in memory_bank.recall(scope))


def test_merge_creates_updates_deletes_and_keeps_revisions(llm):
    llm.append(MemoryOps(ops=[MemoryOp(action="create", text="CEO là Nguyễn A"),
                              MemoryOp(action="create", text="Có 500 nhân sự")]))
    memory_bank.remember("fpt.com.vn", "briefing 1", "approval:1")
    assert facts("fpt.com.vn") == ["CEO là Nguyễn A", "Có 500 nhân sự"]

    stored = memory_bank.recall("fpt.com.vn")
    ceo = next(i for i, m in enumerate(stored) if m["text"].startswith("CEO"))
    staff = 1 - ceo
    llm.append(MemoryOps(ops=[
        MemoryOp(action="update", target=ceo, text="CEO là Trần B (từ 11/2026)"),
        MemoryOp(action="delete", target=staff),
        MemoryOp(action="delete", target=ceo),        # đụng fact lần 2: bỏ
        MemoryOp(action="update", target=9, text="x"),  # target không tồn tại: bỏ
        MemoryOp(action="update", target=staff, text=""),  # thiếu nội dung: bỏ
        MemoryOp(action="create", text="  "),            # rỗng: bỏ
    ]))
    changes = memory_bank.remember("fpt.com.vn", "briefing 2", "approval:2")

    assert [c["action"] for c in changes] == ["update", "delete"]
    assert facts("fpt.com.vn") == ["CEO là Trần B (từ 11/2026)"]
    with sqlite3.connect(app_db.APP_DB_PATH) as c:
        rows = c.execute("SELECT action, fact, previous FROM memory_revisions ORDER BY id").fetchall()
    assert rows[-2:] == [("update", "CEO là Trần B (từ 11/2026)", "CEO là Nguyễn A"), ("delete", "", "Có 500 nhân sự")]


def test_scope_isolates_companies(llm):
    llm += [MemoryOps(ops=[MemoryOp(action="create", text="Samsung VN có nhà máy ở Bắc Ninh")]),
            MemoryOps(ops=[MemoryOp(action="create", text="Vinamilk xuất khẩu sang 60 nước")])]
    memory_bank.remember("samsung.com", "x", "approval:1")
    memory_bank.remember("vinamilk.com.vn", "y", "approval:2")
    assert facts("samsung.com") == ["Samsung VN có nhà máy ở Bắc Ninh"]
    assert [m["text"] for m in memory_bank.recall("vinamilk.com.vn", query="xuất khẩu")] == ["Vinamilk xuất khẩu sang 60 nước"]
