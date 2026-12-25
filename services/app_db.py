"""Trạng thái app (SQLite): runs, email đã xử lý (idempotent), hàng chờ duyệt, lịch sử chat, chi phí LLM theo ngày."""

import json
import os
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta

APP_DB_PATH = os.getenv("APP_DB_PATH", "data/app.db")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY, trigger TEXT, status TEXT, trace_id TEXT,
    started_at TEXT, finished_at TEXT, summary_json TEXT
);
CREATE TABLE IF NOT EXISTS processed_emails (
    message_id TEXT PRIMARY KEY, run_id TEXT, status TEXT, reason TEXT, processed_at TEXT
);
CREATE TABLE IF NOT EXISTS memory_revisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, memory_id TEXT, scope TEXT, action TEXT,
    fact TEXT, previous TEXT, source TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS approvals (
    id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, company TEXT, domain TEXT,
    payload_json TEXT, status TEXT DEFAULT 'pending', reviewer_note TEXT, result_json TEXT,
    created_at TEXT, decided_at TEXT
);
CREATE TABLE IF NOT EXISTS chat_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT, role TEXT, text TEXT, created_at TEXT
);
CREATE INDEX IF NOT EXISTS chat_messages_session ON chat_messages (session_id, id);
CREATE TABLE IF NOT EXISTS chat_files (
    session_id TEXT, name TEXT, text TEXT, created_at TEXT, PRIMARY KEY (session_id, name)
);
CREATE TABLE IF NOT EXISTS chat_feedback (
    message_id INTEGER PRIMARY KEY, session_id TEXT, model TEXT, rating INTEGER
);
CREATE TABLE IF NOT EXISTS llm_spend (day TEXT PRIMARY KEY, usd REAL NOT NULL);
"""


def _conn() -> sqlite3.Connection:
    os.makedirs(os.path.dirname(APP_DB_PATH) or ".", exist_ok=True)
    conn = sqlite3.connect(APP_DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    return conn


# Dòng 'processing' / 'executing' cũ hơn mức này là của tiến trình đã tắt giữa chừng: cho nhận lại.
_STALE = timedelta(hours=1)


def _stale_before() -> str:
    return (datetime.now() - _STALE).isoformat(timespec="seconds")


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _row(row) -> dict | None:
    if row is None:
        return None
    d = dict(row)
    for key in ("summary_json", "payload_json", "result_json"):
        if d.get(key):
            d[key.removesuffix("_json")] = json.loads(d.pop(key))
        else:
            d.pop(key, None)
    return d


def create_run(run_id: str, trigger: str, trace_id: str):
    with closing(_conn()) as c, c:
        c.execute("INSERT INTO runs (id, trigger, status, trace_id, started_at) VALUES (?, ?, 'running', ?, ?)",
                  (run_id, trigger, trace_id, _now()))


def finish_run(run_id: str, status: str, summary: dict):
    with closing(_conn()) as c, c:
        c.execute("UPDATE runs SET status = ?, finished_at = ?, summary_json = ? WHERE id = ?",
                  (status, _now(), json.dumps(summary, ensure_ascii=False), run_id))


def get_run(run_id: str) -> dict | None:
    with closing(_conn()) as c:
        return _row(c.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone())


def list_runs(limit: int = 20) -> list[dict]:
    with closing(_conn()) as c:
        return [_row(r) for r in c.execute("SELECT * FROM runs ORDER BY started_at DESC LIMIT ?", (limit,))]


def claim_email(message_id: str, run_id: str) -> bool:
    """Đánh dấu email đang xử lý; False nếu email đã được run khác nhận (job 8h và nút Run now không chạy trùng)."""
    with closing(_conn()) as c, c:
        cur = c.execute("INSERT INTO processed_emails VALUES (?, ?, 'processing', '', ?) "
                        "ON CONFLICT (message_id) DO UPDATE SET run_id = excluded.run_id, processed_at = excluded.processed_at "
                        "WHERE status = 'processing' AND processed_at < ?", (message_id, run_id, _now(), _stale_before()))
        return cur.rowcount == 1


def finish_email(message_id: str, status: str, reason: str = ""):
    with closing(_conn()) as c, c:
        c.execute("UPDATE processed_emails SET status = ?, reason = ? WHERE message_id = ?", (status, reason, message_id))


def release_email(message_id: str):
    """Email lỗi: xóa dấu để lần chạy sau thử lại."""
    with closing(_conn()) as c, c:
        c.execute("DELETE FROM processed_emails WHERE message_id = ?", (message_id,))


def create_approval(run_id: str, company: str, domain: str, payload: dict) -> int:
    with closing(_conn()) as c, c:
        cur = c.execute("INSERT INTO approvals (run_id, company, domain, payload_json, created_at) VALUES (?, ?, ?, ?, ?)",
                        (run_id, company, domain, json.dumps(payload, ensure_ascii=False), _now()))
        return cur.lastrowid


def get_approval(approval_id: int) -> dict | None:
    with closing(_conn()) as c:
        return _row(c.execute("SELECT a.*, r.trace_id FROM approvals a LEFT JOIN runs r ON r.id = a.run_id "
                              "WHERE a.id = ?", (approval_id,)).fetchone())


def list_approvals(status: str | None = None, limit: int = 50) -> list[dict]:
    with closing(_conn()) as c:
        if status:
            rows = c.execute("SELECT * FROM approvals WHERE status = ? ORDER BY id DESC LIMIT ?", (status, limit))
        else:
            rows = c.execute("SELECT * FROM approvals ORDER BY status IN ('pending', 'executing') DESC, id DESC LIMIT ?", (limit,))
        return [_row(r) for r in rows]


def claim_approval(approval_id: int) -> bool:
    """pending -> executing một cách nguyên tử: bấm Approve 2 lần (hoặc 2 tab) không gửi email 2 lần.
    Duyệt có lỗi, hoặc app tắt giữa lúc duyệt, thì được nhận lại để làm nốt."""
    with closing(_conn()) as c, c:
        cur = c.execute("UPDATE approvals SET status = 'executing', decided_at = ? WHERE id = ? AND "
                        "(status IN ('pending', 'approved_with_errors') OR (status = 'executing' AND decided_at < ?))",
                        (_now(), approval_id, _stale_before()))
        return cur.rowcount == 1


def finish_approval(approval_id: int, status: str, note: str, payload: dict, result: dict):
    with closing(_conn()) as c, c:
        c.execute(
            "UPDATE approvals SET status = ?, reviewer_note = ?, payload_json = ?, result_json = ?, decided_at = ? "
            "WHERE id = ?",
            (status, note, json.dumps(payload, ensure_ascii=False), json.dumps(result, ensure_ascii=False), _now(), approval_id),
        )


def add_memory_revision(memory_id: str, scope: str, action: str, fact: str, previous: str | None, source: str):
    """Mỗi lần Memory Bank tạo/sửa/xóa một fact: giữ bản cũ để khôi phục khi LLM gộp sai."""
    with closing(_conn()) as c, c:
        c.execute("INSERT INTO memory_revisions (memory_id, scope, action, fact, previous, source, created_at) "
                  "VALUES (?, ?, ?, ?, ?, ?, ?)", (memory_id, scope, action, fact, previous, source, _now()))


def chat_log(session_id: str, limit: int) -> list[dict]:
    """`limit` tin gần nhất (cũ trước), kèm id và đánh giá (1 like, -1 dislike, None chưa đánh giá)."""
    with closing(_conn()) as c:
        rows = c.execute("SELECT m.id, m.role, m.text AS content, f.rating FROM chat_messages m "
                         "LEFT JOIN chat_feedback f ON f.message_id = m.id "
                         "WHERE m.session_id = ? ORDER BY m.id DESC LIMIT ?", (session_id, limit)).fetchall()
    messages = [dict(r) for r in reversed(rows)]
    return messages[1:] if messages and messages[0]["role"] == "assistant" else messages  # LLM cần bắt đầu bằng user


def recent_chat(session_id: str, limit: int) -> list[dict]:
    """chat_log dạng message của LLM. Chỉ text: kết quả tool của lượt cũ không gửi lại."""
    return [{"role": m["role"], "content": m["content"]} for m in chat_log(session_id, limit)]


def save_chat(session_id: str, question: str, answer: str, retention_days: int, model: str = "") -> int:
    """Lưu một lượt hỏi đáp và xoá tin cũ hơn retention_days (chat có thể chứa dữ liệu khách). Trả id của câu trả lời."""
    now = _now()
    cutoff = (datetime.now() - timedelta(days=retention_days)).isoformat(timespec="seconds")
    insert = "INSERT INTO chat_messages (session_id, role, text, created_at) VALUES (?, ?, ?, ?)"
    with closing(_conn()) as c, c:
        c.execute(insert, (session_id, "user", question, now))
        message_id = c.execute(insert, (session_id, "assistant", answer, now)).lastrowid
        c.execute("INSERT INTO chat_feedback (message_id, session_id, model) VALUES (?, ?, ?)", (message_id, session_id, model))
        c.execute("DELETE FROM chat_messages WHERE created_at < ?", (cutoff,))
        c.execute("DELETE FROM chat_files WHERE created_at < ?", (cutoff,))
        c.execute("DELETE FROM chat_feedback WHERE message_id NOT IN (SELECT id FROM chat_messages)")
    return message_id


def rate_answer(session_id: str, message_id: int, rating: int | None) -> bool:
    """False nếu không có câu trả lời này trong session."""
    with closing(_conn()) as c, c:
        return c.execute("INSERT INTO chat_feedback (message_id, session_id, rating) "
                         "SELECT id, session_id, ? FROM chat_messages WHERE id = ? AND session_id = ? AND role = 'assistant' "
                         "ON CONFLICT (message_id) DO UPDATE SET rating = excluded.rating",
                         (rating, message_id, session_id)).rowcount > 0


def clear_chat(session_id: str):
    with closing(_conn()) as c, c:
        c.execute("DELETE FROM chat_messages WHERE session_id = ?", (session_id,))
        c.execute("DELETE FROM chat_files WHERE session_id = ?", (session_id,))
        c.execute("DELETE FROM chat_feedback WHERE session_id = ?", (session_id,))


def chat_files(session_id: str) -> dict[str, str]:
    """{tên file: nội dung chữ} người dùng đã tải lên trong cuộc trò chuyện này."""
    with closing(_conn()) as c:
        return {r["name"]: r["text"] for r in
                c.execute("SELECT name, text FROM chat_files WHERE session_id = ? ORDER BY rowid", (session_id,))}


def save_chat_file(session_id: str, name: str, text: str):
    """Tải lại file cùng tên thì thay bản cũ."""
    with closing(_conn()) as c, c:
        c.execute("INSERT OR REPLACE INTO chat_files (session_id, name, text, created_at) VALUES (?, ?, ?, ?)",
                  (session_id, name, text, _now()))


def add_spend(usd: float):
    with closing(_conn()) as c, c:
        c.execute("INSERT INTO llm_spend VALUES (?, ?) ON CONFLICT(day) DO UPDATE SET usd = usd + excluded.usd",
                  (date.today().isoformat(), usd))


def spent_today() -> float:
    with closing(_conn()) as c:
        row = c.execute("SELECT usd FROM llm_spend WHERE day = ?", (date.today().isoformat(),)).fetchone()
    return row["usd"] if row else 0.0
