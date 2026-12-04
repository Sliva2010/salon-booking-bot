"""Каталог салона из TOML: услуги, мастера, расписание и правила записи."""

from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from datetime import time
from pathlib import Path
from zoneinfo import ZoneInfo

WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


SERVICE_EMOJI = {"cut": "✂️", "beard": "🧔", "combo": "💈", "kids": "👦", "shave": "🪒"}


@dataclass(frozen=True)
class Service:
    id: str
    name: str
    duration: int
    price: int

    @property
    def emoji(self) -> str:
        return SERVICE_EMOJI.get(self.id, "✂️")


@dataclass(frozen=True)
class Master:
    id: str
    name: str
    title: str
    services: frozenset[str]
    # Индекс дня недели (0 = пн) -> (начало, конец). Нет ключа — выходной.
    schedule: dict[int, tuple[time, time]] = field(default_factory=dict)

    def does(self, service_id: str) -> bool:
        return service_id in self.services


@dataclass(frozen=True)
class Salon:
    name: str
    address: str
    phone: str
    timezone: ZoneInfo
    slot_step_minutes: int = 30
    booking_horizon_days: int = 14
    min_lead_minutes: int = 60
    cancel_until_hours: int = 3


@dataclass(frozen=True)
class Catalog:
    salon: Salon
    services: dict[str, Service]
    masters: dict[str, Master]

    def masters_for(self, service_id: str) -> list[Master]:
        return [m for m in self.masters.values() if m.does(service_id)]


def _parse_hours(value: str) -> tuple[time, time]:
    start, end = (time.fromisoformat(part.strip()) for part in value.split("-"))
    if start >= end:
        raise ValueError(f"Начало смены позже конца: {value}")
    return start, end


def load_catalog(path: str | Path) -> Catalog:
    raw = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    s = raw["salon"]
    salon = Salon(
        name=s["name"],
        address=s["address"],
        phone=s["phone"],
        timezone=ZoneInfo(s.get("timezone", "Europe/Moscow")),
        slot_step_minutes=s.get("slot_step_minutes", 30),
        booking_horizon_days=s.get("booking_horizon_days", 14),
        min_lead_minutes=s.get("min_lead_minutes", 60),
        cancel_until_hours=s.get("cancel_until_hours", 3),
    )
    services = {x["id"]: Service(x["id"], x["name"], int(x["duration"]), int(x["price"])) for x in raw["services"]}
    masters: dict[str, Master] = {}
    for x in raw["masters"]:
        unknown = set(x["services"]) - services.keys()
        if unknown:
            raise ValueError(f"Мастер {x['id']}: неизвестные услуги {sorted(unknown)}")
        schedule = {WEEKDAYS.index(day): _parse_hours(hours) for day, hours in x.get("schedule", {}).items()}
        masters[x["id"]] = Master(x["id"], x["name"], x.get("title", ""), frozenset(x["services"]), schedule)
    return Catalog(salon, services, masters)
