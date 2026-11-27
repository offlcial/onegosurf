from sqlalchemy import func, select

from onegosurf.catalog import SITE_SCHEDULE
from onegosurf.config import Settings
from onegosurf.db import Database
from onegosurf.models import Event, ImportedEvent
from onegosurf.seeding import seed_site_schedule


async def test_site_schedule_seed_is_complete_and_idempotent() -> None:
    settings = Settings(
        bot_token="test",
        admin_ids=(123,),
        database_url="sqlite+aiosqlite:///:memory:",
        timezone="Europe/Moscow",
    )
    database = Database(settings)
    try:
        await database.create_schema()
        assert await seed_site_schedule(database, settings) == len(SITE_SCHEDULE)
        assert await seed_site_schedule(database, settings) == 0
        async with database.sessions() as session:
            assert await session.scalar(select(func.count(Event.id))) == len(SITE_SCHEDULE)
            assert await session.scalar(select(func.count(ImportedEvent.id))) == len(SITE_SCHEDULE)
    finally:
        await database.close()
