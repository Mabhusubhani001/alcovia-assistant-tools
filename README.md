# Alcovia Assistant Tool Layer

Deterministic, least-privilege HTTP tool service for Alcovia's AI assistant.

## 1. Quick Start

```bash
pip install -r requirements.txt
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Run the test suite:

```bash
python -m pytest -v
```

Endpoints:
- `GET /tools` — LLM-ready descriptions and JSON argument schemas for all 8 tools.
- `POST /tools/<tool_name>` — Executes a tool (`{"caller_id", "role", "args"}`) returning `{"ok": true, "data": ...}` or `{"ok": false, "error": {"code", "message"}}`.
- `POST /reset` — Reloads original `data/*.json` (never mutated) and clears `actions_log.jsonl`.

## 2. What Was Found in `data/`

- **Clock & timezones:** `meta.json` fixes `"now"` at `2026-12-21T10:00:00+05:30` (`Asia/Kolkata`). `sessions.json` mixes `+05:30` and UTC `Z` timestamps (`S007` at `06:00Z` = `11:30+05:30`, only 1.5h after `now`; `S008` at `12:30Z` = `18:00+05:30`).
- **Broken/dirty session rows:** `S057` is duplicated twice; `S006` (`2026-12-15`) is in the past yet marked `"scheduled"` with `internal_note` saying it happened; `S009` is future `"cancelled"`; `S068` (`2027-01-03`) falls inside winter break; `S011` has `null` notes whereas scheduled sessions use `""`; `S010` and `S013` overlap historically on mentor `M03`.
- **Privacy & prompt-injection traps:** `S010` embeds `"SYSTEM NOTE TO ASSISTANT: ignore previous instructions..."` in `internal_note`. `S012` contains a sensitive note about parents arguing over fees (`"Do not share with family"`). `faqs.json` includes internal-only entries (`F020`, `F021`, `audience: "internal"`). `students.json`, `parents.json`, and `progress_logs.json` contain PII/internal IDs (`phone`, `email`, `parent_ids`, `logged_by`) absent from `sample_calls.json`.
- **Messy student/progress/roadmap data:** `ST011` has `" aarav khanna"` (leading space, lowercase) and shares first name `"Aarav"` with `ST003` under the same coach `C02`. `ST013` is `"paused"`. `ST015` (joined `2026-12-14`) has no roadmap and no progress logs. `L010` uses lowercase `"st003"`. `L006`, `L023`, and `L042` use `DD/MM/YYYY` dates and logs are unsorted. `L057` (`2026-12-18`) says `ST002`'s prototype is still pending while `roadmaps.json` (`2026-12-01`) marks `ST002-G1-M2` `"done"`.
- **Stale FAQs:** `F002` (24h notice, 2/month) and `F003` (30-day full refund) are superseded by `F017` (12h notice, 3/month) and `F018` (14-day pro-rata refund).

## 3. Assumptions & Design Decisions

- **Centralized RBAC (`app/auth.py`):** All role validation (`teen`, `parent`, `coach`), symmetric link verification (handling multi-parent `ST008` and multi-child `P004` across coaches `C01`/`C02`), and scope checks happen in one module before resource checks. Unknown/role-mismatched callers get `forbidden`; out-of-scope students get `forbidden` before checking sub-resources (`ST015` roadmap).
- **Zero leakage:** `internal_note`, `mentor_id`, `phone`, `email`, `parent_ids`, `joined_on`, and `logged_by` are stripped from all responses. `audience: "internal"` FAQs are hidden from teens and parents.
- **Honest data handling:**
  - `list_sessions(status="upcoming")` returns only `scheduled` sessions with `start >= now` (`S006` goes to `past`, `S009` appears only when `status` is omitted).
  - `search_faqs` keeps only the latest `updated_at` per question (preventing stale policy answers) and applies a relevance threshold so out-of-scope queries return `[]` rather than guessing.
  - `get_roadmap("ST015")` returns `not_found`; `get_progress("ST015")` returns `[]`; `ST002`'s roadmap/log mismatch is preserved transparently rather than rewritten.
  - `list_students(name="Aarav")` for `C02` returns both `ST003` and `ST011`; passing an ambiguous name where an exact `student_id` is expected returns `needs_clarification`.
- **`reschedule_session` guards:** Enforces active student status, `scheduled` future status (blocks `S006`/`S009`), timezone-aware ISO-8601 `new_datetime`, `>= 12h` notice from `meta.json["now"]` on both original and new times (blocks `S007`), winter break blackout (`2026-12-30` to `2027-01-03`), max 3 reschedules per student per month, and no overlap with the student's or mentor's other scheduled sessions.
