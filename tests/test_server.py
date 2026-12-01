"""Lớp auth của HTTP server: endpoint nào cần approval token, token chỉ nhận qua header."""

import pytest
from fastapi.testclient import TestClient

import server

TOKEN = "test-approval-token"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(server, "APPROVAL_TOKEN", TOKEN)
    return TestClient(server.app)  # không dùng `with`: lifespan (scheduler) không chạy


def test_audit_log_needs_token(client):
    assert client.get("/api/audit").status_code == 401
    assert client.get("/api/audit", headers={"X-Approval-Token": "sai"}).status_code == 401
    assert client.get("/api/audit", headers={"X-Approval-Token": TOKEN}).status_code == 200


def test_token_in_url_is_rejected(client):
    # ?token= bị ghi vào access log và span OTel, nên server không nhận nữa
    assert client.get(f"/api/approvals/1/file/pdf?token={TOKEN}").status_code == 401


def test_clear_accepts_session_id_only(client):
    assert client.post("/api/clear", json={"session_id": "s1"}).status_code == 200


def test_no_cors_for_other_websites(client):
    res = client.get("/api/health", headers={"Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in res.headers
