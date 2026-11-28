"""Запуск: python -m salon_bot"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand

from salon_bot.app import build_dispatcher, reminder_loop
from salon_bot.booking import BookingService
from salon_bot.catalog import load_catalog
from salon_bot.config import Settings
from salon_bot.db import init_db, make_engine


async def main() -> None:
    settings = Settings()  # type: ignore[call-arg]
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    catalog = load_catalog(settings.salon_file)
    tz = catalog.salon.timezone
    engine = make_engine(settings.database_url)
    sessions = await init_db(engine)
    service = BookingService(sessions, catalog, clock=lambda: datetime.now(tz).replace(tzinfo=None))

    bot = Bot(settings.bot_token.get_secret_value(), default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = build_dispatcher(service, catalog, settings.admin_ids, settings.webapp_url)
    await bot.set_my_commands([
        BotCommand(command="start", description="Записаться и мои записи"),
        BotCommand(command="cancel", description="Начать заново"),
    ])  # fmt: skip

    reminders = asyncio.create_task(reminder_loop(bot, service, catalog))
    try:
        await dp.start_polling(bot, tasks_shutdown_timeout=10)
    finally:
        reminders.cancel()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
