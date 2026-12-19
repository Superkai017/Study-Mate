"""Tests for the agent tools, storage and the announcement job. No network."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from zoneinfo import ZoneInfo

import pytest

from telegram_bot import canvas, handlers, storage
from telegram_bot.agent.tools import NO_CANVAS, make_tools
from telegram_bot.config import Config

TZ = ZoneInfo("Asia/Phnom_Penh")
NOW = datetime.now(timezone.utc).replace(microsecond=0)

TIMETABLE = """
classes:
  - course: CSC 101
    title: Fundamentals
    days: [Mon, Thu]
    start: "08:30"
    end: "10:00"
    room: D17
"""


def make_config(token="tok"):
    return Config(
        telegram_bot_token="tg",
        allowed_user_id=1,
        canvas_base_url="https://canvas.test",
        canvas_token=token,
        timezone=TZ,
    )


@pytest.fixture
def tools(tmp_path):
    path = tmp_path / "timetable.yaml"
    path.write_text(TIMETABLE, encoding="utf-8")
    return {t.name: t for t in make_tools(make_config(), timetable_path=path)}


def test_schedule_for_named_day_and_week(tools):
    assert tools["get_schedule"].invoke({"day": "Monday"}) == "Mon\n08:30-10:00  CSC 101 Fundamentals (D17)"
    assert tools["get_schedule"].invoke({"day": "Tue"}) == "No classes on Tue."
    week = tools["get_schedule"].invoke({"day": "week"})
    assert week.splitlines()[0] == "Mon" and "Thu" in week


def test_schedule_rejects_unknown_day(tools):
    assert "Unknown day" in tools["get_schedule"].invoke({"day": "someday"})


def test_deadlines_filters_window_and_sorts(tools, monkeypatch):
    monkeypatch.setattr(canvas, "get_upcoming_assignments", lambda url, tok: [
        canvas.Assignment("CSC 101", "Late", NOW + timedelta(days=3)),
        canvas.Assignment("CSC 101", "Soon", NOW + timedelta(days=1)),
        canvas.Assignment("CSC 101", "Far", NOW + timedelta(days=30)),
    ])
    lines = tools["get_deadlines"].invoke({"days_ahead": 7}).splitlines()
    assert [line.split(": ")[1] for line in lines] == ["Soon", "Late"]


def test_canvas_tools_without_token(tmp_path):
    tools = {t.name: t for t in make_tools(make_config(token=""))}
    assert tools["get_deadlines"].invoke({}) == NO_CANVAS
    assert tools["get_announcements"].invoke({}) == NO_CANVAS


def test_announcements_filter_by_course(tools, monkeypatch):
    monkeypatch.setattr(canvas, "get_announcements", lambda url, tok, days: [
        canvas.Announcement("1", "CSC 101", "Quiz moved", "Now Friday.", NOW),
        canvas.Announcement("2", "MATH 201", "No class", "", NOW),
    ])
    text = tools["get_announcements"].invoke({"course": "csc"})
    assert "Quiz moved" in text and "Now Friday." in text
    assert "MATH" not in text


def test_storage_tracks_seen_announcements(tmp_path):
    db = tmp_path / "test.db"
    storage.init_db(db)
    assert not storage.announcements_initialized(db)
    storage.mark_announcements_seen(db, ["1", "2"], NOW)
    storage.mark_announcements_seen(db, ["1"], NOW)  # duplicate is ignored
    assert storage.unseen_announcement_ids(db, ["1", "2", "3"]) == {"3"}
    storage.mark_announcements_initialized(db, NOW)
    assert storage.announcements_initialized(db)


@pytest.mark.asyncio
async def test_announcement_job_is_silent_first_then_sends_new(tmp_path, monkeypatch):
    db = tmp_path / "test.db"
    storage.init_db(db)
    monkeypatch.setattr(handlers, "DB_PATH", db)
    items = [canvas.Announcement("1", "CSC 101", "Old", "", NOW - timedelta(days=2))]
    monkeypatch.setattr(canvas, "get_announcements", lambda url, tok: list(items))
    bot = SimpleNamespace(send_message=AsyncMock())
    context = SimpleNamespace(bot_data={"config": make_config()}, bot=bot)

    await handlers.check_announcements(context)
    bot.send_message.assert_not_called()

    items.append(canvas.Announcement("2", "CSC 101", "Quiz moved", "Now Friday.", NOW))
    await handlers.check_announcements(context)
    await handlers.check_announcements(context)  # nothing new the second time
    bot.send_message.assert_called_once()
    text = bot.send_message.call_args.kwargs["text"]
    assert "Quiz moved" in text and "Now Friday." in text


def test_grades_tool_shows_totals_points_and_hidden(tools, monkeypatch):
    monkeypatch.setattr(canvas, "get_course_totals", lambda url, tok, all_terms: [
        canvas.CourseTotal("CSC 101", "Fall 2026", 91.7857, "A-"),
        canvas.CourseTotal("MATH 201", "Fall 2026", None, None),
    ])
    monkeypatch.setattr(canvas, "get_grades", lambda url, tok: [
        canvas.Grade("CSC 101", "Lab 1", 90, 100, NOW - timedelta(days=2)),
        canvas.Grade("CSC 101", "Quiz", 167, 180, NOW),
        canvas.Grade("CSC 101", "Attendance", 98, 0, NOW),  # not counted in points
    ])
    text = tools["get_grades"].invoke({})
    assert "CSC 101: 91.79% (A-), 257 / 280 points graded" in text
    assert "MATH 201: hidden by instructor" in text
    assert text.index("Quiz") < text.index("Lab 1")
    assert "MATH" not in tools["get_grades"].invoke({"course": "csc"})


DOCS = {
    "01-calendar.md": """---
title: Academic Calendar Spring 2027
---

# Academic Calendar: Spring 2027

| 2027-01-05 | Tue | Deadline for tuition payment |
| 2027-01-11 | Mon | First day of classes |
""",
    "02-record.md": """---
title: Academic record
---

# Academic record

## Summary: GPA, academic standing, credits

- Cumulative GPA: 3.47

## Fall 2026 grades (term GPA 3.67)

| COSC 221 | Computer Science B | A |
""",
}


@pytest.fixture
def doc_tools(tmp_path):
    docs = tmp_path / "docs"
    docs.mkdir()
    for name, text in DOCS.items():
        (docs / name).write_text(text, encoding="utf-8")
    db = tmp_path / "test.db"
    storage.init_db(db)
    tools = make_tools(make_config(), db_path=db, docs_dir=docs)
    return {t.name: t for t in tools}, db


def test_search_finds_tuition_deadline_and_gpa(doc_tools):
    tools, _ = doc_tools
    text = tools["search_school_docs"].invoke({"query": "tuition payment deadline"})
    assert text.startswith("[Academic Calendar Spring 2027 > Academic Calendar: Spring 2027]")
    assert "2027-01-05" in text

    text = tools["search_school_docs"].invoke({"query": "cumulative GPA"})
    assert text.startswith("[Academic record > Summary: GPA, academic standing, credits]")
    assert "3.47" in text


def test_search_reports_nothing_found(doc_tools):
    tools, _ = doc_tools
    assert "Nothing found" in tools["search_school_docs"].invoke({"query": "parking"})


def test_search_matches_word_forms(doc_tools):
    tools, _ = doc_tools
    assert "2027-01-05" in tools["search_school_docs"].invoke({"query": "payments"})


def test_add_and_list_reminders_in_local_time(doc_tools):
    tools, db = doc_tools
    when = (NOW.astimezone(TZ) + timedelta(days=2)).replace(hour=9, minute=0, second=0)
    reply = tools["add_reminder"].invoke({"text": "Pay tuition", "when": f"{when:%Y-%m-%d %H:%M}"})
    assert reply.startswith("Reminder set for") and "09:00" in reply

    [saved] = storage.pending_reminders(db)
    assert saved.remind_at == when.astimezone(timezone.utc)  # stored in UTC
    assert "09:00  Pay tuition" in tools["list_reminders"].invoke({})


def test_add_reminder_rejects_past_and_bad_time(doc_tools):
    tools, db = doc_tools
    assert "past" in tools["add_reminder"].invoke({"text": "x", "when": "2020-01-01 09:00"})
    assert "Could not read" in tools["add_reminder"].invoke({"text": "x", "when": "next friday"})
    assert storage.pending_reminders(db) == []


@pytest.mark.asyncio
async def test_reminder_job_sends_due_once(tmp_path, monkeypatch):
    db = tmp_path / "test.db"
    storage.init_db(db)
    monkeypatch.setattr(handlers, "DB_PATH", db)
    storage.add_reminder(db, "Pay tuition", NOW - timedelta(minutes=1))
    storage.add_reminder(db, "Later", NOW + timedelta(days=1))
    bot = SimpleNamespace(send_message=AsyncMock())
    context = SimpleNamespace(bot_data={"config": make_config()}, bot=bot)

    await handlers.send_due_reminders(context)
    await handlers.send_due_reminders(context)

    bot.send_message.assert_called_once()
    assert bot.send_message.call_args.kwargs["text"] == "Reminder: Pay tuition"
    assert [r.text for r in storage.pending_reminders(db)] == ["Later"]
