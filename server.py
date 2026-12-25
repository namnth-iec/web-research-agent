"""
FastAPI Server - Serves the Agent via HTTP API + HTML chat UI on port 9004.
"""

import contextvars
import json
import os
import queue
import secrets
import threading
import traceback
import uuid
from contextlib import asynccontextmanager
from typing import Literal
from urllib.parse import unquote

import uvicorn
from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

import telemetry  # noqa: F401 – initialises OTel providers
from agents.chat import build_chat_agent, guarded_chat
from approvals import decide
from config import (APPROVAL_TOKEN, CHAT_HISTORY_MESSAGES, CHAT_MODELS, CHAT_RATE_PER_MIN, CHAT_RETENTION_DAYS, RUN_RATE_PER_MIN,
                    SCHEDULE_HOUR, SCHEDULER_ENABLED, model_for)
from llm_gateway import BudgetExceeded
from orchestrator import load_sample_emails, run_pipeline
from registry import AGENTS
from registry import registry as registry_module
from registry.registry import RateLimiter
from security.guard import INSTRUCTION_RULES, check_text
from services import app_db
from services.file_reader import MAX_CHARS, read_upload
from telemetry import agent_info, agent_requests, security_events

# Chặn trước khi tốn tiền: mỗi câu chat / mỗi lần chạy pipeline đều gọi LLM.
chat_limiter = RateLimiter(max_calls=CHAT_RATE_PER_MIN, window_seconds=60)
# shortcut: cả file nằm trong RAM khi nhận, đủ cho dùng cá nhân; nhiều người dùng hoặc nâng mức này thì ghi thẳng ra đĩa.
# Đổi số này thì đổi cả MAX_FILE_MB trong static/js/chat.js.
MAX_UPLOAD_BYTES = 50 * 1024 * 1024
MAX_CHAT_FILES = 3  # nội dung mọi file được gửi kèm mỗi câu hỏi
run_limiter = RateLimiter(max_calls=RUN_RATE_PER_MIN, window_seconds=60)


def client_ip(request: Request) -> str:
    # Qua Cloudflare tunnel mọi request đến từ cloudflared (localhost); IP thật nằm trong CF-Connecting-IP.
    return request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "unknown")


def check_rate(limiter: RateLimiter, key: str, source: str):
    try:
        limiter.check(key)
    except RuntimeError:
        security_events.add(1, {"source": source, "rule": "rate_limit", "action": "blocked"})
        raise HTTPException(429, "Quá nhiều yêu cầu, thử lại sau 1 phút")


@asynccontextmanager
async def lifespan(app):
    # Panel "Agents" trên Grafana; series request có sẵn từ 0 để hiện "0 lỗi" thay vì trống.
    for name in AGENTS:
        agent_info.add(1, {"agent": name, "model": model_for(name)})
        for status in ("ok", "error"):
            agent_requests.add(0, {"agent": name, "status": status})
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

# ---- API Models ----

class ChatRequest(BaseModel):
    # Bắt buộc, không có mặc định: mọi client quên gửi sẽ dùng chung lịch sử "default" và đọc được ngữ cảnh của nhau.
    session_id: str = Field(min_length=1, max_length=100)
    # Classifier chỉ đọc 4000 ký tự đầu: câu dài hơn sẽ giấu được lệnh ở cuối (và tốn token).
    # pattern: tin chỉ có khoảng trắng bị API LLM từ chối, lưu lại thì các lượt sau cũng lỗi theo.
    message: str = Field(max_length=4000, pattern=r"\S")
    model: str | None = Field(None, max_length=100)  # một trong chat_models(); trống = model mặc định của chat


class ClearRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=100)


class ChatResponse(BaseModel):
    response: str
    tools_used: list[str] = []
    blocked: bool = False
    model: str = ""  # model thực sự trả lời
    message_id: int | None = None  # để like/dislike; None khi câu bị chặn (không lưu)


class FeedbackRequest(BaseModel):
    session_id: str = Field(min_length=1, max_length=100)
    message_id: int
    rating: Literal[1, -1] | None  # None = bỏ đánh giá


# ---- API Endpoints ----

def require_token(x_approval_token: str | None = Header(None)):
    """Chat (đọc được lịch, CRM, Drive, KB) và briefing đều chạm dữ liệu khách, briefing còn gửi được email: bắt buộc
    token. Chỉ nhận qua header: token trong URL sẽ nằm trong access log và span OTel (http.url)."""
    if not APPROVAL_TOKEN:
        raise HTTPException(503, "Chưa cấu hình APPROVAL_TOKEN trong .env")
    given = x_approval_token or ""
    if not secrets.compare_digest(given.encode(), APPROVAL_TOKEN.encode()):
        raise HTTPException(401, "Sai hoặc thiếu approval token")


# Tên và mô tả trong menu chọn model của ô chat; model không có ở đây thì hiện nguyên tên.
MODEL_INFO = {
    "deepseek-flash": ("DeepSeek Flash", "DeepSeek · nhanh, giá rẻ"),
    "claude-haiku-5-5": ("Claude Haiku 5.5", "Anthropic Claude"),
}


def chat_models() -> list[str]:
    default = model_for("chat")
    return [default] + [m for m in CHAT_MODELS if m != default]


@app.get("/api/chat/models")
def list_chat_models():
    models = [{"id": m, "label": MODEL_INFO.get(m, (m, ""))[0], "description": MODEL_INFO.get(m, (m, ""))[1]}
              for m in chat_models()]
    return {"default": model_for("chat"), "models": models}


def _check_chat(req: ChatRequest, request: Request):
    check_rate(chat_limiter, client_ip(request), "chat")
    if req.model and req.model not in chat_models():
        raise HTTPException(400, f"Model '{req.model}' không có trong CHAT_MODELS")


def _answer(req: ChatRequest, on_text=None) -> tuple[int, ChatResponse]:
    """(HTTP status, câu trả lời). Dùng chung cho bản JSON và bản SSE."""
    try:
        # Mỗi lượt dựng agent mới từ DB (mẫu Đôla): restart không mất hội thoại, RAM không phình theo số session,
        # và chỉ gửi lại CHAT_HISTORY_MESSAGES tin text nên chi phí mỗi câu không tăng dần theo độ dài hội thoại.
        # Lịch sử là text thuần nên đổi model giữa hội thoại vẫn nối tiếp được.
        agent = build_chat_agent(req.model)
        agent.conversation_history = app_db.recent_chat(req.session_id, CHAT_HISTORY_MESSAGES)
        response, verdict = guarded_chat(agent, req.message, app_db.chat_files(req.session_id), on_text)
        if verdict.blocked:  # câu bị chặn không lưu: không lọt vào context của lượt sau
            return 200, ChatResponse(response=response, blocked=True)
        message_id = app_db.save_chat(req.session_id, req.message, response, CHAT_RETENTION_DAYS, agent.last_model or "")
        # Audit log dùng chung mọi session: lọc theo run_id để không lẫn tool của session khác.
        tools_used = [log["tool"] for log in agent.get_audit_log() if log.get("run_id") == agent.last_run_id]
        return 200, ChatResponse(response=response, tools_used=tools_used, model=agent.last_model or "",
                                 message_id=message_id)
    except BudgetExceeded as e:
        return 429, ChatResponse(response=str(e))
    except Exception as e:
        # Không trả nguyên exception: message lỗi của SDK/HTTP có thể chứa URL, header hay dữ liệu nội bộ.
        traceback.print_exc()
        return 500, ChatResponse(response=f"Lỗi hệ thống ({type(e).__name__}), vui lòng thử lại.")


@app.post("/api/chat", dependencies=[Depends(require_token)])
def chat(req: ChatRequest, request: Request):
    _check_chat(req, request)
    status, answer = _answer(req)
    return JSONResponse(answer.model_dump(), status_code=status)


@app.post("/api/chat/stream", dependencies=[Depends(require_token)])
def chat_stream(req: ChatRequest, request: Request):
    """SSE: nhiều event {"text": toàn bộ chữ tới lúc này}, rồi một event cuối {"status", ...ChatResponse}."""
    _check_chat(req, request)
    events = queue.Queue()

    def work():
        status, answer = _answer(req, lambda text: events.put({"text": text}))
        events.put({"status": status, **answer.model_dump()})

    # Thread riêng: người dùng đóng tab giữa chừng thì câu trả lời vẫn chạy xong và được lưu.
    threading.Thread(target=contextvars.copy_context().run, args=(work,), daemon=True).start()

    def stream():
        event = {}
        while "status" not in event:
            try:
                event = events.get(timeout=15)
            except queue.Empty:
                yield ": ping\n\n"  # tool chạy lâu: giữ kết nối qua proxy
                continue
            yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@app.get("/api/chat/history")
def chat_history(x_session_id: str = Header(min_length=1, max_length=100)):
    """Mở lại một cuộc trò chuyện. Ai biết session_id thì đọc được, nên không có endpoint liệt kê session:
    chưa có đăng nhập, danh sách chỉ nằm trong trình duyệt của người dùng."""
    return {"messages": app_db.chat_log(x_session_id, 200), "files": list(app_db.chat_files(x_session_id))}


@app.post("/api/chat/feedback")
def chat_feedback(req: FeedbackRequest):
    if not app_db.rate_answer(req.session_id, req.message_id, req.rating):
        raise HTTPException(404, "Không có câu trả lời này trong cuộc trò chuyện")
    return {"rating": req.rating}


@app.post("/api/upload", dependencies=[Depends(require_token)])
async def upload(request: Request, x_session_id: str = Header(min_length=1, max_length=100),
                 x_filename: str = Header(min_length=1, max_length=2500)):
    """Body là nội dung file. Lưu phần chữ theo session; các câu hỏi sau trong session đều thấy file.
    session và tên file (percent-encoded) nằm ở header: để trong URL thì lọt vào access log và span OTel."""
    session_id, filename = x_session_id, unquote(x_filename)
    check_rate(chat_limiter, f"upload:{client_ip(request)}", "upload")
    data = bytearray()
    async for chunk in request.stream():  # đếm khi nhận: Content-Length có thể thiếu hoặc sai
        data += chunk
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, f"File lớn hơn {MAX_UPLOAD_BYTES // 1024 // 1024} MB")

    def store():
        files = app_db.chat_files(session_id)
        if filename not in files and len(files) >= MAX_CHAT_FILES:
            raise HTTPException(400, f"Mỗi cuộc trò chuyện tối đa {MAX_CHAT_FILES} file")
        try:
            text = read_upload(filename, bytes(data))
        except ValueError as e:
            raise HTTPException(422, str(e))
        app_db.save_chat_file(session_id, filename, text)
        return {"name": filename, "truncated": len(text) > MAX_CHARS,
                "flagged": bool(INSTRUCTION_RULES & set(check_text(text, "attachment").rules))}

    return await run_in_threadpool(store)


@app.post("/api/clear")
def clear_session(req: ClearRequest):
    app_db.clear_chat(req.session_id)
    return {"status": "cleared", "session_id": req.session_id}


@app.get("/api/health")
def health():
    return {"status": "ok", "port": 9004}


# ---- Briefing pipeline + Human Approval ----

@app.get("/api/audit", dependencies=[Depends(require_token)])
def get_audit():
    # Audit log dùng chung mọi session và chứa nội dung briefing (tham số send_email/save_to_kb)
    return {"audit_log": list(registry_module.AUDIT_LOG)}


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
    check_rate(run_limiter, "pipeline", "run")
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

class NoCacheStatic(StaticFiles):
    """CSS/JS của UI: luôn hỏi lại server (ETag), sửa file xong F5 là thấy, không dính bản cũ trong cache."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


app.mount("/static", NoCacheStatic(directory="static"), name="static")


@app.get("/", response_class=HTMLResponse)
def serve_ui():
    with open("static/index.html", "r", encoding="utf-8") as f:
        return f.read()


if __name__ == "__main__":
    # Chỉ localhost: cloudflared trên máy này chuyển request vào. Mở 0.0.0.0 thì ai trong mạng cũng gửi được
    # CF-Connecting-IP giả để lách rate limit theo IP.
    # access_log=False: mỗi lần mở trang in cả chục dòng GET, che mất lỗi thật. Request vẫn xem được ở trace trên Grafana.
    uvicorn.run(app, host="127.0.0.1", port=9004, access_log=False)
