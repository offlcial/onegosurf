from __future__ import annotations

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select

from .catalog import SITE_SCHEDULE
from .config import Settings
from .db import Database
from .models import Event, EventStatus, ImportedEvent, User


def to_utc_naive(value: datetime, timezone: ZoneInfo) -> datetime:
    return value.replace(tzinfo=timezone).astimezone(ZoneInfo("UTC")).replace(tzinfo=None)


async def seed_site_schedule(database: Database, settings: Settings) -> int:
    """Import the verified public schedule once; source keys make restarts idempotent."""
    if not settings.admin_ids:
        return 0
    async with database.sessions() as session:
        admin = await session.scalar(
            select(User).where(User.telegram_id == settings.admin_ids[0])
        )
        if admin is None:
            admin = User(
                telegram_id=settings.admin_ids[0],
                full_name="Администратор OneGoSurf",
                is_admin=True,
            )
            session.add(admin)
            await session.flush()
        existing = set(await session.scalars(select(ImportedEvent.source_key)))
        imported = 0
        for service in SITE_SCHEDULE:
            if service.source_key in existing:
                continue
            starts_at = to_utc_naive(service.starts_local, settings.tz)
            confirm_local = datetime.combine(
                service.starts_local.date() - timedelta(days=1), time(18, 0)
            )
            event = Event(
                title=service.title,
                starts_at=starts_at,
                confirm_at=to_utc_naive(confirm_local, settings.tz),
                location=service.location,
                route_url=service.route_url,
                checklist="Спортивная одежда, сменный комплект, вода и хорошее настроение",
                price_minor=service.price_minor,
                currency="RUB",
                capacity=15,
                payment_window_minutes=settings.default_payment_window_minutes,
                status=EventStatus.PRELIMINARY,
                created_by=admin.id,
            )
            session.add(event)
            await session.flush()
            session.add(ImportedEvent(
                source_key=service.source_key,
                event_id=event.id,
                source_url="https://onegosurf.ru/schedule",
            ))
            imported += 1
        await session.commit()
        return imported
