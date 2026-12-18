"""Pydantic models, custom error types, and response envelopes."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Role = Literal["teen", "parent", "coach"]
ErrorCode = Literal["forbidden", "not_found", "invalid_request", "needs_clarification"]


class ToolExecutionError(Exception):
    """Domain error mapped directly to the API error envelope."""

    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code: ErrorCode = code
        self.message = message


class ToolRequest(BaseModel):
    """Incoming tool execution payload."""

    model_config = ConfigDict(extra="forbid")

    caller_id: str
    role: str
    args: dict[str, Any] = Field(default_factory=dict)


class ErrorDetail(BaseModel):
    """Structured error object returned when ok is false."""

    code: ErrorCode
    message: str


class ToolResponse(BaseModel):
    """Standard envelope for all POST /tools/<tool_name> responses."""

    ok: bool
    data: dict[str, Any] | None = None
    error: ErrorDetail | None = None


class ListStudentsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(
        default=None,
        description="Optional case-insensitive partial or full student name filter.",
    )


class GetRoadmapArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    student_id: str = Field(
        ...,
        description="Exact student ID (e.g., 'ST001'). Call list_students first if you only have a name.",
    )


class ListSessionsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    student_id: str = Field(
        ...,
        description="Exact student ID (e.g., 'ST001').",
    )
    status: Literal["upcoming", "past"] | None = Field(
        default=None,
        description="Filter by 'upcoming' (scheduled and not yet started), 'past' (already occurred or completed), or omit for all sessions.",
    )


class GetProgressArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    student_id: str = Field(
        ...,
        description="Exact student ID (e.g., 'ST012').",
    )
    from_date: str | None = Field(
        default=None,
        alias="from",
        description="Optional inclusive start date in YYYY-MM-DD format.",
    )
    to: str | None = Field(
        default=None,
        description="Optional inclusive end date in YYYY-MM-DD format.",
    )


class SearchFaqsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(
        ...,
        description="Natural-language question or keywords to search the Alcovia FAQ knowledge base.",
    )


class RescheduleSessionArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    session_id: str = Field(
        ...,
        description="Exact session ID (e.g., 'S005').",
    )
    new_datetime: str = Field(
        ...,
        description="New start timestamp in ISO-8601 format with explicit timezone offset (e.g., '2026-12-28T17:30:00+05:30').",
    )


class EscalateToCoachArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    student_id: str = Field(
        ...,
        description="Exact student ID (e.g., 'ST009').",
    )
    reason: str = Field(
        ...,
        description="Short category or reason code for the escalation (e.g., 'mentor_change', 'schedule_conflict', 'student_wellbeing').",
    )
    summary: str = Field(
        ...,
        description="Clear summary of the issue and requested follow-up for the student's coach.",
    )


class LogFeedbackArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    student_id: str = Field(
        ...,
        description="Exact student ID (e.g., 'ST010').",
    )
    text: str = Field(
        ...,
        description="Verbatim or clearly summarized feedback or complaint from the caller.",
    )
