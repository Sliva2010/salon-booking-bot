from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.test import Blueprint

from salon_bot.app import build_dispatcher
from salon_bot.booking import BookingService
from salon_bot.catalog import load_catalog
from salon_bot.db import init_db, make_engine

ROOT = Path(__file__).resolve().parent.parent
WEBAPP = "https://example.test/app/"


class FakeClock:
    """Управляемое время: понедельник 30.11.2026, 09:00 по времени салона."""

    def __init__(self) -> None:
        self.now = datetime(2026, 11, 30, 9, 0)

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def catalog():
    return load_catalog(ROOT / "salon.toml")


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
async def service(tmp_path, catalog, clock):
    engine = make_engine(f"sqlite+aiosqlite:///{tmp_path / 'test.db'}")
    sessions = await init_db(engine)
    yield BookingService(sessions, catalog, clock)
    await engine.dispose()


@pytest.fixture
def bot_blueprint():
    blueprint = Blueprint(default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    alice = blueprint.add_user("Алиса", username="alice")
    boris = blueprint.add_user("Борис", username="boris")
    admin = blueprint.add_user("Администратор", username="admin")
    for user in (alice, boris, admin):
        blueprint.add_private_chat(user)
    return blueprint


@pytest.fixture
def users(bot_blueprint):
    alice, boris, admin = bot_blueprint.users
    return alice, boris, admin


@pytest.fixture
def bot_dispatcher(service, catalog, users):
    return build_dispatcher(service, catalog, admin_ids=[users[2].id], webapp_url=WEBAPP)
