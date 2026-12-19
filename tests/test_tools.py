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
