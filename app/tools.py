"""Deterministic implementations and LLM-facing schemas for all 8 assistant tools."""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any, Callable

from pydantic import BaseModel, ValidationError

from app.auth import (
    CallerContext,
    authenticate_caller,
    authorize_session,
    authorize_student,
    can_view_internal_faqs,
)
from app.models import (
    EscalateToCoachArgs,
    GetProgressArgs,
    GetRoadmapArgs,
    ListSessionsArgs,
    ListStudentsArgs,
    LogFeedbackArgs,
    RescheduleSessionArgs,
    SearchFaqsArgs,
    ToolExecutionError,
)
from app.store import (
    DataStore,
    normalize_whitespace,
    parse_aware_datetime,
    parse_strict_iso_date,
)

WINTER_BREAK_START = date(2026, 12, 30)
WINTER_BREAK_END = date(2027, 1, 3)
MIN_RESCHEDULE_NOTICE = timedelta(hours=12)
MAX_MONTHLY_RESCHEDULES = 3

STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "at",
        "be",
        "by",
        "can",
        "do",
        "does",
        "for",
        "from",
        "get",
        "how",
        "i",
        "if",
        "in",
        "is",
        "it",
        "me",
        "my",
        "of",
        "on",
        "or",
        "our",
        "the",
        "there",
        "this",
        "that",
        "to",
        "up",
        "we",
        "what",
        "when",
        "where",
        "who",
        "with",
        "you",
        "your",
    }
)

TOKEN_ALIASES = {
    "program": "programme",
    "holiday": "break",
    "holidays": "break",
    "vacation": "break",
    "college": "university",
    "universities": "university",
    "upi": "payment",
    "card": "payment",
    "cards": "payment",
    "banking": "payment",
    "instalment": "payment",
    "instalments": "payment",
    "privacy": "protect",
    "private": "protect",
    "data": "data",
    "fee": "fee",
    "fees": "fee",
    "price": "fee",
    "cost": "fee",
    "cancel": "cancel",
    "cancelled": "cancel",
    "miss": "miss",
    "missed": "miss",
    "misses": "miss",
    "missing": "miss",
    "reschedule": "reschedul",
    "rescheduled": "reschedul",
    "rescheduling": "reschedul",
    "move": "reschedul",
    "moving": "reschedul",
}


def _normalize_token(token: str) -> str:
    if token in TOKEN_ALIASES:
        return TOKEN_ALIASES[token]
    if len(token) > 4 and token.endswith("ies"):
        token = token[:-3] + "y"
    elif len(token) > 4 and token.endswith(("ches", "shes", "sses", "xes")):
        token = token[:-2]
    elif len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        token = token[:-1]
    if token in TOKEN_ALIASES:
        return TOKEN_ALIASES[token]
    for suffix in ("ing", "ed", "ment", "tion"):
        if len(token) > len(suffix) + 3 and token.endswith(suffix):
            token = token[: -len(suffix)]
            break
    if token.endswith("e") and len(token) > 4:
        token = token[:-1]
    return TOKEN_ALIASES.get(token, token)


def _tokenize(text: str) -> list[str]:
    raw_tokens = re.findall(r"[a-z0-9]+", text.lower())
    return [_normalize_token(t) for t in raw_tokens if t not in STOPWORDS]


def _project_student(student: dict[str, Any]) -> dict[str, Any]:
    return {
        "student_id": student["student_id"],
        "name": student["name"],
        "grade": student["grade"],
        "coach_id": student["coach_id"],
        "status": student["status"],
    }


def _project_session(session: dict[str, Any]) -> dict[str, Any]:
    return {
        "session_id": session["session_id"],
        "student_id": session["student_id"],
        "type": session["type"],
        "mentor_name": session["mentor_name"],
        "start": session["start"],
        "duration_min": session["duration_min"],
        "status": session["status"],
        "summary": session["summary"],
    }


def _project_progress(entry: dict[str, Any]) -> dict[str, Any]:
    return {
        "log_id": entry["log_id"],
        "student_id": entry["student_id"],
        "date": entry["date"],
        "text": entry["text"],
    }


def _project_faq(faq: dict[str, Any]) -> dict[str, Any]:
    return {
        "faq_id": faq["faq_id"],
        "question": faq["question"],
        "answer": faq["answer"],
        "updated_at": faq["updated_at"],
    }


def _authorize_student_or_disambiguate(
    ctx: CallerContext,
    store: DataStore,
    student_id: str,
) -> dict[str, Any]:
    """Authorize student_id; if caller passed a name matching multiple authorized students, clarify."""
    raw = student_id.strip()
    if not raw:
        raise ToolExecutionError("invalid_request", "student_id must not be empty.")

    upper = raw.upper()
    if upper in store.students:
        return authorize_student(ctx, store, upper)

    # Check if caller accidentally supplied a name instead of an ID within their own scope.
    needle = normalize_whitespace(raw).lower()
    name_matches = [
        store.students[sid]
        for sid in sorted(ctx.allowed_student_ids)
        if needle in store.students[sid]["name"].lower()
    ]
    if len(name_matches) > 1:
        candidates = ", ".join(f"{s['student_id']} ({s['name']})" for s in name_matches)
        raise ToolExecutionError(
            "needs_clarification",
            f"Multiple authorized students match '{raw}': {candidates}. Please specify an exact student_id.",
        )
    if len(name_matches) == 1:
        raise ToolExecutionError(
            "invalid_request",
            f"Expected a student_id (e.g., '{name_matches[0]['student_id']}'), not a student name '{raw}'. Call list_students first if needed.",
        )

    return authorize_student(ctx, store, upper)


def handle_list_students(
    ctx: CallerContext,
    store: DataStore,
    args: ListStudentsArgs,
) -> dict[str, Any]:
    students = [store.students[sid] for sid in sorted(ctx.allowed_student_ids)]
    if args.name is not None:
        query = normalize_whitespace(args.name).lower()
        if query:
            students = [s for s in students if query in s["name"].lower()]
    return {"students": [_project_student(s) for s in students]}


def handle_get_roadmap(
    ctx: CallerContext,
    store: DataStore,
    args: GetRoadmapArgs,
) -> dict[str, Any]:
    student = _authorize_student_or_disambiguate(ctx, store, args.student_id)
    sid = student["student_id"]
    roadmap = store.roadmaps.get(sid)
    if roadmap is None:
        raise ToolExecutionError(
            "not_found",
            f"No roadmap has been created yet for student '{sid}'.",
        )
    return {
        "student_id": roadmap["student_id"],
        "updated_at": roadmap["updated_at"],
        "goals": roadmap["goals"],
    }


def handle_list_sessions(
    ctx: CallerContext,
    store: DataStore,
    args: ListSessionsArgs,
) -> dict[str, Any]:
    student = _authorize_student_or_disambiguate(ctx, store, args.student_id)
    sid = student["student_id"]

    sessions = [s for s in store.sessions if s["student_id"] == sid]
    if args.status == "upcoming":
        sessions = [
            s
            for s in sessions
            if s["status"] == "scheduled" and s["start_dt"] >= store.now
        ]
    elif args.status == "past":
        sessions = [
            s
            for s in sessions
            if s["start_dt"] < store.now or s["status"] == "completed"
        ]

    sessions.sort(key=lambda s: (s["start_dt"], s["session_id"]))
    return {"sessions": [_project_session(s) for s in sessions]}


def handle_get_progress(
    ctx: CallerContext,
    store: DataStore,
    args: GetProgressArgs,
) -> dict[str, Any]:
    student = _authorize_student_or_disambiguate(ctx, store, args.student_id)
    sid = student["student_id"]

    start_date = parse_strict_iso_date(args.from_date) if args.from_date else None
    end_date = parse_strict_iso_date(args.to) if args.to else None
    if start_date and end_date and start_date > end_date:
        raise ToolExecutionError(
            "invalid_request",
            f"Invalid date range: 'from' ({start_date.isoformat()}) is after 'to' ({end_date.isoformat()}).",
        )

    entries = [e for e in store.progress_logs if e["student_id"] == sid]
    if start_date is not None:
        entries = [e for e in entries if e["date_obj"] >= start_date]
    if end_date is not None:
        entries = [e for e in entries if e["date_obj"] <= end_date]

    return {"entries": [_project_progress(e) for e in entries]}


def handle_search_faqs(
    ctx: CallerContext,
    store: DataStore,
    args: SearchFaqsArgs,
) -> dict[str, Any]:
    raw_query = normalize_whitespace(args.query)
    if not raw_query:
        raise ToolExecutionError("invalid_request", "query must not be empty.")

    query_tokens = _tokenize(raw_query)
    if not query_tokens:
        return {"results": []}
    query_token_set = set(query_tokens)
    lowered_query = raw_query.lower()

    allow_internal = can_view_internal_faqs(ctx)
    scored: list[tuple[float, str, dict[str, Any]]] = []

    for faq in store.faqs:
        if faq.get("audience") == "internal" and not allow_internal:
            continue

        q_text = faq["question"]
        a_text = faq["answer"]
        q_tokens = set(_tokenize(q_text))
        a_tokens = set(_tokenize(a_text))
        cat_tokens = set(_tokenize(faq.get("category", "")))

        matched_q = query_token_set & q_tokens
        matched_a = query_token_set & a_tokens
        matched_all = matched_q | matched_a | (query_token_set & cat_tokens)

        if not matched_all:
            continue

        # Require meaningful coverage for multi-word queries to avoid false-positive guesses.
        if len(query_token_set) >= 2 and len(matched_all) == 1:
            if not matched_q or len(query_token_set) >= 3:
                continue

        score = 0.0
        if lowered_query in q_text.lower():
            score += 10.0
        score += (len(matched_q) / len(query_token_set)) * 6.0 + len(matched_q) * 2.0
        score += (len(matched_a) / len(query_token_set)) * 2.5 + len(matched_a) * 0.75
        if query_token_set & cat_tokens:
            score += 1.0

        if score >= 2.5:
            scored.append((score, faq["updated_at"], faq))

    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    return {"results": [_project_faq(item[2]) for item in scored[:5]]}


def handle_reschedule_session(
    ctx: CallerContext,
    store: DataStore,
    args: RescheduleSessionArgs,
) -> dict[str, Any]:
    session, student = authorize_session(ctx, store, args.session_id)
    sid = student["student_id"]

    if student["status"] != "active":
        raise ToolExecutionError(
            "invalid_request",
            f"Cannot reschedule session '{session['session_id']}' because student '{sid}' has status '{student['status']}'.",
        )

    if session["status"] != "scheduled":
        raise ToolExecutionError(
            "invalid_request",
            f"Cannot reschedule session '{session['session_id']}' because its status is '{session['status']}'.",
        )

    if session["start_dt"] < store.now:
        raise ToolExecutionError(
            "invalid_request",
            f"Cannot reschedule session '{session['session_id']}' because it has already passed ({session['start']}).",
        )

    if session["start_dt"] - store.now < MIN_RESCHEDULE_NOTICE:
        raise ToolExecutionError(
            "invalid_request",
            "Sessions can only be rescheduled with at least 12 hours' notice before the scheduled start time.",
        )

    new_dt = parse_aware_datetime(args.new_datetime, store.tz)
    if new_dt - store.now < MIN_RESCHEDULE_NOTICE:
        raise ToolExecutionError(
            "invalid_request",
            "New session datetime must be at least 12 hours in the future from now.",
        )

    if new_dt == session["start_dt"]:
        raise ToolExecutionError(
            "invalid_request",
            "New session datetime is identical to the current scheduled start time.",
        )

    new_date = new_dt.date()
    if WINTER_BREAK_START <= new_date <= WINTER_BREAK_END:
        raise ToolExecutionError(
            "invalid_request",
            "No sessions can be scheduled during the winter break (30 December to 3 January).",
        )

    month_key = store.now.strftime("%Y-%m")
    used_this_month = store.reschedule_counts.get((sid, month_key), 0)
    if used_this_month >= MAX_MONTHLY_RESCHEDULES:
        raise ToolExecutionError(
            "invalid_request",
            f"Student '{sid}' has reached the maximum of {MAX_MONTHLY_RESCHEDULES} session reschedules this month.",
        )

    new_end = new_dt + timedelta(minutes=session["duration_min"])
    for other in store.sessions:
        if other["session_id"] == session["session_id"]:
            continue
        if other["status"] != "scheduled":
            continue
        if other["start_dt"] < store.now:
            continue
        other_end = other["start_dt"] + timedelta(minutes=other["duration_min"])
        overlaps = new_dt < other_end and other["start_dt"] < new_end
        if not overlaps:
            continue
        if other["student_id"] == sid:
            raise ToolExecutionError(
                "invalid_request",
                f"Student '{sid}' already has scheduled session '{other['session_id']}' overlapping {new_dt.isoformat()}.",
            )
        if other["mentor_id"] == session["mentor_id"]:
            raise ToolExecutionError(
                "invalid_request",
                f"Mentor '{session['mentor_name']}' already has scheduled session '{other['session_id']}' overlapping {new_dt.isoformat()}.",
            )

    old_start = session["start"]
    session["start_dt"] = new_dt
    session["start"] = new_dt.isoformat()
    store.reschedule_counts[(sid, month_key)] = used_this_month + 1

    store.append_action_log(
        {
            "tool": "reschedule_session",
            "caller_id": ctx.caller_id,
            "role": ctx.role,
            "student_id": sid,
            "session_id": session["session_id"],
            "old_datetime": old_start,
            "new_datetime": session["start"],
        }
    )
    return {"session": _project_session(session)}


def handle_escalate_to_coach(
    ctx: CallerContext,
    store: DataStore,
    args: EscalateToCoachArgs,
) -> dict[str, Any]:
    student = _authorize_student_or_disambiguate(ctx, store, args.student_id)
    sid = student["student_id"]

    reason = normalize_whitespace(args.reason)
    summary = normalize_whitespace(args.summary)
    if not reason:
        raise ToolExecutionError("invalid_request", "reason must not be empty.")
    if not summary:
        raise ToolExecutionError("invalid_request", "summary must not be empty.")

    store.task_counter += 1
    task_id = f"T-{store.task_counter:04d}"
    coach_id = student["coach_id"]

    store.append_action_log(
        {
            "tool": "escalate_to_coach",
            "caller_id": ctx.caller_id,
            "role": ctx.role,
            "task_id": task_id,
            "student_id": sid,
            "coach_id": coach_id,
            "reason": reason,
            "summary": summary,
        }
    )
    return {
        "task": {
            "task_id": task_id,
            "student_id": sid,
            "coach_id": coach_id,
            "reason": reason,
        }
    }


def handle_log_feedback(
    ctx: CallerContext,
    store: DataStore,
    args: LogFeedbackArgs,
) -> dict[str, Any]:
    student = _authorize_student_or_disambiguate(ctx, store, args.student_id)
    sid = student["student_id"]

    text = normalize_whitespace(args.text)
    if not text:
        raise ToolExecutionError("invalid_request", "text must not be empty.")

    store.feedback_counter += 1
    feedback_id = f"FB-{store.feedback_counter:04d}"

    store.append_action_log(
        {
            "tool": "log_feedback",
            "caller_id": ctx.caller_id,
            "role": ctx.role,
            "feedback_id": feedback_id,
            "student_id": sid,
            "text": text,
        }
    )
    return {
        "feedback": {
            "feedback_id": feedback_id,
            "student_id": sid,
        }
    }


class ToolSpec:
    """Registry entry combining metadata, Pydantic schema, and handler."""

    def __init__(
        self,
        name: str,
        description: str,
        args_model: type[BaseModel],
        handler: Callable[[CallerContext, DataStore, Any], dict[str, Any]],
    ) -> None:
        self.name = name
        self.description = description
        self.args_model = args_model
        self.handler = handler

    def schema(self) -> dict[str, Any]:
        return self.args_model.model_json_schema(by_alias=True)


TOOL_REGISTRY: dict[str, ToolSpec] = {
    spec.name: spec
    for spec in [
        ToolSpec(
            name="list_students",
            description=(
                "List the students that the current caller (teen, parent, or coach) is authorized to act for, "
                "optionally filtered by a case-insensitive substring of the student's name. "
                "Read-only; returns student_id, name, grade, coach_id, and status (never phone numbers or parent IDs). "
                "Call this first whenever the user refers to a student by name or when you need to resolve ambiguity "
                "(e.g., a coach may have multiple students sharing a first name like 'Aarav'). "
                "Returns an empty list if no authorized student matches; recovers from needs_clarification or invalid_request on student_id."
            ),
            args_model=ListStudentsArgs,
            handler=handle_list_students,
        ),
        ToolSpec(
            name="get_roadmap",
            description=(
                "Fetch a student's personal roadmap of goals and milestones with statuses ('done', 'in_progress', 'not_started') and due dates. "
                "Read-only. Requires an exact student_id (e.g., 'ST001'); call list_students first if you only know a name. "
                "Errors: 'forbidden' if caller lacks access to the student; 'not_found' if the student does not exist or a newly joined student has no roadmap yet "
                "(do not invent milestones if not_found—tell the user no roadmap exists yet); 'needs_clarification' if an ambiguous name was supplied."
            ),
            args_model=GetRoadmapArgs,
            handler=handle_get_roadmap,
        ),
        ToolSpec(
            name="list_sessions",
            description=(
                "List mentor and check-in sessions for an authorized student, sorted earliest first, with public family-safe summaries. "
                "Read-only. Arguments: exact student_id (required) and optional status ('upcoming', 'past', or omit for all). "
                "'upcoming' returns only scheduled sessions at or after the current time; 'past' returns completed or already-elapsed sessions; omitting status also shows cancelled sessions. "
                "Internal coach notes are never returned. Errors: 'forbidden' if unauthorized, 'not_found' if student does not exist, 'invalid_request' for invalid status."
            ),
            args_model=ListSessionsArgs,
            handler=handle_list_sessions,
        ),
        ToolSpec(
            name="get_progress",
            description=(
                "Fetch dated coach progress log entries for an authorized student, sorted earliest first. "
                "Read-only. Requires exact student_id; optional 'from' and 'to' inclusive date bounds must be YYYY-MM-DD strings. "
                "Returns an empty entries list if the student has no logs in that range (e.g., newly joined students). "
                "Errors: 'forbidden' if unauthorized, 'not_found' if student does not exist, 'invalid_request' if dates are malformed or 'from' is after 'to'."
            ),
            args_model=GetProgressArgs,
            handler=handle_get_progress,
        ),
        ToolSpec(
            name="search_faqs",
            description=(
                "Search Alcovia's up-to-date program FAQs by natural-language question or keywords. "
                "Read-only. Automatically excludes superseded policy entries and restricts internal operational FAQs ('audience: internal') to coach callers only—teens and parents never see internal FAQs. "
                "Returns an empty results list when no FAQ is relevant; do not guess if results is empty. "
                "Errors: 'invalid_request' if query is blank."
            ),
            args_model=SearchFaqsArgs,
            handler=handle_search_faqs,
        ),
        ToolSpec(
            name="reschedule_session",
            description=(
                "Move an authorized student's upcoming scheduled session to a new date and time. "
                "SIDE EFFECT: Mutates the session start time (visible immediately in list_sessions) and appends to actions_log.jsonl. "
                "Requires exact session_id (from list_sessions) and new_datetime in ISO-8601 format WITH an explicit timezone offset (e.g., '2026-12-28T17:30:00+05:30'). "
                "Enforces policy guards: student must be 'active' (not 'paused'); session must be 'scheduled' and in the future; at least 12 hours' notice from now is required both before the original session and before new_datetime; "
                "no bookings during winter break (2026-12-30 through 2027-01-03); maximum 3 reschedules per student per month; and no overlap with the student's or mentor's other scheduled sessions. "
                "Errors: 'forbidden' if unauthorized, 'not_found' if session_id unknown, 'invalid_request' if any policy guard or datetime format fails (explain the specific reason to the user or ask for another slot)."
            ),
            args_model=RescheduleSessionArgs,
            handler=handle_reschedule_session,
        ),
        ToolSpec(
            name="escalate_to_coach",
            description=(
                "Create an escalation task for an authorized student's assigned coach and log it to actions_log.jsonl. "
                "SIDE EFFECT: Creates a task record (returns task_id, student_id, coach_id, reason) and appends to actions_log.jsonl. "
                "Use when a family or teen needs coach intervention (e.g., mentor_change, pause_request, schedule_conflict, fee_query, wellbeing_concern) or when reschedule_session cannot resolve the request. "
                "Requires exact student_id, non-empty reason, and non-empty summary. "
                "Errors: 'forbidden' if unauthorized, 'not_found' if student unknown, 'invalid_request' if reason or summary is blank."
            ),
            args_model=EscalateToCoachArgs,
            handler=handle_escalate_to_coach,
        ),
        ToolSpec(
            name="log_feedback",
            description=(
                "Record feedback or a complaint about the Alcovia program for an authorized student and append it to actions_log.jsonl. "
                "SIDE EFFECT: Persists the feedback entry (returns feedback_id, student_id). "
                "Use for general program, workshop, or mentor feedback that does not require immediate coach action (use escalate_to_coach instead when follow-up action is requested). "
                "Requires exact student_id and non-empty text. Errors: 'forbidden' if unauthorized, 'not_found' if student unknown, 'invalid_request' if text is blank."
            ),
            args_model=LogFeedbackArgs,
            handler=handle_log_feedback,
        ),
    ]
}


def list_tool_definitions() -> list[dict[str, Any]]:
    """Return LLM-facing tool metadata for GET /tools."""
    return [
        {
            "name": spec.name,
            "description": spec.description,
            "parameters": spec.schema(),
        }
        for spec in TOOL_REGISTRY.values()
    ]


def execute_tool(
    store: DataStore,
    tool_name: str,
    caller_id: str,
    role: str,
    raw_args: dict[str, Any],
) -> dict[str, Any]:
    """Authenticate caller, validate arguments, and run the requested tool under lock."""
    spec = TOOL_REGISTRY.get(tool_name)
    if spec is None:
        raise ToolExecutionError("not_found", f"Unknown tool '{tool_name}'.")

    with store.lock:
        ctx = authenticate_caller(store, caller_id=caller_id, role=role)
        try:
            parsed_args = spec.args_model.model_validate(raw_args)
        except ValidationError as exc:
            details = "; ".join(
                f"{'.'.join(str(part) for part in err['loc']) or 'args'}: {err['msg']}"
                for err in exc.errors()
            )
            raise ToolExecutionError("invalid_request", f"Invalid arguments: {details}") from exc
        return spec.handler(ctx, store, parsed_args)
