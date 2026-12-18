from datetime import datetime, time, timezone
from zoneinfo import ZoneInfo

import pytest

from telegram_bot.config import TIMETABLE_PATH
from telegram_bot.timetable import classes_by_day, classes_today, load_timetable, parse_timetable

PHNOM_PENH = ZoneInfo("Asia/Phnom_Penh")

SAMPLE = {
    "classes": [
        {"course": "LATE 1", "days": ["Mon"], "start": "13:00", "end": "14:00"},
        {"course": "EARLY 1", "title": "Morning", "days": ["Mon", "Wed"],
         "start": "08:00", "end": "09:30", "room": "A1"},
        {"course": "SUN 1", "days": ["Sun"], "start": "10:00", "end": "11:00"},
    ]
}


def test_parse_expands_days_and_sorts_by_day_then_time():
    sessions = parse_timetable(SAMPLE)

    assert [(s.course, s.weekday) for s in sessions] == [
        ("EARLY 1", 0), ("LATE 1", 0), ("EARLY 1", 2), ("SUN 1", 6),
    ]
    first = sessions[0]
    assert (first.start, first.end, first.room, first.title) == (time(8), time(9, 30), "A1", "Morning")


def test_parse_rejects_unknown_day():
    bad = {"classes": [{"course": "X", "days": ["Monday"], "start": "08:00", "end": "09:00"}]}
    with pytest.raises(ValueError, match="unknown day"):
        parse_timetable(bad)


def test_parse_rejects_unquoted_time():
    # YAML turns an unquoted 08:00 into the integer 480.
    bad = {"classes": [{"course": "X", "days": ["Mon"], "start": 480, "end": "09:00"}]}
    with pytest.raises(ValueError, match="quoted string"):
        parse_timetable(bad)


def test_parse_rejects_end_before_start():
    bad = {"classes": [{"course": "X", "days": ["Mon"], "start": "10:00", "end": "09:00"}]}
    with pytest.raises(ValueError, match="end time"):
        parse_timetable(bad)


def test_parse_rejects_missing_classes_list():
    with pytest.raises(ValueError, match="classes"):
        parse_timetable({})


def test_today_uses_phnom_penh_date_not_utc():
    sessions = parse_timetable(SAMPLE)
    # Sunday 20:00 UTC is Monday 03:00 in Phnom Penh (UTC+7).
    now_utc = datetime(2026, 12, 20, 20, 0, tzinfo=timezone.utc)

    assert [s.course for s in classes_today(sessions, now_utc, PHNOM_PENH)] == ["EARLY 1", "LATE 1"]


def test_today_returns_empty_list_on_day_without_classes():
    sessions = parse_timetable(SAMPLE)
    tuesday_utc = datetime(2026, 12, 22, 5, 0, tzinfo=timezone.utc)

    assert classes_today(sessions, tuesday_utc, PHNOM_PENH) == []


def test_classes_by_day_skips_empty_days():
    assert list(classes_by_day(parse_timetable(SAMPLE))) == [0, 2, 6]


def test_repo_timetable_file_loads():
    assert load_timetable(TIMETABLE_PATH)
