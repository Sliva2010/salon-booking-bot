"""Расчёт свободных слотов. Чистые функции без БД и Telegram — легко тестировать."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime, timedelta

from salon_bot.catalog import Master

Interval = tuple[datetime, datetime]


def free_slots(
    day: date,
    master: Master,
    duration_min: int,
    busy: Iterable[Interval],
    now: datetime,
    step_min: int = 30,
    lead_min: int = 60,
) -> list[datetime]:
    """Начала всех окон длиной duration_min в смене мастера, не пересекающихся с busy."""
    hours = master.schedule.get(day.weekday())
    if hours is None:
        return []
    shift_start, shift_end = (datetime.combine(day, t) for t in hours)
    duration = timedelta(minutes=duration_min)
    earliest = now + timedelta(minutes=lead_min)
    taken = sorted(busy)
    result: list[datetime] = []
    start = shift_start
    while start + duration <= shift_end:
        end = start + duration
        if start >= earliest and all(end <= b_start or start >= b_end for b_start, b_end in taken):
            result.append(start)
        start += timedelta(minutes=step_min)
    return result
