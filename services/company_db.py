"""Company DB - SQLite nội bộ (giả lập CRM), tạo từ data/seed.sql ở lần dùng đầu."""

import os
import sqlite3
import threading
from contextlib import closing

from config import COMPANY_DB_PATH

SEED_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "seed.sql")


_init_lock = threading.Lock()


def _connect() -> sqlite3.Connection:
    # Lock: pipeline xử lý nhiều email song song; không có lock thì thread khác có thể đọc DB khi seed chưa xong.
    with _init_lock:
        fresh = not os.path.exists(COMPANY_DB_PATH)
        os.makedirs(os.path.dirname(COMPANY_DB_PATH) or ".", exist_ok=True)
        conn = sqlite3.connect(COMPANY_DB_PATH)
        conn.row_factory = sqlite3.Row
        if fresh:
            with open(SEED_FILE, encoding="utf-8") as f:
                conn.executescript(f.read())
    return conn


def query_company(domain_or_name: str) -> dict:
    """Tìm công ty theo domain (khớp cả subdomain, vd vn.bosch.com) hoặc theo phần đầu của tên."""
    key = domain_or_name.strip().lower()
    if not key:  # chuỗi rỗng khớp mọi công ty
        return {"found": False, "query": domain_or_name}
    with closing(_connect()) as conn:
        row = conn.execute(
            "SELECT * FROM companies WHERE ? = domain OR ? LIKE '%.' || domain OR instr(lower(name), ?) = 1",
            (key, key, key),
        ).fetchone()
        if not row:
            return {"found": False, "query": domain_or_name}
        domain = row["domain"]
        contacts = conn.execute("SELECT email, name, title FROM contacts WHERE company_domain = ?", (domain,)).fetchall()
        interactions = conn.execute(
            "SELECT date, channel, summary FROM interactions WHERE company_domain = ? ORDER BY date DESC", (domain,)
        ).fetchall()
    return {
        "found": True,
        "company": dict(row),
        "contacts": [dict(c) for c in contacts],
        "interactions": [dict(i) for i in interactions],
    }
