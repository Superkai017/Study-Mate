"""One async handler per bot command."""

import asyncio
import logging
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError

from telegram import Update
from telegram.ext import ContextTypes

from . import canvas
from .config import TIMETABLE_PATH, Config
from .timetable import DAYS, ClassSession, classes_by_day, classes_today, load_timetable


log = logging.getLogger(__name__)


def _config(context: ContextTypes.DEFAULT_TYPE) -> Config:
    return context.bot_data["config"]


async def _fetch_canvas(update: Update, config: Config, fetch):
    """Run a blocking Canvas call in a thread. Reply and return None on failure."""
    if not config.canvas_token:
        await update.message.reply_text("Canvas is not set up: add CANVAS_API_TOKEN to .env.")
        return None
    try:
        return await asyncio.to_thread(fetch, config.canvas_base_url, config.canvas_token)
    except HTTPError as error:
        log.warning("Canvas returned HTTP %s", error.code)
        message = (
            "Canvas rejected the token." if error.code in (401, 403)
            else f"Canvas returned HTTP {error.code}."
        )
    except URLError as error:
        log.warning("Could not reach Canvas: %s", error.reason)
        message = "Could not reach Canvas. Try again later."
    except ValueError:
        log.warning("Canvas returned an invalid response")
        message = "Canvas returned an invalid response."
    await update.message.reply_text(message)
    return None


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
    config = _config(context)
    tz = config.timezone
    upcoming = await _fetch_canvas(update, config, canvas.get_upcoming_assignments)
    if upcoming is None:
        return
    now = datetime.now(timezone.utc)
    assignments = sorted(
        (a for a in upcoming if a.due_at >= now),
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
    config = _config(context)
    tz = config.timezone
    all_grades = await _fetch_canvas(update, config, canvas.get_grades)
    if all_grades is None:
        return
    latest = sorted(all_grades, key=lambda g: g.graded_at, reverse=True)[:10]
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
