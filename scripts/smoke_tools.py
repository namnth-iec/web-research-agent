"""Gọi thử từng tool qua ToolRegistry bằng đúng key của agent. Tool chưa có key/credential sẽ báo lỗi rõ ràng.

Chạy: .venv/Scripts/python scripts/smoke_tools.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agents.pipeline_agents import call_tool  # noqa: E402

CASES = [
    ("company_info", "query_company", {"domain_or_name": "samsung.com"}),
    ("report", "export_report", {"markdown": "# Smoke test\n\nTiếng Việt có dấu: ổn định, nghiên cứu.", "name": "smoke"}),
    ("web_research", "web_search", {"query": "Vinamilk", "max_results": 2}),
    ("web_research", "news_search", {"query": "Vinamilk", "max_results": 2}),
    ("web_research", "fetch_url", {"url": "https://www.vinamilk.com.vn"}),
    ("calendar", "list_upcoming_events", {"days_ahead": 30}),
    ("email", "fetch_new_emails", {"since_days": 3}),
]

summary = []
for agent, name, args in CASES:
    out = call_tool(agent, name, args)
    summary.append((name, "OK" if "result" in out else "ERROR: " + out["error"][:120]))

print("\n===== SMOKE SUMMARY =====")
for name, status in summary:
    print(f"{name:22} {status}")
