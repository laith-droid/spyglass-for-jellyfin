from fastapi.testclient import TestClient

from app.config import settings
from app.main import app


def test_health_reports_drive_offline(tmp_path):
    settings.guest_drive_path = tmp_path / "missing"
    r = TestClient(app).get("/api/health")
    assert r.status_code == 200
    assert r.json()["ok"] is True
    assert r.json()["guest_drive_online"] is False


def test_health_reports_drive_online(tmp_path):
    settings.guest_drive_path = tmp_path
    assert TestClient(app).get("/api/health").json()["guest_drive_online"] is True
