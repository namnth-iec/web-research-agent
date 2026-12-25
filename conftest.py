import atexit
import os
import tempfile

# Test không gửi telemetry ra collector (load_dotenv không ghi đè biến đã có).
os.environ["OTEL_EXPORTER_OTLP_ENDPOINT"] = ""
# Không gọi LLM classifier thật và không để chi phí giả của test này chặn test khác.
os.environ["SECURITY_LLM_CLASSIFIER"] = "false"
os.environ["DAILY_BUDGET_USD"] = "0"
# Chi phí LLM giả và chat của test ghi vào DB tạm, không cộng vào ngân sách ngày của data/app.db thật.
os.environ["APP_DB_PATH"] = os.path.join(tempfile.mkdtemp(), "app.db")
# eval/stress_test.py khớp mẫu *_test.py; pytest nạp nó là APP_DB_PATH bị đổi sang DB cố định.
collect_ignore = ["eval"]


def pytest_sessionfinish(session, exitstatus):
    """Flush telemetry khi pytest còn giữ stdout; atexit chạy sau đó sẽ ghi vào file đã đóng."""
    import telemetry

    telemetry.shutdown()
    atexit.unregister(telemetry._tracer_provider.shutdown)
    atexit.unregister(telemetry._meter_provider.shutdown)
