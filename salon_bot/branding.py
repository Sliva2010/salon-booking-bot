"""Оформление бота в Telegram: аватарка, имя, описания, команды. Запуск: python -m salon_bot.branding"""

from __future__ import annotations

import asyncio
from pathlib import Path

from aiogram import Bot
from aiogram.types import BotCommand, FSInputFile, InputProfilePhotoStatic

from salon_bot.config import Settings

ASSETS = Path(__file__).parent / "assets"


async def main() -> None:
    bot = Bot(Settings().bot_token.get_secret_value())  # type: ignore[call-arg]
    try:
        await bot.set_my_profile_photo(photo=InputProfilePhotoStatic(photo=FSInputFile(ASSETS / "avatar.jpg")))
        await bot.set_my_name(name="Бритва — запись онлайн")
        await bot.set_my_short_description(
            short_description="Запись в барбершоп за минуту: мастер, время, напоминания. Демо-проект @SLAVASDF"
        )
        await bot.set_my_description(
            description=(
                "✂️ Барбершоп «Бритва» — онлайн-запись\n\n"
                "• выбор услуги, мастера и свободного времени\n"
                "• мини-приложение с календарём\n"
                "• напоминания за сутки и за 2 часа\n"
                "• отмена в один клик\n\n"
                "Это демо. Нужен такой бот для вашего бизнеса? Пишите @SLAVASDF"
            )
        )
        await bot.set_my_commands(
            [
                BotCommand(command="start", description="Записаться"),
                BotCommand(command="cancel", description="Начать заново"),
            ]
        )
        print("Оформление обновлено:", (await bot.get_me()).first_name)
    finally:
        await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
