from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand

from .config import get_settings
from .db import Database
from .handlers import admin_router, user_router
from .middlewares import DatabaseMiddleware
from .scheduler import scheduler_loop
from .seeding import seed_site_schedule


async def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    settings = get_settings()
    database = Database(settings)
    await database.create_schema()
    imported = await seed_site_schedule(database, settings)
    if imported:
        logging.getLogger(__name__).info("Imported %s events from the site schedule", imported)

    bot = Bot(settings.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dispatcher = Dispatcher(storage=MemoryStorage())
    dispatcher["settings"] = settings
    dispatcher.message.middleware(DatabaseMiddleware(database))
    dispatcher.callback_query.middleware(DatabaseMiddleware(database))
    dispatcher.pre_checkout_query.middleware(DatabaseMiddleware(database))
    dispatcher.include_router(admin_router)
    dispatcher.include_router(user_router)

    await bot.set_my_commands(
        [
            BotCommand(command="start", description="Запустить OneGoSurf"),
            BotCommand(command="menu", description="Открыть главное меню"),
            BotCommand(command="admin", description="Панель администратора"),
        ]
    )
    scheduler = asyncio.create_task(scheduler_loop(bot, database, settings))
    try:
        await dispatcher.start_polling(bot, allowed_updates=dispatcher.resolve_used_update_types())
    finally:
        scheduler.cancel()
        await asyncio.gather(scheduler, return_exceptions=True)
        await bot.session.close()
        await database.close()


if __name__ == "__main__":
    asyncio.run(main())

