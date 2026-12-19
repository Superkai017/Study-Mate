"""Entry point: python -m telegram_bot.bot"""

import logging

from telegram import BotCommand, Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters

from . import storage
from .agent.agent import Agent
from .agent.llm import get_chat_model
from .agent.tools import make_tools
from .config import DB_PATH, load_config
from .handlers import COMMANDS, chat, check_announcements, send_due_reminders

ANNOUNCEMENT_CHECK_SECONDS = 3 * 60 * 60


async def set_commands(app: Application) -> None:
    await app.bot.set_my_commands(
        [BotCommand(name, description) for name, description, _ in COMMANDS]
    )


def main() -> None:
    logging.basicConfig(
        format="%(asctime)s %(levelname)s %(name)s: %(message)s", level=logging.INFO
    )
    # httpx logs every request URL at INFO, and Telegram URLs contain the bot token.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    # The reminder job runs every minute; do not log each run.
    logging.getLogger("apscheduler").setLevel(logging.WARNING)

    config = load_config()
    storage.init_db(DB_PATH)
    app = Application.builder().token(config.telegram_bot_token).post_init(set_commands).build()
    app.bot_data["config"] = config

    tools = make_tools(config)
    model = get_chat_model(config, tools)
    app.bot_data["agent"] = Agent(model, tools, config.timezone) if model else None
    if model is None:
        logging.getLogger(__name__).info("No AI key in .env; chat is off, commands work.")

    # Updates from any other user match no handler, so they are ignored.
    only_me = filters.User(user_id=config.allowed_user_id)
    for name, _, callback in COMMANDS:
        app.add_handler(CommandHandler(name, callback, filters=only_me))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND & only_me, chat))

    app.job_queue.run_repeating(
        check_announcements, interval=ANNOUNCEMENT_CHECK_SECONDS, first=60
    )
    app.job_queue.run_repeating(send_due_reminders, interval=60, first=5)

    logging.getLogger(__name__).info("Bot started; polling for updates.")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
