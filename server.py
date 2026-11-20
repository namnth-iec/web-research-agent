"""
FastAPI Server - Serves the Agent via HTTP API + HTML chat UI on port 9004.
"""

import json
import os
import secrets
import threading
import traceback
import uuid
from contextlib import asynccontextmanager

import uvicorn
from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

import telemetry  # noqa: F401 – initialises OTel providers
from agent import Agent, build_chat_agent
from config import APPROVAL_TOKEN, SCHEDULE_HOUR, SCHEDULER_ENABLED
from orchestrator import decide, load_sample_emails, run_pipeline
from services import app_db


@asynccontextmanager
async def lifespan(app):
    # Chạy 1 worker uvicorn: nhiều worker sẽ có nhiều scheduler chạy trùng.
    scheduler = BackgroundScheduler(timezone="Asia/Ho_Chi_Minh")
    if SCHEDULER_ENABLED:
        scheduler.add_job(lambda: run_pipeline(trigger="schedule"), "cron", hour=SCHEDULE_HOUR, minute=0,
                          id="morning_briefing", coalesce=True, max_instances=1)
        scheduler.start()
    yield
    if scheduler.running:
        scheduler.shutdown(wait=False)


app = FastAPI(title="Web Research Agent", lifespan=lifespan)
FastAPIInstrumentor.instrument_app(app)  # auto-trace every HTTP request
# Không bật CORS: UI chạy cùng origin; CORS "*" cho phép mọi website gọi /api/chat từ trình duyệt người dùng.

# Per-session agents (keyed by session_id)
sessions: dict[str, Agent] = {}


def get_agent(session_id: str) -> Agent:
    if session_id not in sessions:
        sessions[session_id] = build_chat_agent()
    return sessions[session_id]


# ---- API Models ----

class ChatRequest(BaseModel):
    session_id: str = "default"
    message: str


class ClearRequest(BaseModel):
    session_id: str = "default"


class ChatResponse(BaseModel):
    response: str
    tools_used: list[str] = []


# ---- API Endpoints ----

@app.post("/api/chat")
def chat(req: ChatRequest):
    try:
        agent = get_agent(req.session_id)
        response = agent.run(req.message)
        # Audit log dùng chung mọi session: lọc theo run_id để không lẫn tool của session khác.
        tools_used = [log["tool"] for log in agent.get_audit_log() if log.get("run_id") == agent.last_run_id]

        return ChatResponse(response=response, tools_used=tools_used)
    except Exception as e:
        traceback.print_exc()
        return JSONResponse(
            status_code=500,
            content={"response": f"Error: {e}", "tools_used": []},
        )


@app.post("/api/clear")
def clear_session(req: ClearRequest):
    session_id = req.session_id or "default"
    if session_id in sessions:
        sessions[session_id].clear_history()
    return {"status": "cleared", "session_id": session_id}


@app.get("/api/health")
def health():
    return {"status": "ok", "port": 9004}


# ---- Briefing pipeline + Human Approval ----

def require_token(x_approval_token: str | None = Header(None)):
    """Endpoint briefing chứa dữ liệu khách và có quyền gửi email: bắt buộc token.
    Chỉ nhận qua header: token trong URL sẽ nằm trong access log và span OTel (http.url)."""
    if not APPROVAL_TOKEN:
        raise HTTPException(503, "Chưa cấu hình APPROVAL_TOKEN trong .env")
    given = x_approval_token or ""
    if not secrets.compare_digest(given.encode(), APPROVAL_TOKEN.encode()):
        raise HTTPException(401, "Sai hoặc thiếu approval token")


@app.get("/api/audit", dependencies=[Depends(require_token)])
def get_audit(session_id: str = "default"):
    # Audit log dùng chung mọi session và chứa nội dung briefing (tham số send_email/save_to_kb)
    agent = get_agent(session_id)
    return {"audit_log": agent.get_audit_log()}


class RunRequest(BaseModel):
    source: str = "inbox"  # inbox | samples
    cases: list[str] | None = None
    force: bool = False


class DecisionRequest(BaseModel):
    decision: str  # approve | reject
    send_email: bool = True
    save_kb: bool = True
    markdown: str | None = None
    note: str = ""


@app.post("/api/run", dependencies=[Depends(require_token)])
def start_run(req: RunRequest):
    if req.source not in ("inbox", "samples"):
        raise HTTPException(400, "source phải là inbox hoặc samples")
    run_id = uuid.uuid4().hex
    emails = load_sample_emails(req.cases) if req.source == "samples" else None
    threading.Thread(target=run_pipeline, kwargs={"trigger": f"api:{req.source}", "emails": emails,
                                                  "force": req.force, "run_id": run_id}, daemon=True).start()
    return {"run_id": run_id, "status": "started"}


@app.get("/api/runs", dependencies=[Depends(require_token)])
def runs():
    return {"runs": app_db.list_runs()}


@app.get("/api/runs/{run_id}", dependencies=[Depends(require_token)])
def run_detail(run_id: str):
    run = app_db.get_run(run_id)
    if not run:
        raise HTTPException(404, "Không có run này (có thể đang khởi động, thử lại sau vài giây)")
    return run


@app.get("/api/approvals", dependencies=[Depends(require_token)])
def approvals(status: str | None = None):
    return {"approvals": app_db.list_approvals(status)}


@app.get("/api/approvals/{approval_id}", dependencies=[Depends(require_token)])
def approval_detail(approval_id: int):
    item = app_db.get_approval(approval_id)
    if not item:
        raise HTTPException(404, "Không có approval này")
    return item


@app.post("/api/approvals/{approval_id}/decision", dependencies=[Depends(require_token)])
def approval_decision(approval_id: int, req: DecisionRequest):
    if req.decision not in ("approve", "reject"):
        raise HTTPException(400, "decision phải là approve hoặc reject")
    try:
        return decide(approval_id, req.decision, req.send_email, req.save_kb, req.markdown, req.note)
    except KeyError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(409, str(e))


@app.get("/api/approvals/{approval_id}/file/{fmt}", dependencies=[Depends(require_token)])
def approval_file(approval_id: int, fmt: str):
    item = app_db.get_approval(approval_id)
    path = (item or {}).get("payload", {}).get("files", {}).get(fmt)
    if not path or not os.path.isfile(path):
        raise HTTPException(404, "Không có file")
    return FileResponse(path, filename=f"briefing_{approval_id}.{fmt}")


@app.get("/briefings", response_class=HTMLResponse)
def serve_briefings():
    with open("static/briefings.html", "r", encoding="utf-8") as f:
        return f.read()


# ---- Serve HTML UI ----

@app.get("/", response_class=HTMLResponse)
def serve_ui():
    with open("static/index.html", "r", encoding="utf-8") as f:
        return f.read()


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=9004)
