import os
from dotenv import load_dotenv

load_dotenv()

# LLM
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
LLM_MODEL = os.getenv("LLM_MODEL", "claude-opus-5-5")
# Model dự phòng khi model chính lỗi kết nối/429/5xx; để trống = không fallback
LLM_FALLBACK_MODEL = os.getenv("LLM_FALLBACK_MODEL", "")
LLM_EFFORT = os.getenv("LLM_EFFORT", "medium")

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
