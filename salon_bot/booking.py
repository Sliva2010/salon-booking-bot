"""Бизнес-логика записи: доступность, бронирование, отмена, напоминания, статистика."""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from salon_bot.catalog import Catalog, Master
from salon_bot.db import ACTIVE, CANCELLED, Booking, Client
from salon_bot.slots import Interval, free_slots

Clock = Callable[[], datetime]


class BookingError(Exception):
    """Ожидаемая ошибка сценария — текст показывается пользователю."""


@dataclass(frozen=True)
class Reminder:
    booking: Booking
    kind: str  # "24h" | "2h"


class BookingService:
    def __init__(self, sessions: async_sessionmaker[AsyncSession], catalog: Catalog, clock: Clock) -> None:
        self.sessions = sessions
        self.catalog = catalog
        self.clock = clock
        # Бот работает одним процессом: блокировка исключает двойную запись на одно время.
        self._lock = asyncio.Lock()

    # --- клиенты -----------------------------------------------------------------

    async def client(self, tg_id: int, name: str) -> Client:
        async with self.sessions() as s:
            client = await s.scalar(select(Client).where(Client.tg_id == tg_id))
            if client is None:
                client = Client(tg_id=tg_id, name=name)
                s.add(client)
            elif client.name != name:
                client.name = name
            await s.commit()
            return client

    async def set_phone(self, tg_id: int, phone: str) -> None:
        async with self.sessions() as s:
            client = await s.scalar(select(Client).where(Client.tg_id == tg_id))
            if client is None:
                raise BookingError("Нажмите /start, чтобы начать")
            client.phone = phone
            await s.commit()

    # --- доступность ---------------------------------------------------------------

    async def _busy(self, s: AsyncSession, master_id: str, day: date) -> list[Interval]:
        start = datetime.combine(day, datetime.min.time())
        rows = await s.execute(
            select(Booking.starts_at, Booking.ends_at).where(
                Booking.master_id == master_id,
                Booking.status == ACTIVE,
                Booking.starts_at >= start,
                Booking.starts_at < start + timedelta(days=1),
            )
        )
        return [(a, b) for a, b in rows.all()]

    def _masters(self, service_id: str, master_id: str | None) -> list[Master]:
        if service_id not in self.catalog.services:
            raise BookingError("Такой услуги больше нет")
        if master_id is None:
            return self.catalog.masters_for(service_id)
        master = self.catalog.masters.get(master_id)
        if master is None or not master.does(service_id):
            raise BookingError("Этот мастер не выполняет выбранную услугу")
        return [master]

    async def slots(self, service_id: str, master_id: str | None, day: date) -> dict[datetime, list[str]]:
        """Время начала -> мастера, свободные в это время."""
        salon = self.catalog.salon
        duration = self.catalog.services[service_id].duration if service_id in self.catalog.services else 0
        result: dict[datetime, list[str]] = {}
        async with self.sessions() as s:
            for master in self._masters(service_id, master_id):
                busy = await self._busy(s, master.id, day)
                for start in free_slots(
                    day, master, duration, busy, self.clock(), salon.slot_step_minutes, salon.min_lead_minutes
                ):
                    result.setdefault(start, []).append(master.id)
        return dict(sorted(result.items()))

    async def busy_map(self) -> dict[str, dict[str, list[list[int]]]]:
        """Занятость мастеров на горизонт записи: {мастер: {ГГГГММДД: [[начало, конец] в минутах]}}.
        Передаётся в Mini App, который сам считает свободные окна по тем же правилам."""
        today = self.clock().date()
        result: dict[str, dict[str, list[list[int]]]] = {}
        async with self.sessions() as s:
            for master in self.catalog.masters.values():
                for i in range(self.catalog.salon.booking_horizon_days):
                    day = today + timedelta(days=i)
                    busy = await self._busy(s, master.id, day)
                    if busy:
                        result.setdefault(master.id, {})[f"{day:%Y%m%d}"] = [
                            [a.hour * 60 + a.minute, b.hour * 60 + b.minute] for a, b in busy
                        ]
        return result

    async def days(self, service_id: str, master_id: str | None) -> list[date]:
        today = self.clock().date()
        horizon = range(self.catalog.salon.booking_horizon_days)
        return [d for d in (today + timedelta(days=i) for i in horizon) if await self.slots(service_id, master_id, d)]

    # --- запись --------------------------------------------------------------------

    async def book(self, tg_id: int, service_id: str, master_id: str | None, starts_at: datetime) -> Booking:
        service = self.catalog.services.get(service_id)
        if service is None:
            raise BookingError("Такой услуги больше нет")
        async with self._lock:
            free = (await self.slots(service_id, master_id, starts_at.date())).get(starts_at)
            if not free:
                raise BookingError("Это время только что заняли — выберите другое")
            chosen = self.catalog.masters[free[0]] if master_id else await self._least_loaded(free, starts_at.date())
            now = self.clock()
            async with self.sessions() as s:
                client = await s.scalar(select(Client).where(Client.tg_id == tg_id))
                if client is None:
                    raise BookingError("Нажмите /start, чтобы начать")
                until_start = starts_at - now
                booking = Booking(
                    client_id=client.id,
                    service_id=service.id,
                    service_name=service.name,
                    master_id=chosen.id,
                    master_name=chosen.name,
                    price=service.price,
                    starts_at=starts_at,
                    ends_at=starts_at + timedelta(minutes=service.duration),
                    created_at=now,
                    # Если до визита меньше суток, «напоминание за 24 часа» не нужно.
                    reminded_24h=until_start <= timedelta(hours=24),
                    reminded_2h=until_start <= timedelta(hours=2),
                )
                s.add(booking)
                await s.commit()
                await s.refresh(booking, ["client"])
                return booking

    async def _least_loaded(self, master_ids: list[str], day: date) -> Master:
        async with self.sessions() as s:
            loads = {m: len(await self._busy(s, m, day)) for m in master_ids}
        return self.catalog.masters[min(master_ids, key=lambda m: loads[m])]

    async def upcoming(self, tg_id: int) -> list[Booking]:
        async with self.sessions() as s:
            rows = await s.scalars(
                select(Booking)
                .join(Client)
                .where(Client.tg_id == tg_id, Booking.status == ACTIVE, Booking.starts_at >= self.clock())
                .order_by(Booking.starts_at)
            )
            return list(rows)

    async def cancel(self, booking_id: int, tg_id: int | None = None) -> Booking:
        """Клиент (tg_id задан) может отменить только свою запись и не позже срока; админ — любую."""
        async with self.sessions() as s:
            booking = await s.get(Booking, booking_id)
            if booking is None or (tg_id is not None and booking.client.tg_id != tg_id):
                raise BookingError("Запись не найдена")
            if booking.status != ACTIVE:
                raise BookingError("Запись уже отменена")
            if tg_id is not None:
                limit = timedelta(hours=self.catalog.salon.cancel_until_hours)
                if booking.starts_at - self.clock() < limit:
                    raise BookingError(
                        f"Отменить онлайн можно не позже чем за {self.catalog.salon.cancel_until_hours} ч. "
                        f"Позвоните нам: {self.catalog.salon.phone}"
                    )
            booking.status = CANCELLED
            booking.cancelled_by = "client" if tg_id is not None else "admin"
            await s.commit()
            return booking

    async def confirm(self, booking_id: int, tg_id: int) -> Booking:
        async with self.sessions() as s:
            booking = await s.get(Booking, booking_id)
            if booking is None or booking.client.tg_id != tg_id or booking.status != ACTIVE:
                raise BookingError("Запись не найдена")
            booking.confirmed = True
            await s.commit()
            return booking

    # --- напоминания ------------------------------------------------------------------

    async def due_reminders(self) -> list[Reminder]:
        """Записи, которым пора отправить напоминание. Флаг ставится сразу — повторов не будет."""
        now = self.clock()
        result: list[Reminder] = []
        async with self.sessions() as s:
            rows = await s.scalars(
                select(Booking).where(
                    Booking.status == ACTIVE,
                    Booking.starts_at > now,
                    Booking.starts_at <= now + timedelta(hours=24),
                    (~Booking.reminded_24h) | (~Booking.reminded_2h),
                )
            )
            for booking in rows:
                if not booking.reminded_2h and booking.starts_at - now <= timedelta(hours=2):
                    booking.reminded_2h = booking.reminded_24h = True
                    result.append(Reminder(booking, "2h"))
                elif not booking.reminded_24h:
                    booking.reminded_24h = True
                    result.append(Reminder(booking, "24h"))
            await s.commit()
        return result

    # --- админка ----------------------------------------------------------------------

    async def day_bookings(self, day: date) -> list[Booking]:
        start = datetime.combine(day, datetime.min.time())
        async with self.sessions() as s:
            rows = await s.scalars(
                select(Booking)
                .where(
                    Booking.status == ACTIVE,
                    Booking.starts_at >= start,
                    Booking.starts_at < start + timedelta(days=1),
                )
                .order_by(Booking.starts_at, Booking.master_name)
            )
            return list(rows)

    async def week_bookings(self, days: int = 7) -> list[Booking]:
        today = self.clock().date()
        return [b for i in range(days) for b in await self.day_bookings(today + timedelta(days=i))]

    async def stats(self, days: int = 30) -> dict[str, object]:
        now = self.clock()
        since = now - timedelta(days=days)
        async with self.sessions() as s:
            rows = list(await s.scalars(select(Booking).where(Booking.created_at >= since)))
            new_clients = len(list(await s.scalars(select(Client.id).where(Client.created_at >= since))))
        done = [b for b in rows if b.status == ACTIVE and b.starts_at < now]
        planned = [b for b in rows if b.status == ACTIVE and b.starts_at >= now]
        cancelled = [b for b in rows if b.status == CANCELLED]
        return {
            "days": days,
            "bookings": len(rows),
            "done": len(done),
            "planned": len(planned),
            "cancelled": len(cancelled),
            "revenue_done": sum(b.price for b in done),
            "revenue_planned": sum(b.price for b in planned),
            "confirmed_share": round(100 * sum(b.confirmed for b in planned) / len(planned)) if planned else 0,
            "top_services": Counter(b.service_name for b in rows if b.status == ACTIVE).most_common(3),
            "masters": Counter(b.master_name for b in rows if b.status == ACTIVE).most_common(),
            "new_clients": new_clients,
        }

    async def export(self, days_back: int = 30, days_forward: int = 30) -> list[Booking]:
        now = self.clock()
        async with self.sessions() as s:
            rows = await s.scalars(
                select(Booking)
                .where(
                    Booking.starts_at >= now - timedelta(days=days_back),
                    Booking.starts_at <= now + timedelta(days=days_forward),
                )
                .order_by(Booking.starts_at)
            )
            return list(rows)
