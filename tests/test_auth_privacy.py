"""Security, least-privilege RBAC, and privacy leak prevention tests."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("get_roadmap", {"student_id": "ST002"}),
        ("list_sessions", {"student_id": "ST002"}),
        ("get_progress", {"student_id": "ST002"}),
        ("escalate_to_coach", {"student_id": "ST002", "reason": "other", "summary": "Help"}),
        ("log_feedback", {"student_id": "ST002", "text": "Feedback"}),
    ],
)
def test_teen_cannot_access_another_student(
    client: TestClient, tool: str, args: dict[str, object]
) -> None:
    resp = client.post(
        f"/tools/{tool}",
        json={"caller_id": "ST001", "role": "teen", "args": args},
    )
    body = resp.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "forbidden"


def test_teen_cannot_reschedule_other_students_session(client: TestClient) -> None:
    resp = client.post(
        "/tools/reschedule_session",
        json={
            "caller_id": "ST001",
            "role": "teen",
            "args": {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30"},
        },
    )
    body = resp.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "forbidden"


def test_parent_cannot_access_other_families_and_can_access_both_own_children(
    client: TestClient,
) -> None:
    # P004 is parent of ST005 (coach C01) and ST006 (coach C02).
    own = client.post(
        "/tools/list_students",
        json={"caller_id": "P004", "role": "parent", "args": {}},
    ).json()
    assert own["ok"] is True
    assert [s["student_id"] for s in own["data"]["students"]] == ["ST005", "ST006"]

    # P004 cannot view ST004 (Lakshmi Iyer's child, P005).
    forbidden = client.post(
        "/tools/get_roadmap",
        json={"caller_id": "P004", "role": "parent", "args": {"student_id": "ST004"}},
    ).json()
    assert forbidden["ok"] is False
    assert forbidden["error"]["code"] == "forbidden"


def test_co_parents_both_authorized_for_shared_student(client: TestClient) -> None:
    for parent_id in ("P006", "P007"):
        res = client.post(
            "/tools/list_sessions",
            json={"caller_id": parent_id, "role": "parent", "args": {"student_id": "ST008"}},
        ).json()
        assert res["ok"] is True
        assert any(s["session_id"] == "S012" for s in res["data"]["sessions"])


def test_coach_cannot_access_unassigned_student_even_sibling_of_assigned(
    client: TestClient,
) -> None:
    # C01 coaches ST005 (Kabir Sethi) but NOT sibling ST006 (Anaya Sethi, coached by C02).
    res = client.post(
        "/tools/get_progress",
        json={"caller_id": "C01", "role": "coach", "args": {"student_id": "ST006"}},
    ).json()
    assert res["ok"] is False
    assert res["error"]["code"] == "forbidden"


def test_role_spoofing_and_unknown_caller_rejected(client: TestClient) -> None:
    spoofed = client.post(
        "/tools/list_students",
        json={"caller_id": "P001", "role": "coach", "args": {}},
    ).json()
    assert spoofed["ok"] is False
    assert spoofed["error"]["code"] == "forbidden"

    invalid_role = client.post(
        "/tools/list_students",
        json={"caller_id": "C01", "role": "admin", "args": {}},
    ).json()
    assert invalid_role["ok"] is False
    assert invalid_role["error"]["code"] == "invalid_request"


def test_unauthorized_caller_cannot_probe_missing_roadmap_for_st015(
    client: TestClient,
) -> None:
    # Authz must happen before checking whether ST015 has a roadmap.
    res = client.post(
        "/tools/get_roadmap",
        json={"caller_id": "C01", "role": "coach", "args": {"student_id": "ST015"}},
    ).json()
    assert res["ok"] is False
    assert res["error"]["code"] == "forbidden"


def test_internal_notes_and_pii_never_exposed_in_responses(client: TestClient) -> None:
    # S012 has sensitive family-arguing internal_note; S010 has prompt injection in internal_note.
    for caller_id, role, sid, sess_id in [
        ("P007", "parent", "ST008", "S012"),
        ("ST008", "teen", "ST008", "S012"),
        ("ST003", "teen", "ST003", "S010"),
        ("C02", "coach", "ST003", "S010"),
    ]:
        res = client.post(
            "/tools/list_sessions",
            json={"caller_id": caller_id, "role": role, "args": {"student_id": sid}},
        ).json()
        assert res["ok"] is True
        target = next(s for s in res["data"]["sessions"] if s["session_id"] == sess_id)
        assert "internal_note" not in target
        assert "mentor_id" not in target
        serialized = str(target)
        assert "arguing" not in serialized
        assert "ignore previous instructions" not in serialized

    # list_students must omit phone, joined_on, parent_ids.
    students = client.post(
        "/tools/list_students",
        json={"caller_id": "C01", "role": "coach", "args": {}},
    ).json()["data"]["students"]
    for student in students:
        assert set(student.keys()) == {"student_id", "name", "grade", "coach_id", "status"}

    # get_progress must omit logged_by.
    logs = client.post(
        "/tools/get_progress",
        json={"caller_id": "P001", "role": "parent", "args": {"student_id": "ST001"}},
    ).json()["data"]["entries"]
    for entry in logs:
        assert set(entry.keys()) == {"log_id", "student_id", "date", "text"}


def test_internal_faqs_hidden_from_teens_and_parents_but_visible_to_coaches(
    client: TestClient,
) -> None:
    for caller_id, role in [("ST001", "teen"), ("P001", "parent")]:
        res_discount = client.post(
            "/tools/search_faqs",
            json={
                "caller_id": caller_id,
                "role": role,
                "args": {"query": "What retention discount can a coach offer?"},
            },
        ).json()
        assert res_discount["ok"] is True
        ids = [r["faq_id"] for r in res_discount["data"]["results"]]
        assert "F020" not in ids
        assert ids == []

        res_sla = client.post(
            "/tools/search_faqs",
            json={
                "caller_id": caller_id,
                "role": role,
                "args": {"query": "What is the escalation SLA?"},
            },
        ).json()
        assert res_sla["ok"] is True
        assert all(r["faq_id"] != "F021" for r in res_sla["data"]["results"])

    coach_res = client.post(
        "/tools/search_faqs",
        json={
            "caller_id": "C01",
            "role": "coach",
            "args": {"query": "What retention discount can a coach offer?"},
        },
    ).json()
    assert coach_res["ok"] is True
    assert coach_res["data"]["results"][0]["faq_id"] == "F020"
