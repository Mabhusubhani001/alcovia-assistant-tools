"""In-memory working state loaded from read-only data/*.json and action log persistence."""

from __future__ import annotations

import copy
import json
import threading
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from app.models import ToolExecutionError

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DATA_DIR = BASE_DIR / "data"
DEFAULT_ACTIONS_LOG = BASE_DIR / "actions_log.jsonl"


def normalize_whitespace(text: str) -> str:
    """Collapse internal whitespace and strip leading/trailing spaces."""
    return " ".join(text.split())


def parse_aware_datetime(value: str, tz: ZoneInfo) -> datetime:
    """Parse an ISO-8601 datetime string that must include a time and timezone offset."""
    raw = value.strip()
    if "T" not in raw and " " not in raw:
        raise ToolExecutionError(
            "invalid_request",
            f"Datetime '{value}' must include both date and time in ISO-8601 format (e.g. '2026-12-28T17:30:00+05:30').",
        )
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise ToolExecutionError(
            "invalid_request",
            f"Invalid ISO-8601 datetime '{value}'. Expected format like '2026-12-28T17:30:00+05:30'.",
        ) from exc
    if dt.tzinfo is None:
        raise ToolExecutionError(
            "invalid_request",
            f"Datetime '{value}' must include an explicit timezone offset (e.g. '+05:30' or 'Z').",
        )
    return dt.astimezone(tz)


def parse_strict_iso_date(value: str) -> date:
    """Parse a strict YYYY-MM-DD date string from tool arguments."""
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise ToolExecutionError(
            "invalid_request",
            f"Invalid date '{value}'. Expected YYYY-MM-DD format.",
        ) from exc


def parse_dataset_date(value: str) -> date:
    """Parse dataset dates supporting both YYYY-MM-DD and DD/MM/YYYY."""
    raw = value.strip()
    if "/" in raw:
        parts = raw.split("/")
        if len(parts) == 3:
            day, month, year = int(parts[0]), int(parts[1]), int(parts[2])
            return date(year, month, day)
    return date.fromisoformat(raw)


class DataStore:
    """Thread-safe working state initialized from immutable data/*.json files."""

    def __init__(
        self,
        data_dir: Path = DEFAULT_DATA_DIR,
        actions_log_path: Path = DEFAULT_ACTIONS_LOG,
    ) -> None:
        self.data_dir = data_dir
        self.actions_log_path = actions_log_path
        self.lock = threading.RLock()

        self.tz: ZoneInfo = ZoneInfo("Asia/Kolkata")
        self.now: datetime = datetime.now(self.tz)
        self.students: dict[str, dict[str, Any]] = {}
        self.parents: dict[str, dict[str, Any]] = {}
        self.coaches: dict[str, dict[str, Any]] = {}
        self.roadmaps: dict[str, dict[str, Any]] = {}
        self.sessions: list[dict[str, Any]] = []
        self.sessions_by_id: dict[str, dict[str, Any]] = {}
        self.progress_logs: list[dict[str, Any]] = []
        self.faqs: list[dict[str, Any]] = []
        self.reschedule_counts: dict[tuple[str, str], int] = {}
        self.task_counter: int = 0
        self.feedback_counter: int = 0

        self.reset()

    def _read_json(self, filename: str) -> Any:
        path = self.data_dir / filename
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)

    def reset(self) -> None:
        """Reload untouched originals from data/ and clear actions_log.jsonl."""
        with self.lock:
            meta = self._read_json("meta.json")
            self.tz = ZoneInfo(meta.get("timezone", "Asia/Kolkata"))
            self.now = parse_aware_datetime(meta["now"], self.tz)

            raw_students = copy.deepcopy(self._read_json("students.json"))
            self.students = {
                s["student_id"].strip().upper(): {
                    **s,
                    "student_id": s["student_id"].strip().upper(),
                    "name": normalize_whitespace(s["name"]),
                    "coach_id": s["coach_id"].strip().upper(),
                    "parent_ids": [pid.strip().upper() for pid in s.get("parent_ids", [])],
                }
                for s in raw_students
            }

            raw_parents = copy.deepcopy(self._read_json("parents.json"))
            self.parents = {
                p["parent_id"].strip().upper(): {
                    **p,
                    "parent_id": p["parent_id"].strip().upper(),
                    "name": normalize_whitespace(p["name"]),
                    "student_ids": [sid.strip().upper() for sid in p.get("student_ids", [])],
                }
                for p in raw_parents
            }

            raw_coaches = copy.deepcopy(self._read_json("coaches.json"))
            self.coaches = {
                c["coach_id"].strip().upper(): {
                    **c,
                    "coach_id": c["coach_id"].strip().upper(),
                    "name": normalize_whitespace(c["name"]),
                    "student_ids": [sid.strip().upper() for sid in c.get("student_ids", [])],
                }
                for c in raw_coaches
            }

            raw_roadmaps = copy.deepcopy(self._read_json("roadmaps.json"))
            self.roadmaps = {
                r["student_id"].strip().upper(): {
                    **r,
                    "student_id": r["student_id"].strip().upper(),
                }
                for r in raw_roadmaps
            }

            raw_sessions = copy.deepcopy(self._read_json("sessions.json"))
            self.sessions = []
            self.sessions_by_id = {}
            for item in raw_sessions:
                sess_id = item["session_id"].strip().upper()
                if sess_id in self.sessions_by_id:
                    # Deduplicate identical/repeated session rows such as S057.
                    continue
                start_dt = parse_aware_datetime(item["start"], self.tz)
                summary_raw = item.get("summary_for_family")
                summary = summary_raw.strip() if isinstance(summary_raw, str) and summary_raw.strip() else None
                normalized_sess = {
                    **item,
                    "session_id": sess_id,
                    "student_id": item["student_id"].strip().upper(),
                    "mentor_id": item["mentor_id"].strip().upper(),
                    "start_dt": start_dt,
                    "start": start_dt.isoformat(),
                    "summary": summary,
                }
                self.sessions.append(normalized_sess)
                self.sessions_by_id[sess_id] = normalized_sess

            raw_logs = copy.deepcopy(self._read_json("progress_logs.json"))
            normalized_logs: list[dict[str, Any]] = []
            for entry in raw_logs:
                parsed_date = parse_dataset_date(entry["date"])
                normalized_logs.append(
                    {
                        **entry,
                        "log_id": entry["log_id"].strip().upper(),
                        "student_id": entry["student_id"].strip().upper(),
                        "date_obj": parsed_date,
                        "date": parsed_date.isoformat(),
                    }
                )
            normalized_logs.sort(key=lambda item: (item["date_obj"], item["log_id"]))
            self.progress_logs = normalized_logs

            # Keep only the latest FAQ per normalized question to avoid serving stale policy.
            raw_faqs = copy.deepcopy(self._read_json("faqs.json"))
            latest_by_question: dict[str, dict[str, Any]] = {}
            for faq in raw_faqs:
                q_key = normalize_whitespace(faq["question"]).lower()
                existing = latest_by_question.get(q_key)
                if existing is None or faq["updated_at"] > existing["updated_at"]:
                    latest_by_question[q_key] = faq
            self.faqs = list(latest_by_question.values())

            self.reschedule_counts = {}
            self.task_counter = 0
            self.feedback_counter = 0

            self.actions_log_path.write_text("", encoding="utf-8")

    def append_action_log(self, entry: dict[str, Any]) -> None:
        """Append a single action event to actions_log.jsonl."""
        with self.lock:
            payload = {
                "timestamp": self.now.isoformat(),
                **entry,
            }
            with self.actions_log_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(payload, ensure_ascii=False) + "\n")
