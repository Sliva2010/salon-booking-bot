"""Тексты и форматирование дат по-русски."""

from __future__ import annotations

from datetime import date, datetime
from html import escape

from salon_bot.catalog import Catalog, Service
from salon_bot.db import Booking

WEEKDAYS = ("пн", "вт", "ср", "чт", "пт", "сб", "вс")
MONTHS = (
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
)  # fmt: skip


APP_HINT = (
    "📱 Удобнее с календарём и фото мастеров? Откройте мини-приложение — кнопка «📅 Записаться в приложении» внизу."
)
ADMIN_HINT = "🛠 Вы администратор: «📊 Расписание» — вся неделя в приложении, «🛠 Админка» — день, статистика и выгрузка."
ASK_PHONE = "📱 Почти готово! Оставьте номер телефона — по нему администратор свяжется, если что-то изменится."


def day_label(d: date) -> str:
    return f"{WEEKDAYS[d.weekday()].capitalize()} {d:%d.%m}"


def day_long(d: date) -> str:
    return f"{WEEKDAYS[d.weekday()]}, {d.day} {MONTHS[d.month - 1]}"


def when(dt: datetime) -> str:
    return f"{day_long(dt.date())}, {dt:%H:%M}"


def rub(value: int) -> str:
    return f"{value:,}".replace(",", " ") + " ₽"


def service_line(s: Service) -> str:
    return f"{s.name} · {s.duration} мин · {rub(s.price)}"


def welcome(catalog: Catalog, name: str) -> str:
    salon = catalog.salon
    return (
        f"👋 Здравствуйте, {escape(name)}!\n\n"
        f"💈 <b>{escape(salon.name)}</b> — запишу к мастеру за минуту.\n\n"
        "✂️ выбираете услугу, мастера и время\n"
        "⏰ напомню за сутки и за 2 часа\n"
        "🔁 планы изменились — отмена в один клик\n\n"
        "Выберите, что нужно 👇"
    )


def price_list(catalog: Catalog) -> str:
    lines = [f"💈 <b>Услуги и цены</b> · {escape(catalog.salon.name)}\n"]
    lines += [f"{s.emoji} {escape(service_line(s))}" for s in catalog.services.values()]
    lines.append("\n💇‍♂️ <b>Мастера</b>")
    lines += [f"• <b>{escape(m.name)}</b> — {escape(m.title)}" for m in catalog.masters.values()]
    return "\n".join(lines)


def contacts(catalog: Catalog) -> str:
    s = catalog.salon
    return f"💈 <b>{escape(s.name)}</b>\n\n📍 {escape(s.address)}\n📞 {escape(s.phone)}"


def summary(service: Service, master_name: str, starts_at: datetime) -> str:
    return (
        "📝 <b>Проверьте запись</b>\n\n"
        f"{service.emoji} {escape(service.name)}\n"
        f"💇‍♂️ {escape(master_name)}\n"
        f"📆 {when(starts_at)}\n"
        f"⏱ {service.duration} мин · 💳 {rub(service.price)}"
    )


def booked(b: Booking, catalog: Catalog) -> str:
    return (
        "🎉 <b>Вы записаны!</b>\n\n"
        f"✂️ {escape(b.service_name)} · {escape(b.master_name)}\n"
        f"📆 {when(b.starts_at)}\n"
        f"📍 {escape(catalog.salon.address)}\n\n"
        "⏰ Напомним за сутки и за 2 часа. Отменить можно в «🗓 Мои записи»."
    )


def booking_line(b: Booking) -> str:
    mark = " ✅" if b.confirmed else ""
    return f"📆 {when(b.starts_at)} — {escape(b.service_name)}, {escape(b.master_name)}{mark}"


def admin_line(b: Booking) -> str:
    phone = escape(b.client.phone or "без телефона")
    mark = "✅ подтвердил" if b.confirmed else "⏳ ждём подтверждения"
    return (
        f"🕐 <b>{b.starts_at:%H:%M}</b> {escape(b.master_name)} · {escape(b.service_name)} · {rub(b.price)}\n"
        f"      👤 {escape(b.client.name)}, {phone} · {mark}"
    )


def admin_new(b: Booking) -> str:
    return f"🆕 <b>Новая запись #{b.id}</b>\n\n{admin_line(b)}\n📆 {when(b.starts_at)}"


def admin_cancelled(b: Booking) -> str:
    who = "клиент" if b.cancelled_by == "client" else "администратор"
    return f"❌ <b>Отмена записи #{b.id}</b> ({who})\n\n{admin_line(b)}\n📆 {when(b.starts_at)}"


def reminder(b: Booking, kind: str, catalog: Catalog) -> str:
    head = "Напоминаем: завтра у вас запись" if kind == "24h" else "Через 2 часа ждём вас"
    tail = "\n\nПодтвердите, пожалуйста, что придёте." if kind == "24h" and not b.confirmed else ""
    return (
        f"⏰ <b>{head}</b>\n\n✂️ {escape(b.service_name)} · {escape(b.master_name)}\n"
        f"📆 {when(b.starts_at)}\n📍 {escape(catalog.salon.address)}{tail}"
    )


def stats(data: dict[str, object]) -> str:
    top = data["top_services"] or []
    masters = data["masters"] or []
    lines = [
        f"📊 <b>Статистика за {data['days']} дней</b> (по дате создания записи)\n",
        f"📝 Записей: {data['bookings']} · 🆕 новых клиентов: {data['new_clients']}",
        f"✅ Состоялось: {data['done']} на {rub(data['revenue_done'])}",  # type: ignore[arg-type]
        f"📆 Впереди: {data['planned']} на {rub(data['revenue_planned'])}"  # type: ignore[arg-type]
        f" · подтвердили {data['confirmed_share']}%",
        f"❌ Отмен: {data['cancelled']}",
    ]
    if top:
        lines.append("\n🔥 <b>Популярные услуги</b>")
        lines += [f"• {escape(name)} — {count}" for name, count in top]  # type: ignore[union-attr]
    if masters:
        lines.append("\n💇‍♂️ <b>Загрузка мастеров</b>")
        lines += [f"• {escape(name)} — {count}" for name, count in masters]  # type: ignore[union-attr]
    return "\n".join(lines)
