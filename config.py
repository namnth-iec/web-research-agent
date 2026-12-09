import os
from dotenv import load_dotenv

load_dotenv()

# LLM
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
LLM_MODEL = os.getenv("LLM_MODEL", "claude-opus-5-5")
# Model dự phòng khi model chính lỗi kết nối/429/5xx; để trống = không fallback
LLM_FALLBACK_MODEL = os.getenv("LLM_FALLBACK_MODEL", "")
# Vượt DAILY_BUDGET_USD thì mọi agent chuyển sang model này thay vì bị chặn; để trống = chặn
LLM_DOWNGRADE_MODEL = os.getenv("LLM_DOWNGRADE_MODEL", "")
LLM_EFFORT = os.getenv("LLM_EFFORT", "medium")


def model_for(agent: str) -> str:
    """Model của agent: LLM_MODEL_<AGENT> (vd LLM_MODEL_REPORT=VAI-1.3), không có thì LLM_MODEL."""
    return os.getenv(f"LLM_MODEL_{agent.upper()}") or LLM_MODEL


# Viettel AI (OpenAI-compatible): model tên "VAI-*" đi qua client này (cả agent có tool).
VIETTEL_API_KEY = os.getenv("VIETTEL_API_KEY", "")
VIETTEL_BASE_URL = os.getenv("VIETTEL_BASE_URL", "https://viettelai.vn/model-as-a-service/v1")
# DeepSeek (endpoint tương thích Anthropic): có key thì model tên "deepseek-*" đi qua client riêng, chạy song song
# với Claude. Không có key thì đi qua client Anthropic mặc định (cách cũ: ANTHROPIC_BASE_URL trỏ DeepSeek).
DEEPSEEK_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
DEEPSEEK_BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/anthropic")
# Model người dùng được chọn trong ô chat, cách nhau dấu phẩy. Danh sách đóng: không ai tự gửi tên model đắt hơn.
CHAT_MODELS = [m.strip() for m in os.getenv("CHAT_MODELS", "").split(",") if m.strip()]
# Structured output: "native" (Claude, messages.parse) hoặc "prompt" (provider tương thích Anthropic như DeepSeek:
# schema đưa vào system prompt rồi tự validate). Để trống = tự chọn theo ANTHROPIC_BASE_URL.
_BASE_URL = os.getenv("ANTHROPIC_BASE_URL", "")
LLM_STRUCTURED_OUTPUT = os.getenv("LLM_STRUCTURED_OUTPUT", "") or (
    "native" if not _BASE_URL or "anthropic.com" in _BASE_URL else "prompt")
# Giá USD / 1M token cho model không có trong bảng PRICING (vd deepseek-*); để trống = tính theo giá Opus
LLM_PRICE_INPUT = float(os.getenv("LLM_PRICE_INPUT", "0") or 0)
LLM_PRICE_OUTPUT = float(os.getenv("LLM_PRICE_OUTPUT", "0") or 0)

# Embeddings
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
EMBEDDING_MODEL = "text-embedding-3-small"
EMBEDDING_DIM = 1536

# Qdrant
QDRANT_HOST = os.getenv("QDRANT_HOST", "localhost")
QDRANT_PORT = int(os.getenv("QDRANT_PORT", "6333"))
MEMORY_COLLECTION = "agent_memory"

# Google Drive
GOOGLE_SERVICE_ACCOUNT_FILE = os.getenv("GOOGLE_SERVICE_ACCOUNT_FILE", "credentials.json")
GOOGLE_DRIVE_FOLDER_ID = os.getenv("GOOGLE_DRIVE_FOLDER_ID", "")

# OpenTelemetry
OTEL_SERVICE_NAME = os.getenv("OTEL_SERVICE_NAME", "ai-agent")
# Set OTEL_EXPORTER_OTLP_ENDPOINT to enable OTLP export (e.g., http://localhost:4318)
OTEL_EXPORTER_OTLP_ENDPOINT = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "")

# Phase 2 tools
GOOGLE_CALENDAR_ID = os.getenv("GOOGLE_CALENDAR_ID", "")
GMAIL_ADDRESS = os.getenv("GMAIL_ADDRESS", "")
GMAIL_APP_PASSWORD = os.getenv("GMAIL_APP_PASSWORD", "")
TAVILY_API_KEY = os.getenv("TAVILY_API_KEY", "")
COMPANY_DB_PATH = os.getenv("COMPANY_DB_PATH", "data/company.db")
REPORTS_DIR = os.getenv("REPORTS_DIR", "reports")
# Font TTF có dấu tiếng Việt cho PDF; để trống thì tự tìm Arial (Windows) / DejaVu (Linux)
REPORT_FONT = os.getenv("REPORT_FONT", "")

# Phase 3 pipeline
APPROVAL_TOKEN = os.getenv("APPROVAL_TOKEN", "")
# Briefing là tài liệu nội bộ: chỉ gửi cho team mình (mặc định chính hộp thư agent), không bao giờ gửi cho khách
BRIEFING_RECIPIENT = os.getenv("BRIEFING_RECIPIENT", "") or GMAIL_ADDRESS
SCHEDULER_ENABLED = os.getenv("SCHEDULER_ENABLED", "true").lower() == "true"
SCHEDULE_HOUR = int(os.getenv("SCHEDULE_HOUR", "8"))
PIPELINE_WORKERS = int(os.getenv("PIPELINE_WORKERS", "3"))

# Phase 4 security
# Trần chi phí LLM mỗi ngày (USD), vượt thì chặn trước khi gọi LLM; 0 = không giới hạn
DAILY_BUDGET_USD = float(os.getenv("DAILY_BUDGET_USD", "5") or 0)
# Số câu chat / phút cho mỗi IP và số lần chạy pipeline / phút (cả hệ thống)
CHAT_RATE_PER_MIN = int(os.getenv("CHAT_RATE_PER_MIN", "10"))
RUN_RATE_PER_MIN = int(os.getenv("RUN_RATE_PER_MIN", "3"))
# Thêm LLM classifier sau regex cho câu chat (tốn 1 lần gọi LLM mỗi câu); false = chỉ regex
# Chat: số tin gần nhất gửi lại cho LLM mỗi lượt (giữ chi phí cố định) và số ngày giữ lịch sử chat
CHAT_HISTORY_MESSAGES = int(os.getenv("CHAT_HISTORY_MESSAGES", "10"))
CHAT_RETENTION_DAYS = int(os.getenv("CHAT_RETENTION_DAYS", "30"))
SECURITY_LLM_CLASSIFIER = os.getenv("SECURITY_LLM_CLASSIFIER", "true").lower() == "true"
