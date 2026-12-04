from __future__ import annotations

import base64
import json
from datetime import datetime, timedelta
from urllib.parse import parse_qs, urlparse

from aiogram.methods import SendDocument, SendMessage, SendPhoto
from aiogram.types import Contact, WebAppData

from salon_bot import keyboards as kb
from salon_bot.app import send_reminders
from salon_bot.db import CANCELLED

DAY = "20261130"  # понедельник: Артём работает 10–20, Денис выходной


def texts(chat) -> str:
    return "\n".join(m.text or "" for m in chat.messages)


def buttons(message) -> list[str]:
    markup = message.reply_markup
    return [b.text for row in markup.inline_keyboard for b in row] if markup else []


async def book(actor, service_id="cut", master="artem", day=DAY, at="1200", phone="+7 900 123-45-67"):
    """Полный путь клиента по кнопкам: меню → услуга → мастер → день → время → подтверждение."""
    await actor.send("/start")
    await actor.click(kb.Menu(action="book").pack())
    await actor.click(kb.Pick(step="mst", s=service_id).pack())
    await actor.click(kb.Pick(step="day", s=service_id, m=master).pack())
    await actor.click(kb.Pick(step="slot", s=service_id, m=master, d=day).pack())
    await actor.click(kb.Pick(step="ok", s=service_id, m=master, d=day, t=at).pack())
    await actor.click(kb.Pick(step="book", s=service_id, m=master, d=day, t=at).pack())
    if phone:
        await actor.send(phone)


async def test_start_shows_banner_menu_and_app_button(bot_env, users):
    alice = bot_env.user(users[0])
    await alice.send("/start")
    welcome, hint = alice.chat.messages[-2], alice.chat.messages[-1]
    assert welcome.photo and "Барбершоп «Бритва»" in welcome.caption
    assert buttons(welcome) == ["✂️ Записаться на стрижку", "🗓 Мои записи", "💈 Услуги и цены", "📍 Как добраться"]
    assert welcome.reply_markup.inline_keyboard[0][0].style == "primary"
    assert bot_env.calls.count(SendPhoto) == 1
    assert "мини-приложение" in hint.text
    app_button = bot_env.calls.last(SendMessage).reply_markup.keyboard[0][0]
    assert app_button.web_app.url.startswith("https://example.test/app/?n=202611300900&b=")


async def test_full_booking_flow_with_phone_and_admin_notification(bot_env, users, service):
    alice, admin = bot_env.user(users[0]), bot_env.chat(users[2].id)
    await book(alice)

    assert "Вы записаны" in alice.chat.messages[-1].text
    assert "пн, 30 ноября, 12:00" in alice.chat.messages[-1].text
    [booking] = await service.upcoming(users[0].id)
    assert (booking.master_name, booking.price, booking.client.phone) == ("Артём", 1500, "+79001234567")
    assert "Новая запись" in admin.messages[-1].text
    assert "+79001234567" in admin.messages[-1].text


async def test_phone_asked_only_once(bot_env, users):
    alice = bot_env.user(users[0])
    await book(alice, at="1200")
    await book(alice, at="1500", phone=None)
    assert "15:00" in alice.chat.messages[-1].text
    assert texts(alice.chat).count("Оставьте номер телефона") == 1


async def test_contact_button_and_foreign_contact_rejected(bot_env, users, service):
    alice = bot_env.user(users[0])
    await book(alice, phone=None)
    foreign = Contact(phone_number="79990000000", first_name="Чужой", user_id=users[1].id)
    await alice.send(fields={"contact": foreign})
    assert "свой номер" in alice.chat.messages[-1].text
    own = Contact(phone_number="79001112233", first_name="Алиса", user_id=users[0].id)
    await alice.send(fields={"contact": own})
    [booking] = await service.upcoming(users[0].id)
    assert booking.client.phone == "+79001112233"


async def test_invalid_phone_is_asked_again(bot_env, users, service):
    alice = bot_env.user(users[0])
    await book(alice, phone="позвоните мне")
    assert "Не похоже на номер" in alice.chat.messages[-1].text
    assert await service.upcoming(users[0].id) == []


async def test_taken_slot_disappears_and_double_booking_is_refused(bot_env, users, service):
    alice, boris = bot_env.user(users[0]), bot_env.user(users[1])
    await book(alice, at="1200")

    slots = await service.slots("cut", "artem", datetime(2026, 11, 30).date())
    assert datetime(2026, 11, 30, 12, 0) not in slots
    assert datetime(2026, 11, 30, 11, 30) not in slots  # 60 минут пересекаются с 12:00
    assert datetime(2026, 11, 30, 13, 0) in slots

    # Борис открыл экран с 13:00 и думает; в это время 13:00 занимают по телефону
    await boris.send("/start")
    await boris.click(kb.Menu(action="book").pack())
    await boris.click(kb.Pick(step="mst", s="beard").pack())
    await boris.click(kb.Pick(step="day", s="beard", m="artem").pack())
    await boris.click(kb.Pick(step="slot", s="beard", m="artem", d=DAY).pack())
    await boris.click(kb.Pick(step="ok", s="beard", m="artem", d=DAY, t="1300").pack())
    await service.book(users[0].id, "beard", "artem", datetime(2026, 11, 30, 13, 0))
    await boris.click(kb.Pick(step="book", s="beard", m="artem", d=DAY, t="1300").pack())
    await boris.send("89005556677")
    assert "только что заняли" in boris.chat.messages[-1].text
    assert "13:30" in buttons(boris.chat.messages[-1])  # сразу предлагаем другие окна
    assert len(await service.day_bookings(datetime(2026, 11, 30).date())) == 2


async def test_any_master_picks_who_is_free(bot_env, users, service):
    alice = bot_env.user(users[0])
    # среда: работают оба; Артём с 10, Денис с 12
    await book(alice, master=kb.ANY, day="20261202", at="1000")
    [booking] = await service.upcoming(users[0].id)
    assert booking.master_name == "Артём"


async def test_master_without_service_is_not_offered(catalog):
    assert [m.id for m in catalog.masters_for("kids")] == ["denis"]
    assert [m.id for m in catalog.masters_for("shave")] == ["artem"]


async def test_cancel_by_client_notifies_admin(bot_env, users, service):
    alice, admin = bot_env.user(users[0]), bot_env.chat(users[2].id)
    await book(alice)
    [booking] = await service.upcoming(users[0].id)

    await alice.send(kb.MY_BOOKINGS)
    assert "Ваши записи" in alice.chat.messages[-1].text
    await alice.click(kb.Act(action="cancel", id=booking.id).pack())
    await alice.click(kb.Act(action="cancel_yes", id=booking.id).pack())

    assert await service.upcoming(users[0].id) == []
    assert "Отмена записи" in admin.messages[-1].text


async def test_late_cancel_is_refused(bot_env, users, service, clock):
    alice = bot_env.user(users[0])
    await book(alice, at="1200")
    [booking] = await service.upcoming(users[0].id)
    clock.now = datetime(2026, 11, 30, 10, 0)  # до визита 2 часа, лимит — 3
    await alice.send(kb.MY_BOOKINGS)
    await alice.click(kb.Act(action="cancel", id=booking.id).pack())
    await alice.click(kb.Act(action="cancel_yes", id=booking.id).pack())
    assert (await service.upcoming(users[0].id))[0].status != CANCELLED


async def test_reminders_sent_once_each(bot_env, users, service, catalog, clock):
    alice = bot_env.user(users[0])
    await book(alice, day="20261202", at="1500")  # ср 15:00, записались за 2+ суток

    assert await send_reminders(bot_env.bot, service, catalog) == 0
    clock.now = datetime(2026, 12, 1, 15, 30)
    assert await send_reminders(bot_env.bot, service, catalog) == 1
    assert "завтра у вас запись" in alice.chat.messages[-1].text
    assert "👍 Приду" in buttons(alice.chat.messages[-1])
    assert await send_reminders(bot_env.bot, service, catalog) == 0  # повторно не шлём

    [booking] = await service.upcoming(users[0].id)
    await alice.click(kb.Act(action="confirm", id=booking.id).pack())
    assert (await service.upcoming(users[0].id))[0].confirmed

    clock.now = datetime(2026, 12, 2, 13, 10)
    assert await send_reminders(bot_env.bot, service, catalog) == 1
    assert "Через 2 часа" in alice.chat.messages[-1].text


async def test_short_notice_booking_skips_24h_reminder(bot_env, users, service, catalog, clock):
    alice = bot_env.user(users[0])
    await book(alice, at="1800")  # сегодня 18:00, сейчас 09:00
    assert await send_reminders(bot_env.bot, service, catalog) == 0
    clock.now += timedelta(hours=7, minutes=5)
    assert await send_reminders(bot_env.bot, service, catalog) == 1
    assert "Через 2 часа" in alice.chat.messages[-1].text


async def test_admin_panel_is_hidden_from_clients(bot_env, users):
    alice = bot_env.user(users[0])
    await alice.send("/admin")
    assert all("Панель администратора" not in (m.text or "") for m in alice.chat.messages)


async def test_admin_day_list_stats_and_export(bot_env, users):
    alice, admin = bot_env.user(users[0]), bot_env.user(users[2])
    await book(alice, at="1200")
    await book(alice, service_id="beard", at="1600", phone=None)

    await admin.send("/admin")
    await admin.click(kb.Admin(action="today").pack())
    day = admin.chat.messages[-1].text
    assert "2 записей" in day and "2 400 ₽" in day and "+79001234567" in day

    await admin.click(kb.Admin(action="stats").pack())
    assert "Впереди: 2 на 2 400 ₽" in admin.chat.messages[-1].text

    await admin.click(kb.Admin(action="export").pack())
    assert bot_env.calls.count(SendDocument) == 1
    assert bot_env.calls.last(SendDocument).document.filename == "bookings-2026-11-30.csv"


def app_busy(url: str) -> dict:
    payload = parse_qs(urlparse(url).query)["b"][0]
    return json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))


async def test_mini_app_gets_busy_slots_and_books_via_web_app_data(bot_env, users, service):
    alice, admin = bot_env.user(users[0]), bot_env.chat(users[2].id)
    await book(alice, at="1200")  # Артём, пн 12:00–13:00
    confirmation = [c for c in bot_env.calls.all(SendMessage) if c.chat_id == users[0].id][-1]
    assert "Вы записаны" in confirmation.text
    url = confirmation.reply_markup.keyboard[0][0].web_app.url
    assert app_busy(url) == {"artem": {"20261130": [[720, 780]]}}

    data = json.dumps({"s": "beard", "m": "artem", "d": "20261130", "t": "1500"})
    await alice.send(fields={"web_app_data": WebAppData(data=data, button_text="📅 Записаться в приложении")})
    assert "15:00" in alice.chat.messages[-1].text
    assert len(await service.upcoming(users[0].id)) == 2
    assert "Моделирование бороды" in admin.messages[-1].text


async def test_mini_app_conflict_and_garbage_are_handled(bot_env, users, service):
    alice = bot_env.user(users[0])
    await book(alice, at="1200")
    taken = json.dumps({"s": "cut", "m": "artem", "d": "20261130", "t": "1200"})
    await alice.send(fields={"web_app_data": WebAppData(data=taken, button_text="app")})
    assert "только что заняли" in alice.chat.messages[-1].text
    await alice.send(fields={"web_app_data": WebAppData(data="{bad json", button_text="app")})
    assert "Не удалось прочитать" in alice.chat.messages[-1].text
    assert len(await service.upcoming(users[0].id)) == 1


async def test_mini_app_asks_phone_for_new_client(bot_env, users, service):
    boris = bot_env.user(users[1])
    await boris.send("/start")
    data = json.dumps({"s": "cut", "m": "any", "d": "20261202", "t": "1000"})
    await boris.send(fields={"web_app_data": WebAppData(data=data, button_text="app")})
    assert "Оставьте номер" in boris.chat.messages[-1].text
    await boris.send("+7 999 111-22-33")
    [booking] = await service.upcoming(users[1].id)
    assert booking.client.phone == "+79991112233"


async def test_my_bookings_reply_button(bot_env, users):
    alice = bot_env.user(users[0])
    await book(alice)
    await alice.send(kb.MY_BOOKINGS)
    assert "Ваши записи" in alice.chat.messages[-1].text


async def test_admin_gets_schedule_app_and_can_cancel_from_it(bot_env, users, service):
    alice, admin = bot_env.user(users[0]), bot_env.user(users[2])
    await alice.send("/start")
    alice_rows = bot_env.calls.last(SendMessage).reply_markup.keyboard
    assert all(row[0].text != "📊 Расписание" for row in alice_rows)
    booking = await service.book(users[0].id, "cut", "artem", datetime(2026, 11, 30, 12, 0))

    await admin.send("/start")
    last_row = bot_env.calls.last(SendMessage).reply_markup.keyboard[-1]
    assert [b.text for b in last_row] == ["📊 Расписание", kb.ADMIN_PANEL]
    payload = last_row[0].web_app.url.split("/admin/#", 1)[1]
    data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    assert data["r"][0][0] == booking.id and data["r"][0][3] == "Мужская стрижка"

    await admin.send(kb.ADMIN_PANEL)
    assert "Панель администратора" in admin.chat.messages[-1].text
    action = json.dumps({"admin": "cancel", "id": booking.id})
    await admin.send(fields={"web_app_data": WebAppData(data=action, button_text="📊 Расписание")})
    assert "Отмена записи" in admin.chat.messages[-1].text
    assert "отменена салоном" in alice.chat.messages[-1].text
