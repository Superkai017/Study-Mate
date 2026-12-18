"""Canvas data for the bot. Stubs with sample data for now.

All datetimes are timezone-aware UTC.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone


@dataclass(frozen=True)
class Assignment:
    course: str
    title: str
    due_at: datetime


@dataclass(frozen=True)
class Grade:
    course: str
    title: str
    score: float
    points_possible: float
    graded_at: datetime


def get_upcoming_assignments() -> list[Assignment]:
    now = datetime.now(timezone.utc)
    return [
        Assignment("COSC 331", "Lab 4: Process scheduling", now + timedelta(days=3, hours=4)),
        Assignment("ITM 201", "Java exercise set 6", now + timedelta(days=1, hours=2)),
        Assignment("INF 604", "Project proposal", now + timedelta(days=6)),
    ]


def get_grades() -> list[Grade]:
    now = datetime.now(timezone.utc)
    return [
        Grade("COSC 221", "Quiz 3", 18, 20, now - timedelta(days=1)),
        Grade("INS 407", "Homework 2", 42, 50, now - timedelta(days=4)),
    ]
