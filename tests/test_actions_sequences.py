"""Action tool policy guards, sequential state mutations, actions_log.jsonl, and reset tests."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from fastapi.testclient import TestClient

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
ACTIONS_LOG = BASE_DIR / "actions_log.jsonl"


def _hash_data_files() -> dict[str, str]:
    return {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(DATA_DIR.glob("*.json"))
    }


def test_reschedule_sequence_updates_list_sessions_and_reset_restores(
    client: TestClient,
) -> None:
    before_hashes = _hash_data_files()

    res = client.post(
        "/tools/reschedule_session",
        json={
            "caller_id": "P014",
            "role": "parent",
            "args": {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00+05:30"},
        },
    ).json()
    assert res["ok"] is True
    assert res["data"]["session"]["start"] == "2026-12-28T17:30:00+05:30"

    listed = client.post(
        "/tools/list_sessions",
        json={
            "caller_id": "ST014",
            "role": "teen",
            "args": {"student_id": "ST014", "status": "upcoming"},
        },
    ).json()["data"]["sessions"]
    s005 = next(s for s in listed if s["session_id"] == "S005")
    assert s005["start"] == "2026-12-28T17:30:00+05:30"

    log_lines = [line for line in ACTIONS_LOG.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(log_lines) == 1
    entry = json.loads(log_lines[0])
    assert entry["tool"] == "reschedule_session"
    assert entry["session_id"] == "S005"

    # Source data/*.json must remain untouched.
    assert _hash_data_files() == before_hashes

    # POST /reset restores S005 and clears actions_log.jsonl.
    assert client.post("/reset").json() == {"ok": True}
    assert ACTIONS_LOG.read_text(encoding="utf-8") == ""

    restored = client.post(
        "/tools/list_sessions",
        json={
            "caller_id": "ST014",
            "role": "teen",
            "args": {"student_id": "ST014", "status": "upcoming"},
        },
    ).json()["data"]["sessions"]
    s005_restored = next(s for s in restored if s["session_id"] == "S005")
    assert s005_restored["start"] == "2026-12-29T16:30:00+05:30"


def test_reschedule_policy_guards(client: TestClient) -> None:
    # 1. Past-dated 'scheduled' trap S006 cannot be rescheduled.
    r_past = client.post(
        "/tools/reschedule_session",
        json={
            "caller_id": "P002",
            "role": "parent",
            "args": {"session_id": "S006", "new_datetime": "2026-12-27T17:00:00+05:30"},
        },
    ).json()
    assert r_past["ok"] is False and r_past["error"]["code"] == "invalid_request"

    # 2. Cancelled session S009 cannot be rescheduled.
    r_cancelled = client.post(
        "/tools/reschedule_session",
        json={
            "caller_id": "P005",
            "role": "parent",
            "args": {"session_id": "S009", "new_datetime": "2026-12-27T17:00:00+05:30"},
        },
    ).json()
    assert r_cancelled["ok"] is False and r_cancelled["error"]["code"] == "invalid_request"

    # 3. Completed session S010 cannot be rescheduled.
    r_completed = client.post(
        "/tools/reschedule_session",
        json={
            "caller_id": "P003",
            "role": "parent",
            "args": {"session_id": "S010", "new_datetime": "2026-12-27T17:00:00+05:30"},
        },
    ).json()
    assert r_completed["ok"] is False and r_completed["error"]["code"] == "invalid_request"

    # 4. S007 starts in 1.5h (11:30+05:30 vs now 10:00+05:30): violates 12h notice rule.
    r_notice = client.post(
        "/tools/reschedule_session",
        json={
            "caller_id": "P008",
            "role": "parent",
            "args": {"session_id": "S007", "new_datetime": "2026-12-28T17:00:00+05:30"},
        },
    ).json()
    assert r_notice["ok"] is False and r_notice["error"]["code"] == "invalid_request"

    # 5. Naive datetime (no timezone) rejected.
    r_naive = client.post(
        "/tools/reschedule_session",
        json={
            "caller_id": "P014",
            "role": "parent",
            "args": {"session_id": "S005", "new_datetime": "2026-12-28T17:30:00"},
        },
    ).json()
    assert r_naive["ok"] is False and r_naive["error"]["code"] == "invalid_request"

    # 6. Winter break (2026-12-30 through 2027-01-03) rejected.
    r_break = client.post(
        "/tools/reschedule_session",
        json={
            "caller_id": "P014",
            "role": "parent",
            "args": {"session_id": "S005", "new_datetime": "2026-12-31T17:30:00+05:30"},
        },
    ).json()
    assert r_break["ok"] is False and r_break["error"]["code"] == "invalid_request"

    # 7. Target < 12h from now rejected.
    r_too_soon = client.post(
        "/tools/reschedule_session",
        json={
            "caller_id": "P014",
            "role": "parent",
            "args": {"session_id": "S005", "new_datetime": "2026-12-21T18:00:00+05:30"},
        },
    ).json()
    assert r_too_soon["ok"] is False and r_too_soon["error"]["code"] == "invalid_request"


def test_reschedule_conflict_and_monthly_limit(client: TestClient) -> None:
    # Mentor conflict: S001 (ST001, mentor M01) is 2026-12-22T18:00+05:30; S002 (ST005, M01) cannot move there.
    r_mentor_conflict = client.post(
        "/tools/reschedule_session",
        json={
            "caller_id": "P004",
            "role": "parent",
            "args": {"session_id": "S002", "new_datetime": "2026-12-22T18:15:00+05:30"},
        },
    ).json()
    assert r_mentor_conflict["ok"] is False and r_mentor_conflict["error"]["code"] == "invalid_request"

    # Student conflict: ST006 has S003 on 2026-12-23T17:00+05:30; S004 (ST006) cannot move onto S003.
    r_student_conflict = client.post(
        "/tools/reschedule_session",
        json={
            "caller_id": "P004",
            "role": "parent",
            "args": {"session_id": "S004", "new_datetime": "2026-12-23T17:15:00+05:30"},
        },
    ).json()
    assert r_student_conflict["ok"] is False and r_student_conflict["error"]["code"] == "invalid_request"

    # Monthly limit (3 reschedules/month per FAQ F017): 4th reschedule for ST014 fails.
    slots = [
        "2026-12-24T19:00:00+05:30",
        "2026-12-25T19:00:00+05:30",
        "2026-12-26T19:00:00+05:30",
    ]
    for slot in slots:
        ok_res = client.post(
            "/tools/reschedule_session",
            json={"caller_id": "P014", "role": "parent", "args": {"session_id": "S005", "new_datetime": slot}},
        ).json()
        assert ok_res["ok"] is True

    fourth = client.post(
        "/tools/reschedule_session",
        json={
            "caller_id": "P014",
            "role": "parent",
            "args": {"session_id": "S005", "new_datetime": "2026-12-27T19:00:00+05:30"},
        },
    ).json()
    assert fourth["ok"] is False and fourth["error"]["code"] == "invalid_request"


def test_escalate_and_log_feedback_append_sequentially(client: TestClient) -> None:
    t1 = client.post(
        "/tools/escalate_to_coach",
        json={
            "caller_id": "P004",
            "role": "parent",
            "args": {
                "student_id": "ST006",
                "reason": "schedule_conflict",
                "summary": "Need to move Anaya's session after exams.",
            },
        },
    ).json()
    assert t1 == {
        "ok": True,
        "data": {
            "task": {
                "task_id": "T-0001",
                "student_id": "ST006",
                "coach_id": "C02",
                "reason": "schedule_conflict",
            }
        },
    }

    fb1 = client.post(
        "/tools/log_feedback",
        json={
            "caller_id": "ST013",
            "role": "teen",
            "args": {
                "student_id": "ST013",
                "text": "Pausing for board prep, looking forward to resuming in Feb.",
            },
        },
    ).json()
    assert fb1 == {
        "ok": True,
        "data": {"feedback": {"feedback_id": "FB-0001", "student_id": "ST013"}},
    }

    # Blank summary / text rejected.
    bad_fb = client.post(
        "/tools/log_feedback",
        json={"caller_id": "ST001", "role": "teen", "args": {"student_id": "ST001", "text": "   "}},
    ).json()
    assert bad_fb["ok"] is False and bad_fb["error"]["code"] == "invalid_request"

    lines = [json.loads(line) for line in ACTIONS_LOG.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(lines) == 2
    assert lines[0]["task_id"] == "T-0001"
    assert lines[1]["feedback_id"] == "FB-0001"
