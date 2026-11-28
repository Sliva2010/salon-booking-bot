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
from salon_bot.handlers import admin_router, client_router

log = logging.getLogger(__name__)


def build_dispatcher(service: BookingService, catalog: Catalog, admin_ids: list[int]) -> Dispatcher:
    dp = Dispatcher(service=service, catalog=catalog, admin_ids=admin_ids)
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
