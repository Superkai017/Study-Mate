"""Entry point: python -m telegram_bot.bot"""

import logging

from telegram import BotCommand, Update
from telegram.ext import Application, CommandHandler, filters

from .config import load_config
from .handlers import COMMANDS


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

    config = load_config()
    app = Application.builder().token(config.telegram_bot_token).post_init(set_commands).build()
    app.bot_data["config"] = config

    # Updates from any other user match no handler, so they are ignored.
    only_me = filters.User(user_id=config.allowed_user_id)
    for name, _, callback in COMMANDS:
        app.add_handler(CommandHandler(name, callback, filters=only_me))

    logging.getLogger(__name__).info("Bot started; polling for updates.")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
