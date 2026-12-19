"""Tools the AI can call. Each returns plain text for the model to read.

Tools are blocking (Canvas uses urllib). The agent runs in a worker thread.
"""

from datetime import datetime, timedelta, timezone
from pathlib import Path

from langchain_core.tools import tool

from .. import canvas, storage
from ..config import DB_PATH, DOCS_DIR, TIMETABLE_PATH, Config
from . import knowledge
from ..timetable import DAYS, classes_by_day, classes_on, format_session, load_timetable

NO_CANVAS = "Canvas is not set up (no API token)."


def make_tools(
    config: Config,
    timetable_path: Path = TIMETABLE_PATH,
    db_path: Path = DB_PATH,
    docs_dir: Path = DOCS_DIR,
) -> list:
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

    @tool(parse_docstring=True)
    def search_school_docs(query: str) -> str:
        """Search the student's school documents: academic calendar (term dates, \
holidays, tuition payment deadline), official transcript (letter grades, term \
and cumulative GPA, academic standing, credits), degree audit (required and \
remaining courses), academic policies and the student handbook.

        Args:
            query: Keywords, for example "tuition deadline", "cumulative GPA" or "withdraw W grade".
        """
        # Read on every call so edits to data/*.md apply without a restart.
        found = knowledge.search(knowledge.load_sections(docs_dir), query)
        if not found:
            return "Nothing found in the school documents."
        return "\n\n".join(
            f"[{s.source} > {s.heading}]\n{s.text[:2500]}" for s in found
        )

    @tool(parse_docstring=True)
    def add_reminder(text: str, when: str) -> str:
        """Set a reminder; the bot sends the text at that time.

        Args:
            text: What to remind about.
            when: Local date and time as "YYYY-MM-DD HH:MM", for example "2027-01-04 09:00".
        """
        try:
            remind_at = datetime.fromisoformat(when.strip())
        except ValueError:
            return f"Could not read time {when!r}. Use YYYY-MM-DD HH:MM."
        if remind_at.tzinfo is None:
            remind_at = remind_at.replace(tzinfo=tz)
        if remind_at <= datetime.now(timezone.utc):
            return "That time is in the past. Pick a future time."
        storage.add_reminder(db_path, text, remind_at)
        return f"Reminder set for {remind_at.astimezone(tz):%a %d %b %Y %H:%M}: {text}"

    @tool
    def list_reminders() -> str:
        """List reminders that are not sent yet."""
        pending = storage.pending_reminders(db_path)
        if not pending:
            return "No reminders set."
        return "\n".join(f"{r.remind_at.astimezone(tz):%a %d %b %Y %H:%M}  {r.text}" for r in pending)

    return [
        get_schedule,
        get_deadlines,
        get_announcements,
        get_grades,
        search_school_docs,
        add_reminder,
        list_reminders,
    ]
