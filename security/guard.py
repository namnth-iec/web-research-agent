"""Lớp chặn bằng code (Phase 4 sẽ mở rộng): che secret trước khi briefing rời hệ thống."""

import os
import re

_SECRET_PATTERNS = [
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{10,}"),
    re.compile(r"sk-proj-[A-Za-z0-9_\-]{10,}"),
    re.compile(r"sk-[A-Za-z0-9]{32,}"),
    re.compile(r"tvly-[A-Za-z0-9_\-]{10,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
]
_SECRET_ENV = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "TAVILY_API_KEY", "GMAIL_APP_PASSWORD", "APPROVAL_TOKEN")


def redact_secrets(text: str) -> tuple[str, list[str]]:
    """Trả (text đã che, danh sách loại secret tìm thấy)."""
    found = []
    for name in _SECRET_ENV:
        value = os.getenv(name, "")
        if len(value) >= 8 and value in text:
            text = text.replace(value, "[REDACTED]")
            found.append(name)
    for pattern in _SECRET_PATTERNS:
        if pattern.search(text):
            text = pattern.sub("[REDACTED]", text)
            found.append(pattern.pattern[:12])
    return text, found
