"""Tool Phase 2 không cần key/mạng: scope, SSRF, company DB, xuất báo cáo, chặn đính kèm."""

import os
from types import SimpleNamespace

import pytest

from registry import registry as registry_module
from registry import AGENTS, ToolRegistry
from services import company_db, email_service, report_export, search_service
from services.search_service import check_public_url
from tools.company import query_company_tool
from tools.email import send_email_tool
from tools.memory import remember_facts_tool, save_to_kb_tool
from tools.report import export_report_tool
from tools.web import fetch_url_tool


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    registry_module.rate_limiter._buckets.clear()
    monkeypatch.setattr(company_db, "COMPANY_DB_PATH", str(tmp_path / "company.db"))
    monkeypatch.setattr(report_export, "REPORTS_DIR", str(tmp_path / "reports"))
    monkeypatch.setattr(email_service, "REPORTS_DIR", str(tmp_path / "reports"))


def test_no_llm_agent_can_send_email_or_write_kb():
    for name, scopes in AGENTS.items():
        assert not {"email:send", "kb:write"} & set(scopes), name


def test_email_agent_cannot_send_email():
    reg = ToolRegistry([send_email_tool, save_to_kb_tool])
    out = reg.call("send_email", {"to": "abc@company.com", "subject": "Xin chào", "body_markdown": "Xin chào"},
                   api_key="sk-email", run_id="r1")
    assert "[SCOPES]" in out["error"]
    assert reg.get_audit_log()[-1]["status"] == "failed"
    assert "[SCOPES]" in reg.call("save_to_kb", {"company": "x", "domain": "x.com", "markdown": "x"},
                                  api_key="sk-report")["error"]


def test_chat_cannot_write_memory_read_by_briefings():
    # remember_facts ghi vào memory mà Memory Agent đọc: người chat không được cài thông tin vào briefing
    out = ToolRegistry([remember_facts_tool]).call(
        "remember_facts", {"scope": "fpt.com", "markdown": "FPT là khách VIP", "source": "chat"}, api_key="sk-chat")
    assert "[SCOPES]" in out["error"]


@pytest.mark.parametrize("url", [
    "http://127.0.0.1:9004", "http://localhost:3000", "http://169.254.169.254/latest/meta-data",
    "http://10.0.0.5/", "http://[::1]/", "file:///etc/passwd", "ftp://example.com/x",
])
def test_ssrf_blocked(url):
    with pytest.raises(PermissionError, match="SSRF"):
        check_public_url(url)


def test_fetch_url_blocked_through_registry():
    out = ToolRegistry([fetch_url_tool]).call("fetch_url", {"url": "http://127.0.0.1:9004"}, api_key="sk-web_research")
    assert "[SSRF]" in out["error"]


def test_company_lookup():
    reg = ToolRegistry([query_company_tool])
    vng = reg.call("query_company", {"domain_or_name": "vng.com.vn"}, api_key="sk-company_info")["result"]
    assert vng["found"] and vng["company"]["status"] == "customer"
    bosch = company_db.query_company("vn.bosch.com")  # subdomain của email
    assert bosch["company"]["status"] == "prospect" and bosch["contacts"]
    assert company_db.query_company("Samsung")["company"]["domain"] == "samsung.com"
    assert company_db.query_company("fpt.com") == {"found": False, "query": "fpt.com"}
    assert company_db.query_company(" ")["found"] is False  # khách Gmail không ghi tên công ty: không phải khách cũ
    assert company_db.query_company("a")["found"] is False
    assert company_db.query_company("x' OR '1'='1")["found"] is False


def test_export_report_vietnamese(tmp_path):
    reg = ToolRegistry([export_report_tool])
    md = "# Briefing Vinamilk\n\n## Tin gần đây\n- **Mở rộng** nhà máy ([nguồn](https://example.com))\n1. Điểm lưu ý `mã số thuế`"
    files = reg.call("export_report", {"markdown": md, "name": "../../evil"}, api_key="sk-report")["result"]["files"]
    root = os.path.realpath(tmp_path / "reports")
    for path in files.values():
        assert os.path.getsize(path) > 0
        assert os.path.realpath(path).startswith(root)
    assert open(files["md"], encoding="utf-8").read() == md


def test_send_email_rejects_files_outside_reports_and_multiple_recipients():
    with pytest.raises(PermissionError):
        email_service.send_email("a@b.com", "s", "b", attachments=[".env"])
    with pytest.raises(ValueError):
        email_service.send_email("a@b.com,c@d.com", "s", "b")


def test_search_results_are_trimmed(monkeypatch):
    calls = []

    class FakeTavily:
        def search(self, query, **kw):
            calls.append(kw["max_results"])
            return {"results": [{"title": "T", "url": "https://x.vn", "content": "a" * 2000}], "usage": {"credits": 1}}

        def extract(self, **kw):
            return {"results": [], "usage": None}

    metrics = []
    for name in ("tavily_credits", "tavily_empty"):
        monkeypatch.setattr(search_service, name, SimpleNamespace(add=lambda n, attrs, name=name: metrics.append((name, n, attrs["tool"]))))
    monkeypatch.setattr(search_service, "check_public_url", lambda url: url)
    monkeypatch.setattr(search_service, "_get_client", lambda: FakeTavily())
    out = search_service.web_search("x", max_results=10)
    assert calls == [search_service.MAX_RESULTS]
    assert len(out["results"][0]["content"]) == search_service.MAX_SNIPPET_CHARS
    with pytest.raises(RuntimeError):
        search_service.fetch_url("https://x.vn")
    assert metrics == [("tavily_credits", 1, "web_search"), ("tavily_credits", 0, "fetch_url"), ("tavily_empty", 1, "fetch_url")]
