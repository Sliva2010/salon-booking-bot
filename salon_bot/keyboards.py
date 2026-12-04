"""Кнопки. Мастер записи не хранит состояние: всё, что выбрал клиент, едет в callback_data."""

from __future__ import annotations

import base64
import json
from datetime import date, datetime
from urllib.parse import urlencode

from aiogram.filters.callback_data import CallbackData
from aiogram.types import InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup, WebAppInfo
from aiogram.utils.keyboard import InlineKeyboardBuilder

from salon_bot.catalog import Catalog
from salon_bot.db import Booking
from salon_bot.texts import day_label, service_line

ANY = "any"
MY_BOOKINGS = "🗓 Мои записи"
ADMIN_PANEL = "🛠 Админка"


class Menu(CallbackData, prefix="m"):
    action: str  # book | mine | prices | contacts | home


class Pick(CallbackData, prefix="p"):
    step: str  # mst | day | slot | ok
    s: str
    m: str = ""
    d: str = ""  # ГГГГММДД
    t: str = ""  # ЧЧММ


class Act(CallbackData, prefix="b"):
    action: str  # cancel | cancel_yes | confirm
    id: int


class Admin(CallbackData, prefix="a"):
    action: str  # today | tomorrow | stats | export


def parse_day(value: str) -> date:
    return datetime.strptime(value, "%Y%m%d").date()


def parse_slot(day: str, hhmm: str) -> datetime:
    return datetime.strptime(day + hhmm, "%Y%m%d%H%M")


def main_menu() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="✂️ Записаться на стрижку", callback_data=Menu(action="book"), style="primary")
    kb.button(text="🗓 Мои записи", callback_data=Menu(action="mine"))
    kb.button(text="💈 Услуги и цены", callback_data=Menu(action="prices"))
    kb.button(text="📍 Как добраться", callback_data=Menu(action="contacts"))
    kb.adjust(1, 1, 2)
    return kb.as_markup()


def back_home() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="🏠 В меню", callback_data=Menu(action="home"))
    return kb.as_markup()


def services(catalog: Catalog) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for s in catalog.services.values():
        kb.button(text=f"{s.emoji} {service_line(s)}", callback_data=Pick(step="mst", s=s.id))
    kb.button(text="🏠 В меню", callback_data=Menu(action="home"))
    kb.adjust(1)
    return kb.as_markup()


def masters(catalog: Catalog, service_id: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="⚡️ Любой свободный мастер", callback_data=Pick(step="day", s=service_id, m=ANY))
    for m in catalog.masters_for(service_id):
        kb.button(text=f"💇‍♂️ {m.name} — {m.title}", callback_data=Pick(step="day", s=service_id, m=m.id))
    kb.button(text="← Другая услуга", callback_data=Menu(action="book"))
    kb.adjust(1)
    return kb.as_markup()


def days(service_id: str, master_id: str, available: list[date]) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for d in available:
        kb.button(
            text=f"📆 {day_label(d)}", callback_data=Pick(step="slot", s=service_id, m=master_id, d=f"{d:%Y%m%d}")
        )
    kb.adjust(3)
    kb.row()
    kb.button(text="← Другой мастер", callback_data=Pick(step="mst", s=service_id))
    return kb.as_markup()


def slots(service_id: str, master_id: str, day: str, times: list[datetime]) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for t in times:
        kb.button(text=f"{t:%H:%M}", callback_data=Pick(step="ok", s=service_id, m=master_id, d=day, t=f"{t:%H%M}"))
    kb.adjust(4)
    kb.row()
    kb.button(text="← Другой день", callback_data=Pick(step="day", s=service_id, m=master_id))
    return kb.as_markup()


def confirm(p: Pick) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(
        text="✅ Подтвердить запись", callback_data=Pick(step="book", s=p.s, m=p.m, d=p.d, t=p.t), style="success"
    )
    kb.button(text="← Другое время", callback_data=Pick(step="slot", s=p.s, m=p.m, d=p.d))
    kb.adjust(1)
    return kb.as_markup()


def webapp_url(base: str, busy: dict[str, dict[str, list[list[int]]]], now: datetime) -> str:
    """Ссылка на Mini App с текущей занятостью мастеров: приложение статическое и считает окна само."""
    payload = base64.urlsafe_b64encode(json.dumps(busy, separators=(",", ":")).encode()).decode().rstrip("=")
    return f"{base}?{urlencode({'n': f'{now:%Y%m%d%H%M}', 'b': payload})}"


def admin_webapp_url(base: str, bookings: list[Booking], stats: dict[str, object], now: datetime) -> str:
    """Админка в Mini App: расписание на неделю едет во фрагменте ссылки (#) — он не уходит на сервер хостинга."""
    rows = [
        [b.id, f"{b.starts_at:%Y%m%d%H%M}", b.master_name, b.service_name, b.price, b.client.name,
         b.client.phone or "", int(b.confirmed), int((b.ends_at - b.starts_at).total_seconds() // 60)]
        for b in bookings
    ]  # fmt: skip
    keys = (
        "bookings",
        "done",
        "revenue_done",
        "planned",
        "revenue_planned",
        "confirmed_share",
        "cancelled",
        "new_clients",
    )
    data = {"n": f"{now:%Y%m%d%H%M}", "r": rows, "s": {k: stats.get(k) for k in keys}}
    payload = base64.urlsafe_b64encode(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()).decode()
    return f"{base.rstrip('/')}/admin/#{payload.rstrip('=')}"


def webapp_keyboard(url: str, admin_url: str | None = None) -> ReplyKeyboardMarkup:
    rows = [
        [KeyboardButton(text="📅 Записаться в приложении", web_app=WebAppInfo(url=url), style="primary")],
        [KeyboardButton(text=MY_BOOKINGS)],
    ]
    if admin_url:
        rows.append(
            [KeyboardButton(text="📊 Расписание", web_app=WebAppInfo(url=admin_url)), KeyboardButton(text=ADMIN_PANEL)]
        )
    return ReplyKeyboardMarkup(
        keyboard=rows,
        resize_keyboard=True,
        is_persistent=True,
    )


def ask_phone() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="📱 Отправить номер", request_contact=True, style="primary")]],
        resize_keyboard=True,
        one_time_keyboard=True,
        input_field_placeholder="+7 900 000-00-00",
    )


def my_bookings(items: list[Booking]) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for b in items:
        kb.button(text=f"✖️ Отменить {b.starts_at:%d.%m %H:%M}", callback_data=Act(action="cancel", id=b.id))
    kb.button(text="← В меню", callback_data=Menu(action="home"))
    kb.adjust(1)
    return kb.as_markup()


def cancel_confirm(booking_id: int) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="🗑 Да, отменить", callback_data=Act(action="cancel_yes", id=booking_id), style="danger")
    kb.button(text="👌 Оставить", callback_data=Menu(action="mine"))
    kb.adjust(2)
    return kb.as_markup()


def reminder(b: Booking, kind: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    if kind == "24h" and not b.confirmed:
        kb.button(text="👍 Приду", callback_data=Act(action="confirm", id=b.id), style="success")
    kb.button(text="✖️ Не смогу", callback_data=Act(action="cancel", id=b.id), style="danger")
    kb.adjust(2)
    return kb.as_markup()


def admin_menu() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text="📋 Сегодня", callback_data=Admin(action="today"), style="primary")
    kb.button(text="📆 Завтра", callback_data=Admin(action="tomorrow"))
    kb.button(text="📊 Статистика", callback_data=Admin(action="stats"))
    kb.button(text="📥 Выгрузка в Excel", callback_data=Admin(action="export"))
    kb.adjust(2, 2)
    return kb.as_markup()
