# CLAUDE.md

Guidance for Claude Code in this repo. User-facing overview and setup: README.md.

## Project

rean-mate (repo folder: Study-Mate): a personal Telegram bot for one AUPP
student. It knows the timetable and Canvas deadlines, sends reminders, and
answers quick questions. Scope is small on purpose: about three weekends of
work, one process on a laptop.

Build order (do not jump ahead unless asked):
1. Bot and timetable: `/today`, `/week` from `timetable.yaml`.
2. Canvas calendar feed and reminders: `/due`, 1-day and 2-hour reminders, 7:00 summary.
3. AI with tools: `get_schedule`, `get_deadlines`, `add_reminder`.

Out of v1 scope (only when the user asks): handbook RAG, Canvas API
submission status, SIS automation, splitting into many modules, web UI.

## Current state

- `canvas.py`: standalone Canvas REST API script (token in `.env`). Lists
  courses, graded assignments, one assignment. AUPP allows student API tokens
  (verified: the script works with a real token).
- `src/telegram_bot/`: bot with `/today`, `/week`, `/due`, `/grades`,
  `/announcements`; plain-text messages go to the AI agent.
- `src/telegram_bot/agent/`: `llm.py` (the only provider swap point),
  `prompts.py`, `tools.py` (`get_schedule`, `get_deadlines`,
  `get_announcements`, `get_grades`, `search_school_docs`, `add_reminder`,
  `list_reminders`), `knowledge.py` (heading split + keyword search over
  `data/*.md`), `agent.py` (tool loop, never raises).
- Reminder job runs every minute and needs no AI. `/reminders` lists pending.
- `data/02-academic-record.md` and `data/degree-audit.md` hold personal
  grades: gitignored, keep it that way.
- Between terms Canvas has no `active` courses; `canvas._current_courses`
  falls back to the latest term.
- Next tool: `get_assignment_details` (homework help).
- Tests in `tests/` with fake model and fake Canvas.
- AI: open-weight models only, zero budget. No paid APIs (no Claude/OpenAI).
  Primary: Groq free tier through `langchain-groq` (`ChatGroq`), key in
  `GROQ_API_KEY`, model name in `GROQ_MODEL` in `.env`. The model must support
  tool calling. Groq's model list changes: check https://console.groq.com/docs/models,
  do not hardcode a model name from memory.
- Keep the AI behind one small function so the provider can change (fallbacks:
  NVIDIA endpoints via `langchain-nvidia-ai-endpoints`, or a local model).
- Free tiers have rate limits. On a rate-limit or AI error, reply with a short
  message; commands and reminders must keep working without the AI.

## Design rules

- Reply only to the configured Telegram user ID. Ignore every other user silently.
- Reminders run on `python-telegram-bot` `JobQueue`. They must work when the
  AI call fails or the AI key is missing.
- Store all times in UTC. Convert to `Asia/Phnom_Penh` only for display and
  for parsing user input. `tzdata` is a dependency because Windows has no
  system tz database.
- Storage: one SQLite file (`data/rean_mate.db`), three tables:
  `deadlines(uid, course, title, due_at, done)`, `reminders(text, remind_at, sent)`
  and `seen_announcements(id, seen_at)` (added 2026-12-19 for announcement push).
  Use the iCal event UID as the deadline key, so feed refreshes update and do not duplicate.
- Deadlines come from the Canvas calendar feed (iCal), fetched every few
  hours. Do not replace this with the Canvas API unless asked.
- Prefer the standard library and the packages in `requirements.txt`. Ask
  before adding a dependency.

## Secrets and privacy

- Secrets live only in `.env` (gitignored): Canvas token, Telegram bot
  token, Telegram user ID, Canvas calendar feed URL, AI API key. Never print,
  log, commit or put them in test fixtures.
- The Canvas calendar feed URL works without a password. Treat it as a secret.
- When following Canvas pagination links, never send the token to another host
  (`canvas.py` `_get_paginated` checks this; keep that check).
- AUPP SIS: dropped (2026-12-18). The user decided to use Canvas only. Do not
  build SIS scraping, cookie-based fetches or SIS MCP tools. The timetable is
  edited by hand in `data/timetable.yaml`.

## Environment

- Windows 11, PowerShell. Python 3.13 venv in `Ai enginner venv/` (spaces in
  the name: always quote the path). Interpreter:
  `"Ai enginner venv/Scripts/python.exe"`.
- The default `python` on PATH is 3.10.0rc2. Do not use it for this project.
- GPU: RTX 4050 Laptop, 6 GB VRAM. PyTorch uses the CUDA build (`cu132`),
  installed separately from `requirements.txt` (see README).
- Tests: `pytest`, `pytest-asyncio`, `respx` for mocking `httpx`. Do not call
  real Canvas, Telegram or AI APIs in tests.

## Conventions

- Commits: Conventional Commits (`feat`, `fix`, `test`, `docs`, ...).
- Keep code simple and readable over clever.
