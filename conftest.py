import atexit
import os

# Test không gửi telemetry ra collector (load_dotenv không ghi đè biến đã có).
os.environ["OTEL_EXPORTER_OTLP_ENDPOINT"] = ""
# Không gọi LLM classifier thật và không để chi phí giả của test này chặn test khác.
os.environ["SECURITY_LLM_CLASSIFIER"] = "false"
os.environ["DAILY_BUDGET_USD"] = "0"


def pytest_sessionfinish(session, exitstatus):
    """Flush telemetry khi pytest còn giữ stdout; atexit chạy sau đó sẽ ghi vào file đã đóng."""
    import telemetry

    telemetry.shutdown()
    atexit.unregister(telemetry._tracer_provider.shutdown)
    atexit.unregister(telemetry._meter_provider.shutdown)
