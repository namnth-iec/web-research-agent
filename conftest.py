import atexit
import os

# Test không gửi telemetry ra collector (load_dotenv không ghi đè biến đã có).
os.environ["OTEL_EXPORTER_OTLP_ENDPOINT"] = ""


def pytest_sessionfinish(session, exitstatus):
    """Flush telemetry khi pytest còn giữ stdout; atexit chạy sau đó sẽ ghi vào file đã đóng."""
    import telemetry

    telemetry.shutdown()
    atexit.unregister(telemetry._tracer_provider.shutdown)
    atexit.unregister(telemetry._meter_provider.shutdown)
