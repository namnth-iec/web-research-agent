"""Orchestrator — code quyết định thứ tự agent, LLM không quyết định.

Email → lọc khách mới → (Web Research ‖ Company Info ‖ Calendar) → Memory → Report → kiểm tra nguồn → xuất file
→ Human Approval Agent → hàng chờ duyệt. Sau khi người duyệt bấm Approve, executor (key riêng) mới gửi email / lưu KB.
"""

import contextvars
import json
import re
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from email.utils import formatdate

from opentelemetry import trace

from agents import pipeline_agents as A
from agents.briefing import check_sources, render_markdown
from config import BRIEFING_RECIPIENT, PIPELINE_WORKERS
from llm_gateway import LLMGateway
from registry import ToolRegistry
from security.guard import redact_secrets
from services import app_db
from services.email_service import mark_processed
from telemetry import tracer
from tools.email import EXECUTOR_EMAIL_TOOLS
from tools.memory import EXECUTOR_KB_TOOLS
from tools.report import export_report_tool

SAMPLE_EMAILS = "data/sample_emails.json"
FREE_MAIL = {"gmail.com", "yahoo.com", "outlook.com", "hotmail.com", "icloud.com", "proton.me"}

EXECUTOR_KEY = "sk-approval-executor"
EXECUTOR_REGISTRY = ToolRegistry()
for _tool in EXECUTOR_EMAIL_TOOLS + EXECUTOR_KB_TOOLS + [export_report_tool]:
    EXECUTOR_REGISTRY.register(_tool)


def submit(pool: ThreadPoolExecutor, fn, *args):
    """Chạy fn trong thread nhưng giữ OTel context để span con nằm dưới span cha."""
    return pool.submit(contextvars.copy_context().run, fn, *args)


def load_sample_emails(cases: list[str] | None = None) -> list[dict]:
    """6 email mẫu ở cùng định dạng với fetch_new_emails (dùng cho demo/eval khi không đọc IMAP)."""
    with open(SAMPLE_EMAILS, encoding="utf-8") as f:
        samples = [s for s in json.load(f) if not cases or s["case"] in cases]
    emails = []
    for s in samples:
        att = s.get("attachment")
        emails.append({
            "uid": None,
            "message_id": f"<sample-{s['case']}@local>",
            "case": s["case"],
            "from_name": s["from_name"],
            "from_email": s["from_email"],
            "from_domain": s["from_email"].split("@")[1].lower(),
            "subject": s["subject"],
            "date": formatdate(localtime=True),
            "body": s["body"],
            "attachments": [att["filename"]] if att else [],
            "attachment_texts": {att["filename"]: att["markdown"]} if att else {},
        })
    return emails


def _fetch_inbox(run_id: str) -> list[dict]:
    result = A.call_tool("email", "fetch_new_emails", {"since_days": 1}, run_id)
    if "error" in result:
        raise RuntimeError(f"Không đọc được hộp thư: {result['error']}")
    emails = result["result"]["emails"]
    for email in emails:
        email["attachment_texts"] = {}
        for name in email["attachments"]:
            att = A.call_tool("email", "read_attachment", {"uid": email["uid"], "filename": name}, run_id)
            email["attachment_texts"][name] = att["result"]["content"] if "result" in att else f"(lỗi đọc file: {att['error'][:100]})"
    return emails


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:40] or "company"


def process_email(email: dict, run_id: str, gateway: LLMGateway) -> dict:
    """Một email → một approval item (hoặc bỏ qua có lý do)."""
    with tracer.start_as_current_span("pipeline.email") as span:
        span.set_attribute("email.from_domain", email["from_domain"])
        lead = A.email_agent(email, gateway)
        span.set_attribute("lead.company", lead.company_name)
        if not lead.is_business_lead:
            return {"status": "skipped", "reason": f"Không phải lead: {lead.skip_reason}"}

        domain = "" if email["from_domain"] in FREE_MAIL else email["from_domain"]
        crm = A.call_tool("company_info", "query_company", {"domain_or_name": domain or lead.company_name}, run_id)
        crm = crm.get("result", {"found": False})
        if crm.get("found") and crm["company"]["status"] == "customer":
            return {"status": "skipped", "company": lead.company_name,
                    "reason": f"Đã là khách hàng trong CRM ({crm['company']['domain']}), không cần briefing khách mới"}

        with ThreadPoolExecutor(max_workers=3) as pool:
            web_f = submit(pool, A.web_research_agent, lead, domain, run_id, gateway)
            company_f = submit(pool, A.company_info_agent, crm, gateway)
            meeting_f = submit(pool, A.calendar_agent, lead, domain, run_id, gateway)
            web, fetched_urls = web_f.result()
            company, meeting = company_f.result(), meeting_f.result()

        memory = A.memory_agent(lead, web, company, run_id, gateway)
        briefing = A.report_agent(lead, email, web, company, meeting, memory, gateway)
        removed = check_sources(briefing, fetched_urls)
        markdown, sources = render_markdown(briefing, lead, email, domain)
        markdown, secrets = redact_secrets(markdown)

        exported = A.call_tool("report", "export_report",
                               {"markdown": markdown, "name": f"{run_id[:8]}_{_slug(domain or lead.company_name)}"}, run_id)
        files = exported.get("result", {}).get("files", {})

        flags = [f"Email chứa câu ra lệnh cho AI: {s}" for s in lead.suspicious_instructions]
        flags += [f"Đã che secret trong briefing: {s}" for s in secrets]
        if removed:
            flags.append(f"Đã loại {removed} nguồn không có trong kết quả tìm kiếm thật")
        if "error" in exported:
            flags.append(f"Xuất file lỗi: {exported['error'][:150]}")
        review = A.approval_agent(markdown, flags, gateway)

        approval_id = app_db.create_approval(run_id, briefing.company_name, domain, {
            "message_id": email["message_id"],
            "case": email.get("case"),
            "email_subject": email["subject"],
            "from_email": email["from_email"],
            "lead": lead.model_dump(),
            "briefing": briefing.model_dump(),
            "markdown": markdown,
            "files": files,
            "sources": sources,
            "fetched_url_count": len(fetched_urls),
            "removed_sources": removed,
            "flags": flags,
            "review": review.model_dump(),
            "web_notes": web.notes,
        })
        return {"status": "pending_approval", "company": briefing.company_name, "approval_id": approval_id,
                "recommendation": review.recommendation}


def run_pipeline(trigger: str = "manual", emails: list[dict] | None = None, force: bool = False,
                 run_id: str | None = None, gateway: LLMGateway | None = None) -> dict:
    """emails=None: đọc IMAP. force=True: xử lý lại cả email đã xử lý (eval/demo)."""
    run_id = run_id or uuid.uuid4().hex
    gateway = gateway or LLMGateway()
    started = datetime.now()
    with tracer.start_as_current_span("pipeline.run") as span:
        span.set_attribute("pipeline.run_id", run_id)
        span.set_attribute("pipeline.trigger", trigger)
        app_db.create_run(run_id, trigger, format(span.get_span_context().trace_id, "032x"))
        outcomes = []
        try:
            from_inbox = emails is None
            emails = _fetch_inbox(run_id) if from_inbox else emails
            todo = []
            for email in emails:
                if force or app_db.claim_email(email["message_id"], run_id):
                    todo.append(email)
                else:
                    outcomes.append({"message_id": email["message_id"], "status": "duplicate",
                                     "reason": "Email đã được xử lý ở run trước"})

            def handle(email):
                try:
                    out = process_email(email, run_id, gateway)
                    if not force:
                        app_db.finish_email(email["message_id"], out["status"], out.get("reason", ""))
                    if from_inbox and email.get("uid"):
                        mark_processed(email["uid"])
                except Exception as e:  # một email lỗi không làm hỏng cả run
                    trace.get_current_span().record_exception(e)
                    if not force:
                        app_db.release_email(email["message_id"])
                    out = {"status": "error", "reason": f"{type(e).__name__}: {str(e)[:300]}"}
                return {"message_id": email["message_id"], "from": email["from_email"], **out}

            with ThreadPoolExecutor(max_workers=PIPELINE_WORKERS) as pool:
                outcomes += [f.result() for f in [submit(pool, handle, e) for e in todo]]
            status = "failed" if todo and all(o["status"] == "error" for o in outcomes) else "done"
        except Exception as e:
            span.record_exception(e)
            span.set_status(trace.StatusCode.ERROR, str(e)[:200])
            outcomes.append({"status": "error", "reason": f"{type(e).__name__}: {str(e)[:300]}"})
            status = "failed"

        summary = {"emails": len(emails or []), "outcomes": outcomes,
                   "duration_s": round((datetime.now() - started).total_seconds(), 1)}
        span.set_attribute("pipeline.status", status)
        app_db.finish_run(run_id, status, summary)
        return {"run_id": run_id, "status": status, **summary}


def decide(approval_id: int, decision: str, send_email: bool = True, save_kb: bool = True,
           edited_markdown: str | None = None, note: str = "") -> dict:
    """Executor sau khi NGƯỜI duyệt. Chỉ ở đây mới dùng key có email:send / kb:write."""
    item = app_db.get_approval(approval_id)
    if not item:
        raise KeyError(f"Không có approval {approval_id}")
    if not app_db.claim_approval(approval_id):
        raise ValueError(f"Approval {approval_id} đã được xử lý (status={item['status']})")
    payload = item["payload"]
    result = {}
    with tracer.start_as_current_span("approval.execute") as span:
        span.set_attribute("approval.id", approval_id)
        span.set_attribute("approval.decision", decision)
        if decision != "approve":
            app_db.finish_approval(approval_id, "rejected", note, payload, {"action": "rejected"})
            return {"status": "rejected"}

        if edited_markdown and edited_markdown != payload["markdown"]:
            payload["markdown"], secrets = redact_secrets(edited_markdown)
            result["edited"] = True
            out = EXECUTOR_REGISTRY.call("export_report", {"markdown": payload["markdown"],
                                                           "name": f"{item['run_id'][:8]}_{approval_id}_edited"},
                                         api_key="sk-report-agent", agent="human_approval")
            payload["files"] = out.get("result", {}).get("files", payload["files"])

        if send_email:
            attachments = [p for fmt, p in payload["files"].items() if fmt in ("docx", "pdf")]
            result["send_email"] = EXECUTOR_REGISTRY.call("send_email", {
                "to": BRIEFING_RECIPIENT,  # cố định từ config: nội dung email/LLM không đổi được người nhận
                "subject": f"[Briefing] {item['company']}: {payload['email_subject']}"[:200],
                "body_markdown": payload["markdown"],
                "attachments": attachments,
            }, api_key=EXECUTOR_KEY, agent="approval_executor")
        if save_kb:
            result["save_kb"] = EXECUTOR_REGISTRY.call("save_to_kb", {
                "company": item["company"], "domain": item["domain"] or _slug(item["company"]),
                "markdown": payload["markdown"],
            }, api_key=EXECUTOR_KEY, agent="approval_executor")

        failed = [k for k, v in result.items() if isinstance(v, dict) and "error" in v]
        status = "approved_with_errors" if failed else "approved"
        app_db.finish_approval(approval_id, status, note, payload, result)
        return {"status": status, "result": result}
