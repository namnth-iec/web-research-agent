"""
Telemetry Layer (OpenTelemetry)
Collects Traces, Metrics, and Logs from all agent activities:
  - LLM calls (latency, token counts, model)
  - Tool calls (per tool, per step, errors)
  - HTTP API requests (via FastAPI auto-instrumentation)

Exporters:
  - Console  : only when OTEL_EXPORTER_OTLP_ENDPOINT is empty
  - OTLP/HTTP: active when OTEL_EXPORTER_OTLP_ENDPOINT is set
                (compatible with Jaeger, Grafana Tempo, etc.)
"""

import sys

from opentelemetry import trace, metrics
from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.view import ExplicitBucketHistogramAggregation, View
from opentelemetry.sdk.metrics.export import (
    PeriodicExportingMetricReader,
    ConsoleMetricExporter,
)
from opentelemetry.sdk.resources import Resource

# Windows ghi stdout ra file bằng cp1252: print tiếng Việt trong Registry sẽ lỗi sau khi tool đã chạy xong.
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# ── Resource ──────────────────────────────────────────────────────────────────
# Đọc qua config để .env luôn được load trước (server.py import telemetry trước agent).
from config import OTEL_EXPORTER_OTLP_ENDPOINT as OTLP_ENDPOINT, OTEL_SERVICE_NAME as SERVICE_NAME

resource = Resource.create({"service.name": SERVICE_NAME, "service.version": "1.0.0"})

# ── Tracing ───────────────────────────────────────────────────────────────────
_tracer_provider = TracerProvider(resource=resource)
# Có collector thì xem trên Grafana/Tempo; chỉ in ra terminal khi chạy không có collector.
if not OTLP_ENDPOINT:
    _tracer_provider.add_span_processor(BatchSpanProcessor(ConsoleSpanExporter()))
else:
    _tracer_provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{OTLP_ENDPOINT}/v1/traces")))

trace.set_tracer_provider(_tracer_provider)
tracer: trace.Tracer = trace.get_tracer(SERVICE_NAME)

# ── Metrics ───────────────────────────────────────────────────────────────────
_metric_readers = [
    PeriodicExportingMetricReader(OTLPMetricExporter(endpoint=f"{OTLP_ENDPOINT}/v1/metrics"), export_interval_millis=30_000)
    if OTLP_ENDPOINT else PeriodicExportingMetricReader(ConsoleMetricExporter(), export_interval_millis=60_000)
]

# Bucket mặc định của OTel dừng ở 10s và bắt đầu từ 5 (đơn vị): không đo được agent chạy 30s hay request tốn $0.01.
_DURATION_BUCKETS = [250, 500, 1000, 2500, 5000, 10000, 20000, 30000, 60000, 90000, 120000, 180000, 300000, 600000]
_COST_BUCKETS = [0.0005, 0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5]
_views = [View(instrument_name=name, aggregation=ExplicitBucketHistogramAggregation(buckets))
          for name, buckets in [("request.duration", _DURATION_BUCKETS), ("pipeline.duration", _DURATION_BUCKETS),
                                ("llm.latency", _DURATION_BUCKETS),
                                ("request.cost_usd", _COST_BUCKETS), ("pipeline.cost_usd", _COST_BUCKETS)]]
_meter_provider = MeterProvider(resource=resource, metric_readers=_metric_readers, views=_views)
metrics.set_meter_provider(_meter_provider)
meter: metrics.Meter = metrics.get_meter(SERVICE_NAME)

# ── Metric Instruments ────────────────────────────────────────────────────────

# Agent: một request = một lần agent.run() (chat, hoặc một agent trong pipeline)
agent_requests = meter.create_counter(
    "requests", description="agent.run() theo agent và status (ok|error)"
)
agent_request_duration_ms = meter.create_histogram(
    "request.duration", unit="ms", description="Thời gian một agent.run()"
)
agent_request_cost_usd = meter.create_histogram(
    "request.cost_usd", description="Chi phí LLM (USD) của một agent.run()"
)
# Panel "Các agents đang có": mỗi agent đăng ký = 1
agent_info = meter.create_up_down_counter(
    "info", description="Agent đã đăng ký (giá trị 1), label agent + model"
)

# Pipeline briefing (một run = nhiều email, mỗi email qua 7 agent)
pipeline_runs = meter.create_counter(
    "pipeline.runs", description="Pipeline run theo status và trigger"
)
pipeline_duration_ms = meter.create_histogram(
    "pipeline.duration", unit="ms", description="Thời gian một pipeline run"
)
pipeline_cost_usd = meter.create_histogram(
    "pipeline.cost_usd", description="Chi phí LLM (USD) của một pipeline run"
)

# Security Harness + Human Approval
security_events = meter.create_counter(
    "security.events", description="Sự kiện bảo mật theo source, rule, action (blocked|flagged)"
)
approval_counter = meter.create_counter(
    "approvals", description="Approval item theo status (pending|approved|approved_with_errors|rejected)"
)

# LLM
llm_call_counter = meter.create_counter(
    "llm.calls", description="Total LLM API calls"
)
llm_input_tokens = meter.create_counter(
    "llm.input_tokens", description="Cumulative input tokens sent to LLM"
)
llm_output_tokens = meter.create_counter(
    "llm.output_tokens", description="Cumulative output tokens from LLM"
)
llm_latency_ms = meter.create_histogram(
    "llm.latency", unit="ms", description="LLM call round-trip latency"
)
llm_cost_usd = meter.create_counter(
    "llm.cost_usd", description="Chi phí LLM ước tính (USD)"
)

# Tool
tool_call_counter = meter.create_counter(
    "tool.calls", description="Total tool invocations"
)
tool_error_counter = meter.create_counter(
    "tool.errors", description="Total tool invocation errors"
)
tool_latency_ms = meter.create_histogram(
    "tool.latency", unit="ms", description="Tool execution latency"
)

# Tavily (số lượt, lỗi, thời gian đã có ở tool.* theo tên tool)
tavily_credits = meter.create_counter(
    "tavily.credits", description="Credit Tavily đã dùng theo tool, do API trả về"
)
tavily_empty = meter.create_counter(
    "tavily.empty", description="Lượt gọi Tavily không trả kết quả nào"
)

# ── Convenience helpers ───────────────────────────────────────────────────────

def shutdown():
    """Flush and shut down all providers (call on process exit)."""
    _tracer_provider.shutdown()
    _meter_provider.shutdown()
