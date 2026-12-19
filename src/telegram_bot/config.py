"""Load settings from the .env file at the repo root."""

import os
from dataclasses import dataclass, field
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[2]
TIMETABLE_PATH = REPO_ROOT / "data" / "timetable.yaml"
DB_PATH = REPO_ROOT / "data" / "rean_mate.db"
DOCS_DIR = REPO_ROOT / "data"  # school documents, *.md


@dataclass(frozen=True)
class Config:
    # repr=False keeps the secrets out of logs and tracebacks.
    telegram_bot_token: str = field(repr=False)
    allowed_user_id: int
    canvas_base_url: str
    canvas_token: str = field(repr=False)
    timezone: ZoneInfo
    # AI is optional: with no key, commands and reminders still work.
    groq_api_key: str = field(default="", repr=False)
    groq_model: str = ""
    nvidia_api_key: str = field(default="", repr=False)
    nvidia_model: str = ""


def load_config() -> Config:
    load_dotenv(REPO_ROOT / ".env")

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit("Set TELEGRAM_BOT_TOKEN in .env.")

    user_id = os.environ.get("ALLOWED_USER_ID", "").strip()
    if not user_id.isdigit():
        raise SystemExit("Set ALLOWED_USER_ID in .env to your numeric Telegram user ID.")

    return Config(
        telegram_bot_token=token,
        allowed_user_id=int(user_id),
        canvas_base_url=os.environ.get(
            "CANVAS_BASE_URL", "https://aupp.instructure.com"
        ).strip(),
        # CANVAS_API_TOKEN matches the root canvas.py script; CANVAS_TOKEN is the old name.
        canvas_token=(
            os.environ.get("CANVAS_API_TOKEN") or os.environ.get("CANVAS_TOKEN") or ""
        ).strip(),
        timezone=ZoneInfo(os.environ.get("TIMEZONE", "Asia/Phnom_Penh").strip()),
        groq_api_key=os.environ.get("GROQ_API_KEY", "").strip(),
        groq_model=os.environ.get("GROQ_MODEL", "").strip(),
        nvidia_api_key=os.environ.get("NVIDIA_API_KEY", "").strip(),
        nvidia_model=os.environ.get("NVIDIA_MODEL", "").strip(),
    )
