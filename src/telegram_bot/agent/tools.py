"""Tools the AI can call. Each returns plain text for the model to read.

Tools are blocking (Canvas uses urllib). The agent runs in a worker thread.
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path

from langchain_core.tools import tool

from .. import canvas
from ..config import TIMETABLE_PATH, Config
from ..timetable import DAYS, classes_by_day, classes_on, format_session, load_timetable

NO_CANVAS = "Canvas is not set up (no API token)."


def make_tools(config: Config, timetable_path: Path = TIMETABLE_PATH) -> list:
    tz = config.timezone

    @tool(parse_docstring=True)
    def get_schedule(day: str = "today") -> str:
        """Get the student's classes from the weekly timetable.

        Args:
            day: "today", "tomorrow", "week", or a weekday: Mon, Tue, Wed, Thu, Fri, Sat, Sun.
        """
        sessions = load_timetable(timetable_path)
        key = day.strip().lower()
        if key == "week":
            lines = []
            for weekday, day_sessions in classes_by_day(sessions).items():
                lines.append(DAYS[weekday])
                lines += [f"  {format_session(s)}" for s in day_sessions]
            return "\n".join(lines) or "No classes in the timetable."

        today = datetime.now(timezone.utc).astimezone(tz)
        if key == "today":
            weekday = today.weekday()
        elif key == "tomorrow":
            weekday = (today + timedelta(days=1)).weekday()
        else:
            names = [d.lower() for d in DAYS]
            if key[:3] not in names:
                return f"Unknown day {day!r}. Use today, tomorrow, week or Mon..Sun."
            weekday = names.index(key[:3])

        day_sessions = classes_on(sessions, weekday)
        if not day_sessions:
            return f"No classes on {DAYS[weekday]}."
        return "\n".join([DAYS[weekday]] + [format_session(s) for s in day_sessions])

    @tool(parse_docstring=True)
    def get_deadlines(days_ahead: int = 7) -> str:
        """Get unsubmitted Canvas assignments due in the next days.

        Args:
            days_ahead: How many days ahead to look, from now.
        """
        if not config.canvas_token:
            return NO_CANVAS
        now = datetime.now(timezone.utc)
        until = now + timedelta(days=days_ahead)
        items = sorted(
            (
                a
                for a in canvas.get_upcoming_assignments(config.canvas_base_url, config.canvas_token)
                if now <= a.due_at <= until
            ),
            key=lambda a: a.due_at,
        )
        if not items:
            return f"Nothing due in the next {days_ahead} days."
        return "\n".join(
            f"{a.due_at.astimezone(tz):%a %d %b %H:%M}  {a.course}: {a.title}" for a in items
        )

    @tool(parse_docstring=True)
    def get_announcements(days_back: int = 7, course: str = "") -> str:
        """Get recent Canvas course announcements, newest first.

        Args:
            days_back: How many days back to look.
            course: Optional part of a course code or name to filter by; empty for all courses.
        """
        if not config.canvas_token:
            return NO_CANVAS
        items = canvas.get_announcements(config.canvas_base_url, config.canvas_token, days_back)
        if course:
            items = [a for a in items if course.lower() in a.course.lower()]
        if not items:
            return f"No announcements in the last {days_back} days."
        return "\n\n".join(
            f"{a.posted_at.astimezone(tz):%a %d %b %H:%M}  {a.course}: {a.title}\n{a.message[:600]}"
            for a in items[:10]
        )

    @tool(parse_docstring=True)
    def get_grades(course: str = "", all_terms: bool = False) -> str:
        """Get overall course grades (course total percent) and the latest graded assignments.

        Args:
            course: Optional part of a course code or name to filter by; empty for all courses.
            all_terms: True to list totals for every past term too, not only the current term.
        """
        if not config.canvas_token:
            return NO_CANVAS
        base, token = config.canvas_base_url, config.canvas_token
        totals = canvas.get_course_totals(base, token, all_terms=all_terms)
        graded = canvas.get_grades(base, token)  # current term only
        if course:
            totals = [t for t in totals if course.lower() in t.course.lower()]
            graded = [g for g in graded if course.lower() in g.course.lower()]
        if not totals and not graded:
            return "No grades found."

        # 0-point items (such as attendance) would inflate the earned points.
        counted = [g for g in graded if g.points_possible > 0]
        lines = ["Course totals (Canvas current score):"]
        last_term = None
        for t in totals:
            earned = sum(g.score for g in counted if g.course == t.course)
            possible = sum(g.points_possible for g in counted if g.course == t.course)
            score = f"{t.score:.2f}%" if t.score is not None else "hidden by instructor"
            letter = f" ({t.grade})" if t.grade else ""
            points = f", {earned:g} / {possible:g} points graded" if possible else ""
            if t.term != last_term:
                lines.append(t.term or "Term unknown")
                last_term = t.term
            lines.append(f"- {t.course}: {score}{letter}{points}")

        if graded:
            lines.append("Latest graded assignments (current term):")
        for g in sorted(graded, key=lambda g: g.graded_at, reverse=True)[:8]:
            lines.append(
                f"- {g.graded_at.astimezone(tz):%d %b}  {g.course} {g.title}: "
                f"{g.score:g}/{g.points_possible:g}"
            )
        return "\n".join(lines)

    return [get_schedule, get_deadlines, get_announcements, get_grades]
