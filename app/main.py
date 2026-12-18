"""FastAPI HTTP entrypoint for the Alcovia assistant tool layer."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.models import ToolExecutionError, ToolRequest
from app.store import DataStore
from app.tools import execute_tool, list_tool_definitions

app = FastAPI(
    title="Alcovia Assistant Tool Layer",
    version="1.0.0",
    description="Deterministic, least-privilege HTTP tool service for Alcovia's AI assistant.",
)
store = DataStore()


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    _request: Request,
    exc: RequestValidationError,
) -> JSONResponse:
    details = "; ".join(
        f"{'.'.join(str(part) for part in err['loc'])}: {err['msg']}"
        for err in exc.errors()
    )
    return JSONResponse(
        status_code=200,
        content={
            "ok": False,
            "error": {"code": "invalid_request", "message": f"Malformed request: {details}"},
        },
    )


@app.get("/tools")
def get_tools() -> dict[str, object]:
    """Return available tool names, LLM-ready descriptions, and JSON argument schemas."""
    return {"tools": list_tool_definitions()}


@app.post("/tools/{tool_name}")
def post_tool(tool_name: str, request: ToolRequest) -> JSONResponse:
    """Execute one of the 8 assistant tools with centralized RBAC enforcement."""
    try:
        data = execute_tool(
            store=store,
            tool_name=tool_name,
            caller_id=request.caller_id,
            role=request.role,
            raw_args=request.args,
        )
        return JSONResponse(status_code=200, content={"ok": True, "data": data})
    except ToolExecutionError as exc:
        return JSONResponse(
            status_code=200,
            content={"ok": False, "error": {"code": exc.code, "message": exc.message}},
        )


@app.post("/reset")
def reset_state() -> dict[str, object]:
    """Restore original dataset from data/ and clear actions_log.jsonl."""
    store.reset()
    return {"ok": True}
