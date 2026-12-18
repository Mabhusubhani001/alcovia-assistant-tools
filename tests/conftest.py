"""Shared pytest fixtures for the Alcovia tool layer test suite."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture()
def client() -> TestClient:
    """Return a TestClient reset to a clean initial state before and after each test."""
    test_client = TestClient(app)
    resp = test_client.post("/reset")
    assert resp.status_code == 200
    assert resp.json() == {"ok": True}
    yield test_client
    test_client.post("/reset")
