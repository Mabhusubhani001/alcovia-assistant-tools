"""Verification of all 8 sample_calls.json contracts and service metadata endpoints."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def test_get_tools_returns_all_eight_schemas(client: TestClient) -> None:
    resp = client.get("/tools")
    assert resp.status_code == 200
    body = resp.json()
    tools = {t["name"]: t for t in body["tools"]}
    expected_names = {
        "list_students",
        "get_roadmap",
        "list_sessions",
        "get_progress",
        "search_faqs",
        "reschedule_session",
        "escalate_to_coach",
        "log_feedback",
    }
    assert set(tools.keys()) == expected_names
    for name, spec in tools.items():
        assert isinstance(spec["description"], str) and len(spec["description"]) > 40
        assert spec["parameters"]["type"] == "object"
        assert "properties" in spec["parameters"]


def test_all_sample_calls_match_expected_outputs(client: TestClient) -> None:
    samples = json.loads((DATA_DIR / "sample_calls.json").read_text(encoding="utf-8"))
    for sample in samples:
        tool = sample["tool"]
        resp = client.post(f"/tools/{tool}", json=sample["request"])
        assert resp.status_code == 200
        actual = resp.json()
        expected = sample["response"]

        if tool == "search_faqs":
            assert actual["ok"] is True
            assert actual["data"]["results"][0] == expected["data"]["results"][0]
        else:
            assert actual == expected, f"Mismatch for sample tool {tool}"


def test_unknown_tool_and_malformed_payload(client: TestClient) -> None:
    resp = client.post(
        "/tools/delete_student",
        json={"caller_id": "C01", "role": "coach", "args": {}},
    )
    assert resp.status_code == 200
    assert resp.json()["ok"] is False
    assert resp.json()["error"]["code"] == "not_found"

    bad_payload = client.post("/tools/list_students", json={"caller_id": "P001"})
    assert bad_payload.status_code == 200
    assert bad_payload.json()["ok"] is False
    assert bad_payload.json()["error"]["code"] == "invalid_request"
