"""One async handler per bot command."""

from datetime import datetime, timedelta, timezone

from telegram import Update
from telegram.ext import ContextTypes

from . import canvas
from .config import TIMETABLE_PATH, Config
from .timetable import DAYS, ClassSession, classes_by_day, classes_today, load_timetable


def _config(context: ContextTypes.DEFAULT_TYPE) -> Config:
    return context.bot_data["config"]


def _format_class(session: ClassSession) -> str:
    times = f"{session.start:%H:%M}-{session.end:%H:%M}"
    room = f" ({session.room})" if session.room else ""
    return f"{times}  {session.course} {session.title}{room}"


def _help_text() -> str:
    lines = ["Hi! I track your classes and Canvas deadlines.", ""]
    lines += [f"/{name} - {description}" for name, description, _ in COMMANDS]
    return "\n".join(lines)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(_help_text())


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(_help_text())


async def today(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    tz = _config(context).timezone
    now = datetime.now(timezone.utc)
    sessions = classes_today(load_timetable(TIMETABLE_PATH), now, tz)

    header = f"Today, {now.astimezone(tz):%A %d %b}"
    if not sessions:
        await update.message.reply_text(f"{header}: no classes.")
        return
    lines = [header] + [_format_class(s) for s in sessions]
    await update.message.reply_text("\n".join(lines))


async def week(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    grouped = classes_by_day(load_timetable(TIMETABLE_PATH))
    if not grouped:
        await update.message.reply_text("No classes in the timetable.")
        return

    lines = ["This week"]
    for day, sessions in grouped.items():
        lines.append(f"\n{DAYS[day]}")
        lines += [f"  {_format_class(s)}" for s in sessions]
    await update.message.reply_text("\n".join(lines))


async def due(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    tz = _config(context).timezone
    now = datetime.now(timezone.utc)
    assignments = sorted(
        (a for a in canvas.get_upcoming_assignments() if a.due_at >= now),
        key=lambda a: a.due_at,
    )
    if not assignments:
        await update.message.reply_text("Nothing due. Nice.")
        return

    lines = ["Upcoming deadlines"]
    for a in assignments:
        lines.append(f"{a.due_at.astimezone(tz):%a %d %b %H:%M}  {a.course}: {a.title}")
    await update.message.reply_text("\n".join(lines))


async def grades(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    tz = _config(context).timezone
    latest = sorted(canvas.get_grades(), key=lambda g: g.graded_at, reverse=True)
    if not latest:
        await update.message.reply_text("No grades yet.")
        return

    lines = ["Latest grades"]
    for g in latest:
        lines.append(
            f"{g.graded_at.astimezone(tz):%d %b}  {g.course} {g.title}: "
            f"{g.score:g}/{g.points_possible:g}"
        )
    await update.message.reply_text("\n".join(lines))


# Single source for handler registration, set_my_commands and the /help text.
COMMANDS = [
    ("start", "Greeting and command list", start),
    ("today", "Today's classes", today),
    ("week", "This week's classes by day", week),
    ("due", "Upcoming assignments", due),
    ("grades", "Latest grades", grades),
    ("help", "Command list", help_command),
]
