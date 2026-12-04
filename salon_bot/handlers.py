"""Обработчики Telegram. Роутеры создаются фабриками — по экземпляру на диспетчер."""

from __future__ import annotations

import csv
import io
import json
import logging
import re
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    FSInputFile,
    InlineKeyboardMarkup,
    Message,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
)

from salon_bot import keyboards as kb
from salon_bot import texts
from salon_bot.booking import BookingError, BookingService
from salon_bot.catalog import Catalog

log = logging.getLogger(__name__)
BANNER = Path(__file__).parent / "assets" / "banner.jpg"


class Flow(StatesGroup):
    phone = State()


@dataclass(frozen=True)
class Deps:
    """Всё, что нужно для завершения записи, — одним объектом вместо шести аргументов."""

    service: BookingService
    catalog: Catalog
    bot: Bot
    admin_ids: list[int]
    webapp_url: str


def normalize_phone(raw: str) -> str | None:
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 11 and digits[0] in "78":
        return "+7" + digits[1:]
    if len(digits) == 10 and digits[0] == "9":
        return "+7" + digits
    return None


async def notify_admins(bot: Bot, admin_ids: list[int], text: str) -> None:
    for admin_id in admin_ids:
        try:
            await bot.send_message(admin_id, text)
        except TelegramAPIError as error:  # админ не нажал /start или заблокировал бота
            log.warning("Не удалось уведомить администратора %s: %s", admin_id, error)


async def show(callback: CallbackQuery, text: str, markup: InlineKeyboardMarkup | None = None) -> None:
    """Перерисовывает сообщение с кнопками вместо того, чтобы засорять чат новыми.
    Приветствие — фото с подписью: у него меняется подпись, а баннер остаётся сверху."""
    message = callback.message
    if isinstance(message, Message):
        if message.photo:
            await message.edit_caption(caption=text, reply_markup=markup)
        else:
            await message.edit_text(text, reply_markup=markup)
    await callback.answer()


async def app_keyboard(deps: Deps, tg_id: int | None = None) -> ReplyKeyboardMarkup:
    now = deps.service.clock()
    url = kb.webapp_url(deps.webapp_url, await deps.service.busy_map(), now)
    admin_url = None
    if tg_id in deps.admin_ids:
        admin_url = kb.admin_webapp_url(
            deps.webapp_url, await deps.service.week_bookings(), await deps.service.stats(), now
        )
    return kb.webapp_keyboard(url, admin_url)


def client_router() -> Router:
    router = Router(name="client")

    @router.message(CommandStart())
    async def start(message: Message, state: FSMContext, deps: Deps) -> None:
        await state.clear()
        user = message.from_user
        assert user is not None
        await deps.service.client(user.id, user.full_name)
        await message.answer_photo(
            FSInputFile(BANNER), caption=texts.welcome(deps.catalog, user.full_name), reply_markup=kb.main_menu()
        )
        if deps.webapp_url:
            hint = texts.APP_HINT + ("\n\n" + texts.ADMIN_HINT if user.id in deps.admin_ids else "")
            await message.answer(hint, reply_markup=await app_keyboard(deps, user.id))

    @router.message(F.text == kb.MY_BOOKINGS)
    async def my_bookings(message: Message, deps: Deps) -> None:
        assert message.from_user is not None
        items = await deps.service.upcoming(message.from_user.id)
        if not items:
            await message.answer("У вас нет предстоящих записей.", reply_markup=kb.main_menu())
            return
        body = "\n".join(f"• {texts.booking_line(b)}" for b in items)
        await message.answer(f"<b>Ваши записи</b>\n\n{body}", reply_markup=kb.my_bookings(items))

    @router.message(Command("cancel"))
    async def reset(message: Message, state: FSMContext) -> None:
        await state.clear()
        await message.answer("Хорошо, начнём заново.", reply_markup=ReplyKeyboardRemove())
        await message.answer("Главное меню", reply_markup=kb.main_menu())

    @router.callback_query(kb.Menu.filter())
    async def menu(callback: CallbackQuery, callback_data: kb.Menu, deps: Deps) -> None:
        catalog = deps.catalog
        match callback_data.action:
            case "book":
                await show(callback, "<b>Выберите услугу</b>", kb.services(catalog))
            case "prices":
                await show(callback, texts.price_list(catalog), kb.back_home())
            case "contacts":
                await show(callback, texts.contacts(catalog), kb.back_home())
            case "mine":
                items = await deps.service.upcoming(callback.from_user.id)
                if not items:
                    await show(callback, "У вас нет предстоящих записей.", kb.main_menu())
                    return
                body = "\n".join(f"• {texts.booking_line(b)}" for b in items)
                await show(callback, f"<b>Ваши записи</b>\n\n{body}", kb.my_bookings(items))
            case _:
                await show(callback, texts.welcome(catalog, callback.from_user.full_name), kb.main_menu())

    @router.callback_query(kb.Pick.filter(F.step == "mst"))
    async def pick_master(callback: CallbackQuery, callback_data: kb.Pick, deps: Deps) -> None:
        service = deps.catalog.services.get(callback_data.s)
        if service is None:
            await show(callback, "Услуга больше недоступна.", kb.services(deps.catalog))
            return
        await show(callback, f"<b>{service.name}</b>\nК кому записать?", kb.masters(deps.catalog, service.id))

    @router.callback_query(kb.Pick.filter(F.step == "day"))
    async def pick_day(callback: CallbackQuery, callback_data: kb.Pick, deps: Deps) -> None:
        master = None if callback_data.m == kb.ANY else callback_data.m
        try:
            available = await deps.service.days(callback_data.s, master)
        except BookingError as error:
            await callback.answer(str(error), show_alert=True)
            return
        text = "<b>Выберите день</b>" if available else "Свободных окон в ближайшие дни нет — загляните позже."
        await show(callback, text, kb.days(callback_data.s, callback_data.m, available))

    @router.callback_query(kb.Pick.filter(F.step == "slot"))
    async def pick_slot(callback: CallbackQuery, callback_data: kb.Pick, deps: Deps) -> None:
        day = kb.parse_day(callback_data.d)
        master = None if callback_data.m == kb.ANY else callback_data.m
        times = list(await deps.service.slots(callback_data.s, master, day))
        title = f"<b>{texts.day_long(day).capitalize()}</b>\nВыберите время"
        text = title if times else "На этот день окон не осталось."
        await show(callback, text, kb.slots(callback_data.s, callback_data.m, callback_data.d, times))

    @router.callback_query(kb.Pick.filter(F.step == "ok"))
    async def review(callback: CallbackQuery, callback_data: kb.Pick, deps: Deps) -> None:
        svc = deps.catalog.services[callback_data.s]
        master = deps.catalog.masters.get(callback_data.m)
        name = master.name if master else "любой свободный"
        starts = kb.parse_slot(callback_data.d, callback_data.t)
        await show(callback, texts.summary(svc, name, starts), kb.confirm(callback_data))

    @router.callback_query(kb.Pick.filter(F.step == "book"))
    async def book(callback: CallbackQuery, callback_data: kb.Pick, state: FSMContext, deps: Deps) -> None:
        await callback.answer()
        await request_phone_or_book(callback.from_user.id, callback.from_user.full_name, callback_data, state, deps)

    @router.message(F.web_app_data)
    async def from_app(message: Message, state: FSMContext, deps: Deps) -> None:
        """Выбор из Mini App приходит как web_app_data и проходит ту же проверку, что и запись кнопками."""
        assert message.web_app_data is not None and message.from_user is not None
        try:
            data = json.loads(message.web_app_data.data)
            pick = kb.Pick(
                step="book", s=str(data["s"]), m=str(data.get("m") or kb.ANY), d=str(data["d"]), t=str(data["t"])
            )
            kb.parse_slot(pick.d, pick.t)
        except (ValueError, KeyError, TypeError):
            await message.answer("Не удалось прочитать запись из приложения. Попробуйте ещё раз.")
            return
        await request_phone_or_book(message.from_user.id, message.from_user.full_name, pick, state, deps)

    @router.message(StateFilter(Flow.phone), F.contact)
    async def got_contact(message: Message, state: FSMContext, deps: Deps) -> None:
        assert message.contact is not None and message.from_user is not None
        if message.contact.user_id not in (None, message.from_user.id):
            await message.answer("Отправьте, пожалуйста, свой номер кнопкой ниже.", reply_markup=kb.ask_phone())
            return
        await save_phone_and_book(message, message.contact.phone_number, state, deps)

    @router.message(StateFilter(Flow.phone), F.text)
    async def got_phone_text(message: Message, state: FSMContext, deps: Deps) -> None:
        await save_phone_and_book(message, message.text or "", state, deps)

    @router.callback_query(kb.Act.filter(F.action == "cancel"))
    async def ask_cancel(callback: CallbackQuery, callback_data: kb.Act) -> None:
        await callback.answer()
        if isinstance(callback.message, Message):
            await callback.message.answer("Отменить запись?", reply_markup=kb.cancel_confirm(callback_data.id))

    @router.callback_query(kb.Act.filter(F.action == "cancel_yes"))
    async def do_cancel(callback: CallbackQuery, callback_data: kb.Act, deps: Deps) -> None:
        try:
            booking = await deps.service.cancel(callback_data.id, tg_id=callback.from_user.id)
        except BookingError as error:
            await callback.answer(str(error), show_alert=True)
            return
        await show(callback, f"Запись на {texts.when(booking.starts_at)} отменена.", kb.main_menu())
        await notify_admins(deps.bot, deps.admin_ids, texts.admin_cancelled(booking))

    @router.callback_query(kb.Act.filter(F.action == "confirm"))
    async def do_confirm(callback: CallbackQuery, callback_data: kb.Act, deps: Deps) -> None:
        try:
            booking = await deps.service.confirm(callback_data.id, callback.from_user.id)
        except BookingError as error:
            await callback.answer(str(error), show_alert=True)
            return
        await callback.answer("Спасибо! Ждём вас 💈")
        if isinstance(callback.message, Message):
            await callback.message.edit_reply_markup(reply_markup=kb.reminder(booking, "24h"))

    return router


async def request_phone_or_book(tg_id: int, name: str, pick: kb.Pick, state: FSMContext, deps: Deps) -> None:
    client = await deps.service.client(tg_id, name)
    if client.phone is None:
        await state.set_state(Flow.phone)
        await state.update_data(pick=pick.pack())
        await deps.bot.send_message(tg_id, texts.ASK_PHONE, reply_markup=kb.ask_phone())
        return
    await finish_booking(tg_id, pick, deps)


async def save_phone_and_book(message: Message, raw: str, state: FSMContext, deps: Deps) -> None:
    phone = normalize_phone(raw)
    user = message.from_user
    assert user is not None
    if phone is None:
        await message.answer("Не похоже на номер. Пример: +7 900 123-45-67", reply_markup=kb.ask_phone())
        return
    await deps.service.set_phone(user.id, phone)
    pick = kb.Pick.unpack((await state.get_data())["pick"])
    await state.clear()
    await message.answer("Номер сохранён.", reply_markup=ReplyKeyboardRemove())
    await finish_booking(user.id, pick, deps)


async def finish_booking(tg_id: int, pick: kb.Pick, deps: Deps) -> None:
    master = None if pick.m == kb.ANY else pick.m
    starts = kb.parse_slot(pick.d, pick.t)
    try:
        booking = await deps.service.book(tg_id, pick.s, master, starts)
    except BookingError as error:
        times = list(await deps.service.slots(pick.s, master, starts.date()))
        await deps.bot.send_message(tg_id, f"⚠️ {error}", reply_markup=kb.slots(pick.s, pick.m, pick.d, times))
        return
    # Вместе с подтверждением обновляем кнопку мини-приложения: в ней новая занятость мастеров
    markup = await app_keyboard(deps, tg_id) if deps.webapp_url else kb.main_menu()
    await deps.bot.send_message(tg_id, texts.booked(booking, deps.catalog), reply_markup=markup)
    await notify_admins(deps.bot, deps.admin_ids, texts.admin_new(booking))


def admin_router(admin_ids: list[int]) -> Router:
    router = Router(name="admin")
    is_admin = F.from_user.id.in_(set(admin_ids))
    router.message.filter(is_admin)
    router.callback_query.filter(is_admin)

    @router.message(Command("admin"))
    @router.message(F.text == kb.ADMIN_PANEL)
    async def panel(message: Message) -> None:
        await message.answer("🛠 <b>Панель администратора</b>\n\nЧто показать?", reply_markup=kb.admin_menu())

    @router.message(F.web_app_data.data.contains('"admin"'))
    async def from_admin_app(message: Message, deps: Deps) -> None:
        """Админка в Mini App шлёт действие {"admin": "cancel", "id": N} — бот отменяет и предупреждает клиента."""
        assert message.web_app_data is not None and message.from_user is not None
        try:
            data = json.loads(message.web_app_data.data)
            if data.get("admin") != "cancel":
                raise ValueError(data)
            booking = await deps.service.cancel(int(data["id"]))
        except (ValueError, KeyError, TypeError, BookingError) as error:
            await message.answer(f"Не получилось: {error}")
            return
        await message.answer(
            texts.admin_cancelled(booking), reply_markup=await app_keyboard(deps, message.from_user.id)
        )
        try:
            await deps.bot.send_message(
                booking.client.tg_id,
                f"😔 Ваша запись на {texts.when(booking.starts_at)} отменена салоном. Выберите другое время 👇",
                reply_markup=kb.main_menu(),
            )
        except TelegramAPIError:
            log.warning("не удалось предупредить клиента %s об отмене", booking.client.tg_id)

    @router.callback_query(kb.Admin.filter())
    async def admin_action(callback: CallbackQuery, callback_data: kb.Admin, deps: Deps) -> None:
        service = deps.service
        today = service.clock().date()
        match callback_data.action:
            case "today" | "tomorrow":
                day = today if callback_data.action == "today" else today + timedelta(days=1)
                items = await service.day_bookings(day)
                body = "\n".join(texts.admin_line(b) for b in items) or "🌿 Записей нет — свободный день."
                revenue = texts.rub(sum(b.price for b in items))
                head = f"📆 <b>{texts.day_long(day).capitalize()}</b> · {len(items)} записей · 💰 {revenue}"
                await show(callback, f"{head}\n\n{body}", kb.admin_menu())
            case "stats":
                await show(callback, texts.stats(await service.stats()), kb.admin_menu())
            case "export":
                await callback.answer()
                if isinstance(callback.message, Message):
                    await callback.message.answer_document(
                        BufferedInputFile(export_csv(await service.export()), filename=f"bookings-{today}.csv"),
                        caption="Записи за 30 дней назад и 30 вперёд",
                    )

    return router


def export_csv(bookings: list) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";")
    writer.writerow(["ID", "Дата", "Время", "Мастер", "Услуга", "Цена", "Клиент", "Телефон", "Статус", "Подтвердил"])
    for b in bookings:
        writer.writerow([
            b.id, f"{b.starts_at:%d.%m.%Y}", f"{b.starts_at:%H:%M}", b.master_name, b.service_name, b.price,
            b.client.name, b.client.phone or "", "отменена" if b.status == "cancelled" else "активна",
            "да" if b.confirmed else "нет",
        ])  # fmt: skip
    # BOM — чтобы Excel открыл кириллицу без танцев с кодировкой
    return ("\ufeff" + buffer.getvalue()).encode("utf-8")
