"""Load the weekly class timetable from YAML and filter it by day.

Class times in the YAML are local wall-clock times (Asia/Phnom_Penh), because
a weekly class repeats at the same local time. The current moment is taken in
UTC and converted to local time to pick the day.
"""

from dataclasses import dataclass
from datetime import datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


@dataclass(frozen=True)
class ClassSession:
    course: str
    title: str
    weekday: int  # 0 = Monday, as in datetime.weekday()
    start: time
    end: time
    room: str


def _parse_time(value) -> time:
    # YAML reads an unquoted 09:00 as an integer (sexagesimal); require a string.
    if not isinstance(value, str):
        raise ValueError(f"Time must be a quoted string like \"09:00\", got {value!r}.")
    return time.fromisoformat(value)


def parse_timetable(data) -> list[ClassSession]:
    if not isinstance(data, dict) or not isinstance(data.get("classes"), list):
        raise ValueError("Timetable must have a 'classes' list.")

    sessions = []
    for entry in data["classes"]:
        start, end = _parse_time(entry["start"]), _parse_time(entry["end"])
        if end <= start:
            raise ValueError(f"{entry['course']}: end time must be after start time.")
        for day in entry["days"]:
            if day not in DAYS:
                raise ValueError(f"{entry['course']}: unknown day {day!r}; use {DAYS}.")
            sessions.append(
                ClassSession(
                    course=entry["course"],
                    title=entry.get("title", ""),
                    weekday=DAYS.index(day),
                    start=start,
                    end=end,
                    room=entry.get("room", ""),
                )
            )
    return sorted(sessions, key=lambda s: (s.weekday, s.start))


def load_timetable(path: Path) -> list[ClassSession]:
    with open(path, encoding="utf-8") as file:
        return parse_timetable(yaml.safe_load(file))


def classes_on(sessions: list[ClassSession], weekday: int) -> list[ClassSession]:
    return [s for s in sessions if s.weekday == weekday]


def classes_today(
    sessions: list[ClassSession], now_utc: datetime, tz: ZoneInfo
) -> list[ClassSession]:
    return classes_on(sessions, now_utc.astimezone(tz).weekday())


def classes_by_day(sessions: list[ClassSession]) -> dict[int, list[ClassSession]]:
    return {day: classes_on(sessions, day) for day in range(7) if classes_on(sessions, day)}


def format_session(session: ClassSession) -> str:
    times = f"{session.start:%H:%M}-{session.end:%H:%M}"
    room = f" ({session.room})" if session.room else ""
    return f"{times}  {session.course} {session.title}{room}"
