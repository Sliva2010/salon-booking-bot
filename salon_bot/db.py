"""Модели и подключение к БД. SQLite для демо, PostgreSQL в проде — меняется DATABASE_URL."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from sqlalchemy import BigInteger, ForeignKey, Index, String, func
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

ACTIVE = "active"
CANCELLED = "cancelled"


class Base(DeclarativeBase):
    pass


class Client(Base):
    __tablename__ = "clients"

    id: Mapped[int] = mapped_column(primary_key=True)
    tg_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    name: Mapped[str] = mapped_column(String(128))
    phone: Mapped[str | None] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    bookings: Mapped[list[Booking]] = relationship(back_populates="client")


class Booking(Base):
    """Время хранится в часовом поясе салона (naive) — бот обслуживает одну точку."""

    __tablename__ = "bookings"
    __table_args__ = (Index("ix_bookings_master_time", "master_id", "starts_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    client_id: Mapped[int] = mapped_column(ForeignKey("clients.id"))
    # Название, мастер и цена фиксируются на момент записи: прайс может измениться, история — нет.
    service_id: Mapped[str] = mapped_column(String(32))
    service_name: Mapped[str] = mapped_column(String(128))
    master_id: Mapped[str] = mapped_column(String(32))
    master_name: Mapped[str] = mapped_column(String(64))
    price: Mapped[int]
    starts_at: Mapped[datetime]
    ends_at: Mapped[datetime]
    status: Mapped[str] = mapped_column(String(16), default=ACTIVE)
    cancelled_by: Mapped[str | None] = mapped_column(String(16))
    confirmed: Mapped[bool] = mapped_column(default=False)
    reminded_24h: Mapped[bool] = mapped_column(default=False)
    reminded_2h: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime]

    client: Mapped[Client] = relationship(back_populates="bookings", lazy="joined")


def make_engine(url: str) -> AsyncEngine:
    if url.startswith("sqlite") and ":///" in url and ":memory:" not in url:
        Path(url.split(":///", 1)[1]).parent.mkdir(parents=True, exist_ok=True)
    return create_async_engine(url)


async def init_db(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    return async_sessionmaker(engine, expire_on_commit=False)
