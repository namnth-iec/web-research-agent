"""Gọi thử từng tool qua ToolRegistry bằng đúng key của agent. Tool chưa có key/credential sẽ báo lỗi rõ ràng.

Chạy: .venv/Scripts/python scripts/smoke_tools.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from registry.registry import ToolRegistry  # noqa: E402
from tools.calendar import ALL_CALENDAR_TOOLS  # noqa: E402
from tools.company import ALL_COMPANY_TOOLS  # noqa: E402
from tools.email import ALL_EMAIL_TOOLS  # noqa: E402
from tools.report import ALL_REPORT_TOOLS  # noqa: E402
from tools.web import ALL_WEB_TOOLS  # noqa: E402

CASES = [
    ("query_company", {"domain_or_name": "samsung.com"}, "sk-company-agent"),
    ("export_report", {"markdown": "# Smoke test\n\nTiếng Việt có dấu: ổn định, nghiên cứu.", "name": "smoke"}, "sk-report-agent"),
    ("web_search", {"query": "Vinamilk", "max_results": 2}, "sk-web-agent"),
    ("news_search", {"query": "Vinamilk", "max_results": 2}, "sk-web-agent"),
    ("fetch_url", {"url": "https://www.vinamilk.com.vn"}, "sk-web-agent"),
    ("list_upcoming_events", {"days_ahead": 30}, "sk-calendar-agent"),
    ("fetch_new_emails", {"since_days": 3}, "sk-email-agent"),
]

reg = ToolRegistry()
for t in ALL_COMPANY_TOOLS + ALL_REPORT_TOOLS + ALL_WEB_TOOLS + ALL_CALENDAR_TOOLS + ALL_EMAIL_TOOLS:
    reg.register(t)

summary = []
for name, args, key in CASES:
    out = reg.call(name, args, api_key=key, agent="smoke")
    summary.append((name, "OK" if "result" in out else "ERROR: " + out["error"][:120]))

print("\n===== SMOKE SUMMARY =====")
for name, status in summary:
    print(f"{name:22} {status}")
