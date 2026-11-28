"""Сборка диспетчера и фоновой рассылки напоминаний."""

from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.exceptions import TelegramAPIError

from salon_bot import keyboards as kb
from salon_bot import texts
from salon_bot.booking import BookingService
from salon_bot.catalog import Catalog
from salon_bot.handlers import Deps, admin_router, client_router

log = logging.getLogger(__name__)


def build_dispatcher(
    service: BookingService, catalog: Catalog, admin_ids: list[int], webapp_url: str = ""
) -> Dispatcher:
    dp = Dispatcher()

    @dp.update.outer_middleware()
    async def inject(handler, event, data):  # type: ignore[no-untyped-def]
        data["deps"] = Deps(service, catalog, data["bot"], admin_ids, webapp_url)
        return await handler(event, data)

    dp.include_routers(admin_router(admin_ids), client_router())
    return dp


async def send_reminders(bot: Bot, service: BookingService, catalog: Catalog) -> int:
    sent = 0
    for reminder in await service.due_reminders():
        b = reminder.booking
        try:
            await bot.send_message(
                b.client.tg_id, texts.reminder(b, reminder.kind, catalog), reply_markup=kb.reminder(b, reminder.kind)
            )
            sent += 1
        except TelegramAPIError as error:
            log.warning("Напоминание по записи #%s не доставлено: %s", b.id, error)
    return sent


async def reminder_loop(bot: Bot, service: BookingService, catalog: Catalog, interval: float = 60) -> None:
    while True:
        try:
            await send_reminders(bot, service, catalog)
        except Exception:  # цикл не должен умирать из-за разового сбоя БД или сети
            log.exception("Ошибка рассылки напоминаний")
        await asyncio.sleep(interval)
