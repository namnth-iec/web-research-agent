"""Executor sau khi NGƯỜI duyệt: chỉ ở đây mới dùng danh tính có email:send / kb:write (registry.EXECUTOR)."""

from agents.pipeline_agents import call_tool
from config import BRIEFING_RECIPIENT
from registry import EXECUTOR
from security.sanitize import sanitize_output
from services import app_db
from telemetry import approval_counter, tracer


def decide(approval_id: int, decision: str, send_email: bool = True, save_kb: bool = True,
           edited_markdown: str | None = None, note: str = "") -> dict:
    item = app_db.get_approval(approval_id)
    if not item:
        raise KeyError(f"Không có approval {approval_id}")
    if decision != "approve" and item["status"] != "pending":
        raise ValueError(f"Approval {approval_id} đã được duyệt, không từ chối được nữa")
    if not app_db.claim_approval(approval_id):
        raise ValueError(f"Approval {approval_id} đã được xử lý (status={item['status']})")
    payload = item["payload"]
    # Duyệt lại sau lỗi: giữ kết quả các bước đã xong, chỉ bước lỗi mới phải làm lại.
    result = {k: v for k, v in (item.get("result") or {}).items() if not (isinstance(v, dict) and "error" in v)}
    with tracer.start_as_current_span("approval.execute") as span:
        span.set_attribute("approval.id", approval_id)
        span.set_attribute("approval.decision", decision)
        if decision != "approve":
            app_db.finish_approval(approval_id, "rejected", note, payload, {"action": "rejected"})
            approval_counter.add(1, {"status": "rejected"})
            return {"status": "rejected"}

        edited = edited_markdown and edited_markdown != payload["markdown"]
        if edited:
            payload["markdown"], _ = sanitize_output(edited_markdown)
            result["edited"] = True
        if edited or not payload["files"]:
            out = call_tool(EXECUTOR, "export_report", {"markdown": payload["markdown"],
                                                        "name": f"{item['run_id'][:8]}_{approval_id}_edited"})
            payload["files"] = out.get("result", {}).get("files", {})  # lỗi thì thà thiếu file còn hơn gửi bản cũ
            if "error" in out:
                result["export"] = out

        if send_email:
            attachments = [p for fmt, p in payload["files"].items() if fmt in ("docx", "pdf")]
            result["send_email"] = call_tool(EXECUTOR, "send_email", {
                "to": BRIEFING_RECIPIENT,  # cố định từ config: nội dung email/LLM không đổi được người nhận
                "subject": f"[Briefing] {item['company']}: {payload['email_subject']}"[:200],
                "body_markdown": (f"> **Ghi chú của người duyệt:** {' '.join(note.split())}\n\n" if note.strip() else "")
                                 + payload["markdown"],
                "attachments": attachments,
            })
        if save_kb:
            key = item["domain"]  # khóa công ty do orchestrator tính (domain, hoặc địa chỉ email khi khách dùng Gmail)
            result["save_kb"] = call_tool(EXECUTOR, "save_to_kb", {
                "company": item["company"], "domain": key, "markdown": payload["markdown"]})
            result["remember"] = call_tool(EXECUTOR, "remember_facts", {
                "scope": key, "markdown": payload["markdown"], "source": f"approval:{approval_id}"})

        failed = [k for k, v in result.items() if isinstance(v, dict) and "error" in v]
        status = "approved_with_errors" if failed else "approved"
        app_db.finish_approval(approval_id, status, note, payload, result)
        approval_counter.add(1, {"status": status})
        return {"status": status, "result": result}
