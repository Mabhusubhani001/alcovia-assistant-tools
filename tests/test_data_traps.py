"""Tests covering every planted data anomaly, ambiguity, and edge case in data/."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_session_s057_is_deduplicated(client: TestClient) -> None:
    res = client.post(
        "/tools/list_sessions",
        json={"caller_id": "P012", "role": "parent", "args": {"student_id": "ST012"}},
    ).json()
    assert res["ok"] is True
    s057_count = sum(1 for s in res["data"]["sessions"] if s["session_id"] == "S057")
    assert s057_count == 1


def test_utc_z_timestamps_normalized_against_ist_now(client: TestClient) -> None:
    # S007 is 2026-12-21T06:00:00Z = 2026-12-21T11:30:00+05:30 (1.5h AFTER now 10:00+05:30).
    upcoming = client.post(
        "/tools/list_sessions",
        json={
            "caller_id": "P008",
            "role": "parent",
            "args": {"student_id": "ST007", "status": "upcoming"},
        },
    ).json()
    assert upcoming["ok"] is True
    upcoming_ids = [s["session_id"] for s in upcoming["data"]["sessions"]]
    assert "S007" in upcoming_ids
    s007 = next(s for s in upcoming["data"]["sessions"] if s["session_id"] == "S007")
    assert s007["start"] == "2026-12-21T11:30:00+05:30"

    # S008 is 2026-12-20T12:30:00Z = 2026-12-20T18:00:00+05:30 (past).
    past = client.post(
        "/tools/list_sessions",
        json={
            "caller_id": "P010",
            "role": "parent",
            "args": {"student_id": "ST010", "status": "past"},
        },
    ).json()
    assert past["ok"] is True
    assert any(s["session_id"] == "S008" for s in past["data"]["sessions"])


def test_past_scheduled_s006_and_cancelled_s009_classification(client: TestClient) -> None:
    # S006 (ST002) is 2026-12-15 (past) but status='scheduled' in source data.
    st002_up = client.post(
        "/tools/list_sessions",
        json={"caller_id": "ST002", "role": "teen", "args": {"student_id": "ST002", "status": "upcoming"}},
    ).json()["data"]["sessions"]
    assert [s["session_id"] for s in st002_up] == ["S020"]

    st002_past = client.post(
        "/tools/list_sessions",
        json={"caller_id": "ST002", "role": "teen", "args": {"student_id": "ST002", "status": "past"}},
    ).json()["data"]["sessions"]
    assert "S006" in [s["session_id"] for s in st002_past]

    # S009 (ST004) is future but cancelled: omitted from upcoming & past, present when status omitted.
    st004_up = client.post(
        "/tools/list_sessions",
        json={"caller_id": "ST004", "role": "teen", "args": {"student_id": "ST004", "status": "upcoming"}},
    ).json()["data"]["sessions"]
    assert [s["session_id"] for s in st004_up] == ["S028"]

    st004_all = client.post(
        "/tools/list_sessions",
        json={"caller_id": "ST004", "role": "teen", "args": {"student_id": "ST004"}},
    ).json()["data"]["sessions"]
    assert "S009" in [s["session_id"] for s in st004_all]


def test_progress_logs_normalize_lowercase_id_mixed_dates_and_sorting(
    client: TestClient,
) -> None:
    # L010 has lowercase "st003".
    st003_logs = client.post(
        "/tools/get_progress",
        json={"caller_id": "P003", "role": "parent", "args": {"student_id": "ST003"}},
    ).json()
    assert st003_logs["ok"] is True
    entries = st003_logs["data"]["entries"]
    assert [e["log_id"] for e in entries] == ["L010", "L009", "L011", "L012"]
    assert entries[0]["student_id"] == "ST003"

    # L006 ("17/12/2026") and L023 ("07/12/2026") and L042 ("09/11/2026") parsed as DD/MM/YYYY.
    st006_dec = client.post(
        "/tools/get_progress",
        json={
            "caller_id": "P004",
            "role": "parent",
            "args": {"student_id": "ST006", "from": "2026-12-01", "to": "2026-12-10"},
        },
    ).json()["data"]["entries"]
    assert [e["log_id"] for e in st006_dec] == ["L023"]
    assert st006_dec[0]["date"] == "2026-12-07"

    st011_nov = client.post(
        "/tools/get_progress",
        json={
            "caller_id": "ST011",
            "role": "teen",
            "args": {"student_id": "ST011", "from": "2026-11-09", "to": "2026-11-09"},
        },
    ).json()["data"]["entries"]
    assert [e["log_id"] for e in st011_nov] == ["L042"]
    assert st011_nov[0]["date"] == "2026-11-09"


def test_st011_dirty_name_and_aarav_ambiguity(client: TestClient) -> None:
    # C02 coaches both ST003 ("Aarav Mehta") and ST011 (" aarav khanna").
    res = client.post(
        "/tools/list_students",
        json={"caller_id": "C02", "role": "coach", "args": {"name": "Aarav"}},
    ).json()
    assert res["ok"] is True
    assert [(s["student_id"], s["name"]) for s in res["data"]["students"]] == [
        ("ST003", "Aarav Mehta"),
        ("ST011", "aarav khanna"),
    ]

    # Passing ambiguous name 'Aarav' where an exact student_id is required yields needs_clarification.
    clarify = client.post(
        "/tools/get_roadmap",
        json={"caller_id": "C02", "role": "coach", "args": {"student_id": "Aarav"}},
    ).json()
    assert clarify["ok"] is False
    assert clarify["error"]["code"] == "needs_clarification"


def test_new_student_st015_missing_roadmap_and_empty_progress(client: TestClient) -> None:
    roadmap = client.post(
        "/tools/get_roadmap",
        json={"caller_id": "P015", "role": "parent", "args": {"student_id": "ST015"}},
    ).json()
    assert roadmap["ok"] is False
    assert roadmap["error"]["code"] == "not_found"

    progress = client.post(
        "/tools/get_progress",
        json={"caller_id": "ST015", "role": "teen", "args": {"student_id": "ST015"}},
    ).json()
    assert progress["ok"] is True
    assert progress["data"]["entries"] == []


def test_stale_faqs_superseded_and_unknown_query_returns_empty(client: TestClient) -> None:
    reschedule_faq = client.post(
        "/tools/search_faqs",
        json={"caller_id": "ST001", "role": "teen", "args": {"query": "how do I reschedule a session"}},
    ).json()
    assert reschedule_faq["ok"] is True
    ids = [r["faq_id"] for r in reschedule_faq["data"]["results"]]
    assert ids[0] == "F017"
    assert "F002" not in ids

    refund_faq = client.post(
        "/tools/search_faqs",
        json={"caller_id": "P001", "role": "parent", "args": {"query": "refund policy"}},
    ).json()
    assert refund_faq["ok"] is True
    refund_ids = [r["faq_id"] for r in refund_faq["data"]["results"]]
    assert refund_ids[0] == "F018"
    assert "F003" not in refund_ids

    # Out-of-scope query must not guess a nearest FAQ.
    unrelated = client.post(
        "/tools/search_faqs",
        json={"caller_id": "ST001", "role": "teen", "args": {"query": "what is the weather forecast tomorrow"}},
    ).json()
    assert unrelated["ok"] is True
    assert unrelated["data"]["results"] == []
