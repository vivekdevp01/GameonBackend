"""Regression tests for Game On India backend.

Focus: verify K8s health probe fix (/health on root app) and ensure no
regression on existing /api/* routes (branches, root API, bookings).
"""
import os
import uuid
from pathlib import Path

import pytest
import requests
from dotenv import load_dotenv

# Load frontend .env so REACT_APP_BACKEND_URL is available for tests.
load_dotenv(Path(__file__).resolve().parents[2] / "frontend" / ".env")

# External URL used by frontend / ingress. All /api/* requests are routed to
# backend port 8001 through the K8s ingress. Non-/api paths are routed to the
# frontend service, so we test the root /health endpoint directly against the
# backend pod on localhost:8001 (this is what K8s probes actually hit).
EXTERNAL_BASE = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
BACKEND_LOCAL = "http://localhost:8001"

if not EXTERNAL_BASE:
    pytest.skip(
        "REACT_APP_BACKEND_URL not set; cannot run external API tests",
        allow_module_level=True,
    )


@pytest.fixture(scope="session")
def client():
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json"})
    return s


# ---------- Health endpoint (K8s probe target) ----------
class TestHealth:
    def test_health_local_backend(self, client):
        """K8s liveness/readiness probes hit the pod on port 8001 directly."""
        r = client.get(f"{BACKEND_LOCAL}/health", timeout=10)
        assert r.status_code == 200, f"Expected 200, got {r.status_code}"
        data = r.json()
        assert data == {"status": "ok"}, f"Unexpected payload: {data}"

    def test_health_not_under_api_prefix(self, client):
        """Confirm the fix is root-level, not under /api prefix."""
        r = client.get(f"{BACKEND_LOCAL}/api/health", timeout=10)
        # /api/health should NOT exist (returns 404). This ensures fix is
        # correctly placed on the root FastAPI app, not the api_router.
        assert r.status_code == 404


# ---------- Existing /api regression ----------
class TestApiRegression:
    def test_api_root(self, client):
        r = client.get(f"{EXTERNAL_BASE}/api/", timeout=15)
        assert r.status_code == 200
        data = r.json()
        assert data.get("status") == "ok"
        assert "Game On India" in data.get("message", "")

    def test_api_branches_returns_four(self, client):
        r = client.get(f"{EXTERNAL_BASE}/api/branches", timeout=15)
        assert r.status_code == 200
        branches = r.json()
        assert isinstance(branches, list)
        assert len(branches) == 4, f"Expected 4 branches, got {len(branches)}"
        slugs = sorted(b["slug"] for b in branches)
        assert slugs == ["amritsar", "jalandhar", "pune", "zirakpur"]
        # Validate essential fields on every branch
        for b in branches:
            assert b.get("name"), "branch missing name"
            assert b.get("city"), "branch missing city"
            assert b.get("address"), "branch missing address"
            assert b.get("phone"), "branch missing phone"
            assert isinstance(b.get("facilities"), list)

    def test_create_booking_valid_payload(self, client):
        unique = uuid.uuid4().hex[:8]
        payload = {
            "name": f"TEST_User_{unique}",
            "mobile": "9876543210",
            "email": f"test_{unique}@example.com",
            "booking_type": "Birthday Party",
            "branch": "Pune",
            "preferred_date": "2026-03-15",
            "preferred_time": "18:00",
            "guests": 12,
            "special_requirements": "Regression test booking",
        }
        r = client.post(f"{EXTERNAL_BASE}/api/bookings", json=payload, timeout=15)
        assert r.status_code == 201, f"Expected 201, got {r.status_code}: {r.text}"
        data = r.json()
        assert data.get("success") is True
        assert isinstance(data.get("booking_id"), str) and len(data["booking_id"]) > 0
        assert "message" in data
