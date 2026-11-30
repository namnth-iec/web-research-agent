"""
Telemetry Layer (OpenTelemetry)
Collects Traces, Metrics, and Logs from all agent activities:
  - LLM calls (latency, token counts, model)
  - Tool calls (per tool, per step, errors)
  - HTTP API requests (via FastAPI auto-instrumentation)

Exporters:
  - Console  : always active (dev-friendly)
  - OTLP/HTTP: active when OTEL_EXPORTER_OTLP_ENDPOINT is set
                (compatible with Jaeger, Grafana Tempo, etc.)
"""

import logging
from opentelemetry import trace, metrics
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.view import ExplicitBucketHistogramAggregation, View
from opentelemetry.sdk.metrics.export import (
    PeriodicExportingMetricReader,
    ConsoleMetricExporter,
)
from opentelemetry.sdk.resources import Resource

# ── Resource ──────────────────────────────────────────────────────────────────
# Đọc qua config để .env luôn được load trước (server.py import telemetry trước agent).
from config import OTEL_EXPORTER_OTLP_ENDPOINT as OTLP_ENDPOINT, OTEL_SERVICE_NAME as SERVICE_NAME

resource = Resource.create({"service.name": SERVICE_NAME, "service.version": "1.0.0"})

# ── Tracing ───────────────────────────────────────────────────────────────────
_tracer_provider = TracerProvider(resource=resource)
# Có collector thì xem trên Grafana/Tempo; chỉ in ra terminal khi chạy không có collector.
if not OTLP_ENDPOINT:
    _tracer_provider.add_span_processor(BatchSpanProcessor(ConsoleSpanExporter()))

if OTLP_ENDPOINT:
    try:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        _tracer_provider.add_span_processor(
            BatchSpanProcessor(OTLPSpanExporter(endpoint=f"{OTLP_ENDPOINT}/v1/traces"))
        )
        logging.getLogger(__name__).info(f"[Telemetry] OTLP traces -> {OTLP_ENDPOINT}")
    except Exception as _e:
        logging.getLogger(__name__).warning(
            f"[Telemetry] OTLP trace exporter unavailable ({_e}), falling back to console only"
        )

trace.set_tracer_provider(_tracer_provider)
tracer: trace.Tracer = trace.get_tracer(SERVICE_NAME)

# ── Metrics ───────────────────────────────────────────────────────────────────
_metric_readers = [] if OTLP_ENDPOINT else [
    PeriodicExportingMetricReader(ConsoleMetricExporter(), export_interval_millis=60_000)
]

if OTLP_ENDPOINT:
    try:
        from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
        _metric_readers.append(
            PeriodicExportingMetricReader(
                OTLPMetricExporter(endpoint=f"{OTLP_ENDPOINT}/v1/metrics"),
                export_interval_millis=30_000,
            )
        )
    except Exception as _e:
        logging.getLogger(__name__).warning(
            f"[Telemetry] OTLP metric exporter unavailable ({_e}), falling back to console only"
        )

# Bucket mặc định của OTel dừng ở 10s và bắt đầu từ 5 (đơn vị): không đo được agent chạy 30s hay request tốn $0.01.
_DURATION_BUCKETS = [250, 500, 1000, 2500, 5000, 10000, 20000, 30000, 60000, 90000, 120000, 180000, 300000, 600000]
_COST_BUCKETS = [0.0005, 0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5]
_views = [View(instrument_name=name, aggregation=ExplicitBucketHistogramAggregation(buckets))
          for name, buckets in [("agent.request.duration_ms", _DURATION_BUCKETS), ("pipeline.duration_ms", _DURATION_BUCKETS),
                                ("agent.llm.latency_ms", _DURATION_BUCKETS),
                                ("agent.request.cost_usd", _COST_BUCKETS), ("pipeline.cost_usd", _COST_BUCKETS)]]
_meter_provider = MeterProvider(resource=resource, metric_readers=_metric_readers, views=_views)
metrics.set_meter_provider(_meter_provider)
meter: metrics.Meter = metrics.get_meter(SERVICE_NAME)

# ── Metric Instruments ────────────────────────────────────────────────────────

# Agent: một request = một lần agent.run() (chat, hoặc một agent trong pipeline)
agent_requests = meter.create_counter(
    "agent.requests", description="agent.run() theo agent và status (ok|error)"
)
agent_request_duration_ms = meter.create_histogram(
    "agent.request.duration_ms", unit="ms", description="Thời gian một agent.run()"
)
agent_request_cost_usd = meter.create_histogram(
    "agent.request.cost_usd", description="Chi phí LLM (USD) của một agent.run()"
)
# Panel "Các agents đang có": mỗi agent đăng ký = 1
agent_info = meter.create_up_down_counter(
    "agent.info", description="Agent đã đăng ký (giá trị 1), label agent + model"
)

# Pipeline briefing (một run = nhiều email, mỗi email qua 7 agent)
pipeline_runs = meter.create_counter(
    "pipeline.runs", description="Pipeline run theo status và trigger"
)
pipeline_duration_ms = meter.create_histogram(
    "pipeline.duration_ms", unit="ms", description="Thời gian một pipeline run"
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
    "agent.llm.calls", description="Total LLM API calls"
)
llm_input_tokens = meter.create_counter(
    "agent.llm.input_tokens", description="Cumulative input tokens sent to LLM"
)
llm_output_tokens = meter.create_counter(
    "agent.llm.output_tokens", description="Cumulative output tokens from LLM"
)
llm_latency_ms = meter.create_histogram(
    "agent.llm.latency_ms", unit="ms", description="LLM call round-trip latency"
)
llm_cost_usd = meter.create_counter(
    "agent.llm.cost_usd", description="Chi phí LLM ước tính (USD)"
)

# Tool
tool_call_counter = meter.create_counter(
    "agent.tool.calls", description="Total tool invocations"
)
tool_error_counter = meter.create_counter(
    "agent.tool.errors", description="Total tool invocation errors"
)
tool_latency_ms = meter.create_histogram(
    "agent.tool.latency_ms", unit="ms", description="Tool execution latency"
)

# ── Convenience helpers ───────────────────────────────────────────────────────

def get_tracer() -> trace.Tracer:
    """Return the shared tracer."""
    return tracer


def get_meter() -> metrics.Meter:
    """Return the shared meter."""
    return meter


def shutdown():
    """Flush and shut down all providers (call on process exit)."""
    _tracer_provider.shutdown()
    _meter_provider.shutdown()
