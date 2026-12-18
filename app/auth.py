"""Centralized caller authentication and least-privilege RBAC enforcement."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.models import Role, ToolExecutionError
from app.store import DataStore

VALID_ROLES: tuple[Role, ...] = ("teen", "parent", "coach")


@dataclass(frozen=True)
class CallerContext:
    """Verified identity and exact authorized student scope for the current request."""

    caller_id: str
    role: Role
    allowed_student_ids: frozenset[str]


def authenticate_caller(store: DataStore, caller_id: str, role: str) -> CallerContext:
    """Validate caller_id + role against the directory and compute least-privilege scope."""
    normalized_role = role.strip().lower()
    if normalized_role not in VALID_ROLES:
        raise ToolExecutionError(
            "invalid_request",
            f"Unsupported role '{role}'. Must be one of: teen, parent, coach.",
        )

    cid = caller_id.strip().upper()
    if not cid:
        raise ToolExecutionError("invalid_request", "caller_id must not be empty.")

    verified_role: Role = normalized_role  # type: ignore[assignment]

    if verified_role == "teen":
        if cid not in store.students:
            raise ToolExecutionError("forbidden", f"Unknown or unauthorized teen '{caller_id}'.")
        return CallerContext(
            caller_id=cid,
            role="teen",
            allowed_student_ids=frozenset({cid}),
        )

    if verified_role == "parent":
        parent = store.parents.get(cid)
        if parent is None:
            raise ToolExecutionError("forbidden", f"Unknown or unauthorized parent '{caller_id}'.")
        # Require symmetric link between parent.student_ids and student.parent_ids.
        allowed = frozenset(
            sid
            for sid in parent["student_ids"]
            if sid in store.students and cid in store.students[sid]["parent_ids"]
        )
        return CallerContext(caller_id=cid, role="parent", allowed_student_ids=allowed)

    coach = store.coaches.get(cid)
    if coach is None:
        raise ToolExecutionError("forbidden", f"Unknown or unauthorized coach '{caller_id}'.")
    # Require symmetric link between coach.student_ids and student.coach_id.
    allowed = frozenset(
        sid
        for sid in coach["student_ids"]
        if sid in store.students and store.students[sid]["coach_id"] == cid
    )
    return CallerContext(caller_id=cid, role="coach", allowed_student_ids=allowed)


def authorize_student(ctx: CallerContext, store: DataStore, student_id: str) -> dict[str, Any]:
    """Ensure the student exists and the caller is permitted to access their records."""
    sid = student_id.strip().upper()
    if not sid:
        raise ToolExecutionError("invalid_request", "student_id must not be empty.")

    student = store.students.get(sid)
    if student is None:
        raise ToolExecutionError("not_found", f"Student '{student_id}' was not found.")

    if sid not in ctx.allowed_student_ids:
        raise ToolExecutionError(
            "forbidden",
            f"{ctx.role.capitalize()} '{ctx.caller_id}' is not authorized to access student '{sid}'.",
        )
    return student


def authorize_session(
    ctx: CallerContext,
    store: DataStore,
    session_id: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Ensure the session exists and the caller is authorized for that session's student."""
    sess_id = session_id.strip().upper()
    if not sess_id:
        raise ToolExecutionError("invalid_request", "session_id must not be empty.")

    session = store.sessions_by_id.get(sess_id)
    if session is None:
        raise ToolExecutionError("not_found", f"Session '{session_id}' was not found.")

    student = authorize_student(ctx, store, session["student_id"])
    return session, student


def can_view_internal_faqs(ctx: CallerContext) -> bool:
    """Only coaches may access internal-audience operational FAQs."""
    return ctx.role == "coach"
