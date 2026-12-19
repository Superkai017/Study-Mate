"""Async handlers: one per bot command, free-text chat, and scheduled jobs."""

import asyncio
import logging
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError

from telegram import Update
from telegram.constants import ChatAction
from telegram.ext import ContextTypes

from . import canvas, storage
from .config import DB_PATH, TIMETABLE_PATH, Config
from .timetable import DAYS, classes_by_day, classes_today, format_session, load_timetable

TELEGRAM_LIMIT = 4000  # Telegram rejects messages over 4096 characters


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


def _help_text() -> str:
    lines = ["Hi! I track your classes and Canvas deadlines.", "Ask me anything in plain text, or use:", ""]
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
    lines = [header] + [format_session(s) for s in sessions]
    await update.message.reply_text("\n".join(lines))


async def week(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    grouped = classes_by_day(load_timetable(TIMETABLE_PATH))
    if not grouped:
        await update.message.reply_text("No classes in the timetable.")
        return

    lines = ["This week"]
    for day, sessions in grouped.items():
        lines.append(f"\n{DAYS[day]}")
        lines += [f"  {format_session(s)}" for s in sessions]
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


async def announcements(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    config = _config(context)
    tz = config.timezone
    items = await _fetch_canvas(
        update, config, lambda url, token: canvas.get_announcements(url, token, days_back=7)
    )
    if items is None:
        return
    if not items:
        await update.message.reply_text("No announcements in the last 7 days.")
        return
    lines = ["Announcements, last 7 days"]
    for a in items[:10]:
        lines.append(f"{a.posted_at.astimezone(tz):%a %d %b}  {a.course}: {a.title}")
    await update.message.reply_text("\n".join(lines))


async def chat(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Send a plain-text message to the AI agent."""
    agent = context.bot_data.get("agent")
    if agent is None:
        await update.message.reply_text(
            "AI is not set up: add GROQ_API_KEY and GROQ_MODEL to .env. Commands still work."
        )
        return
    await update.message.chat.send_action(ChatAction.TYPING)
    history = context.chat_data.setdefault("history", [])
    reply = await asyncio.to_thread(agent.answer, update.message.text, history)
    await update.message.reply_text(reply[:TELEGRAM_LIMIT])


def _format_announcement(a: canvas.Announcement, tz) -> str:
    text = f"New announcement\n{a.course}: {a.title}\n{a.posted_at.astimezone(tz):%a %d %b %H:%M}"
    if a.message:
        text += f"\n\n{a.message}"
    return text[:TELEGRAM_LIMIT]


async def check_announcements(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Job: send Canvas announcements that were not sent before."""
    config = _config(context)
    if not config.canvas_token:
        return
    try:
        items = await asyncio.to_thread(
            canvas.get_announcements, config.canvas_base_url, config.canvas_token
        )
    except (HTTPError, URLError, ValueError) as error:
        log.warning("Announcement check failed: %s", type(error).__name__)
        return

    now = datetime.now(timezone.utc)
    unseen = storage.unseen_announcement_ids(DB_PATH, [a.id for a in items])
    if not storage.announcements_initialized(DB_PATH):
        # First run: remember what exists now, send nothing.
        storage.mark_announcements_seen(DB_PATH, list(unseen), now)
        storage.mark_announcements_initialized(DB_PATH, now)
        return

    for a in sorted((a for a in items if a.id in unseen), key=lambda a: a.posted_at):
        await context.bot.send_message(
            chat_id=config.allowed_user_id, text=_format_announcement(a, config.timezone)
        )
        storage.mark_announcements_seen(DB_PATH, [a.id], now)


async def reminders(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    tz = _config(context).timezone
    pending = storage.pending_reminders(DB_PATH)
    if not pending:
        await update.message.reply_text("No reminders set. Ask me in plain text to set one.")
        return
    lines = ["Reminders"] + [
        f"{r.remind_at.astimezone(tz):%a %d %b %H:%M}  {r.text}" for r in pending
    ]
    await update.message.reply_text("\n".join(lines))


async def send_due_reminders(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Job: send reminders whose time has come. Does not use the AI."""
    config = _config(context)
    for reminder in storage.due_reminders(DB_PATH, datetime.now(timezone.utc)):
        await context.bot.send_message(
            chat_id=config.allowed_user_id, text=f"Reminder: {reminder.text}"[:TELEGRAM_LIMIT]
        )
        storage.mark_reminder_sent(DB_PATH, reminder.id)


# Single source for handler registration, set_my_commands and the /help text.
COMMANDS = [
    ("start", "Greeting and command list", start),
    ("today", "Today's classes", today),
    ("week", "This week's classes by day", week),
    ("due", "Upcoming assignments", due),
    ("grades", "Latest grades", grades),
    ("announcements", "Canvas announcements, last 7 days", announcements),
    ("reminders", "Reminders not sent yet", reminders),
    ("help", "Command list", help_command),
]
