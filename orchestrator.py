"""Orchestrator — code quyết định thứ tự agent, LLM không quyết định.

Email → lọc khách mới → (Web Research ‖ Company Info ‖ Calendar) → Memory → Report → kiểm tra nguồn → xuất file
→ Human Approval Agent → hàng chờ duyệt. Sau khi người duyệt bấm Approve, approvals.decide mới gửi email / lưu KB.
"""

import contextvars
import json
import logging
import re
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from email.utils import formatdate

from opentelemetry import trace

from agents import pipeline_agents as A
from agents.briefing import check_sources, render_markdown, strip_unknown_urls, urls_in
from config import PIPELINE_WORKERS
from llm_gateway import LLMGateway, cost_meter
from security.guard import scan_inputs
from security.sanitize import sanitize_output
from services import app_db
from services.email_service import mark_processed
from telemetry import approval_counter, pipeline_cost_usd, pipeline_duration_ms, pipeline_runs, tracer

SAMPLE_EMAILS = "data/sample_emails.json"
FREE_MAIL = {"gmail.com", "yahoo.com", "outlook.com", "hotmail.com", "icloud.com", "proton.me"}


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
    # 7 ngày: máy tắt vài hôm hoặc email lỗi hôm trước vẫn được xử lý; claim_email chặn chạy trùng.
    result = A.call_tool("email", "fetch_new_emails", {"since_days": 7}, run_id)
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
        # Khóa memory/KB, approvals dùng lại khi duyệt. Hộp thư miễn phí: theo địa chỉ, vì tên công ty có thể trống hoặc trùng.
        company_key = domain or email["from_email"].lower()
        crm = A.call_tool("company_info", "query_company", {"domain_or_name": domain or lead.company_name}, run_id)
        crm = crm.get("result", {"found": False})
        if crm.get("found") and crm["company"]["status"] == "customer":
            return {"status": "skipped", "company": lead.company_name,
                    "reason": f"Đã là khách hàng trong CRM ({crm['company']['domain']}), không cần briefing khách mới"}

        with ThreadPoolExecutor(max_workers=3) as pool:
            web_f = submit(pool, A.web_research_agent, lead, domain, run_id, gateway)
            company_f = submit(pool, A.company_info_agent, crm, gateway)
            meeting_f = submit(pool, A.calendar_agent, lead, domain, run_id, gateway)
            (web, evidence), company, meeting = web_f.result(), company_f.result(), meeting_f.result()

        memory = A.memory_agent(lead, web, company, company_key, run_id, gateway)
        briefing = A.report_agent(lead, email, web, company, meeting, memory, gateway)
        fetched_urls = urls_in(evidence)
        removed = check_sources(briefing, fetched_urls)
        markdown, sources = render_markdown(briefing, lead, email, domain)
        markdown, stripped = strip_unknown_urls(markdown, fetched_urls)
        removed += stripped
        markdown, redacted = sanitize_output(markdown)
        exported = A.call_tool("report", "export_report",
                               {"markdown": markdown, "name": f"{run_id[:8]}_{_slug(company_key)}"}, run_id)

        # Cờ do code phát hiện, mức độ do code gán (cùng thang block/check/note với Approval Agent)
        security, injected = scan_inputs(email, evidence, lead.suspicious_instructions)
        flags = [{"severity": "block" if injected else "check", "text": f} for f in security]
        flags += [{"severity": "note", "text": f"Đã che secret / gỡ ảnh markdown trong briefing: {r}"} for r in redacted]
        if not domain:
            flags.append({"severity": "check", "text": "Email từ hộp thư miễn phí: không xác minh được công ty qua "
                                                       "domain, thông tin web có thể là công ty khác trùng tên"})
        if removed:
            flags.append({"severity": "note", "text": f"Đã loại {removed} nguồn không có trong kết quả tìm kiếm thật"})
        if "error" in exported:
            flags.append({"severity": "note", "text": f"Xuất file lỗi: {exported['error'][:150]}"})
        review = A.approval_agent(markdown, [f["text"] for f in flags], injected, gateway)

        approval_id = app_db.create_approval(run_id, briefing.company_name, company_key, {
            "message_id": email["message_id"],
            "case": email.get("case"),
            "email_subject": email["subject"],
            "from_email": email["from_email"],
            "free_mail": not domain,
            "email_body": email["body"],
            "attachments": email["attachments"],
            "lead": lead.model_dump(),
            "crm_status": company.status,
            "meeting": meeting.model_dump(),
            "briefing": briefing.model_dump(),
            "markdown": markdown,
            "files": exported.get("result", {}).get("files", {}),
            "sources": sources,
            "fetched_url_count": len(fetched_urls),
            "removed_sources": removed,
            "flags": flags,
            "injected": injected,
            "review": review.model_dump(),
            "web_notes": web.notes,
        })
        approval_counter.add(1, {"status": "pending"})
        return {"status": "pending_approval", "company": briefing.company_name, "approval_id": approval_id,
                "recommendation": review.recommendation}


def run_pipeline(trigger: str = "manual", emails: list[dict] | None = None, force: bool = False,
                 run_id: str | None = None, gateway: LLMGateway | None = None) -> dict:
    """emails=None: đọc IMAP. force=True: xử lý lại cả email đã xử lý (eval/demo)."""
    run_id = run_id or uuid.uuid4().hex
    gateway = gateway or LLMGateway()
    t0 = time.perf_counter()
    with cost_meter() as cost, tracer.start_as_current_span("pipeline.run") as span:
        span.set_attribute("pipeline.run_id", run_id)
        span.set_attribute("pipeline.trigger", trigger)
        span.set_attribute("prompt.version", A.PROMPT_VERSION)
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
                except Exception as e:  # một email lỗi không làm hỏng cả run
                    trace.get_current_span().record_exception(e)
                    if not force:
                        app_db.release_email(email["message_id"])
                    out = {"status": "error", "reason": f"{type(e).__name__}: {str(e)[:300]}"}
                if from_inbox and out["status"] != "error":
                    try:
                        mark_processed(email["uid"])
                    except Exception as e:  # đã xử lý xong: không nhả email ra, nếu không lần sau tạo briefing trùng
                        logging.getLogger(__name__).warning("Không đánh dấu đã đọc được email %s: %s", email["uid"], e)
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
                   "duration_s": round(time.perf_counter() - t0, 1),
                   "cost_usd": round(cost[0], 4)}
        span.set_attribute("pipeline.status", status)
        span.set_attribute("pipeline.cost_usd", round(cost[0], 6))
        # trigger chỉ có vài giá trị (api:inbox, api:samples, schedule) nên dùng làm label được
        pipeline_runs.add(1, {"status": status, "trigger": trigger})
        pipeline_duration_ms.record((time.perf_counter() - t0) * 1000, {"trigger": trigger})
        pipeline_cost_usd.record(cost[0], {"trigger": trigger})
        app_db.finish_run(run_id, status, summary)
        return {"run_id": run_id, "status": status, **summary}
