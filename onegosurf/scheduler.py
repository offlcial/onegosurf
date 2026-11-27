from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from zoneinfo import ZoneInfo

from aiogram import Bot
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from .config import Settings
from .db import Database
from .handlers.user import send_invoice
from .models import Booking, BookingStatus, Event, EventStatus, User
from .presentation import dt_text, event_card, reminder_text
from .services import expire_payments

logger = logging.getLogger(__name__)


def utcnow() -> datetime:
    return datetime.utcnow()


async def process_expired_payments(bot: Bot, database: Database, settings: Settings) -> None:
    async with database.sessions() as session:
        changes = await expire_payments(session, utcnow())
        expired_ids = [expired.id for _, expired, _ in changes]
        promoted_ids = [item.id for _, _, promoted in changes for item in promoted]
        expired_rows = list(await session.scalars(
            select(Booking)
            .options(selectinload(Booking.user))
            .where(Booking.id.in_(expired_ids))
        )) if expired_ids else []
        promoted_rows = list(await session.scalars(
            select(Booking)
            .options(selectinload(Booking.user), selectinload(Booking.event))
            .where(Booking.id.in_(promoted_ids))
        )) if promoted_ids else []
        for booking in expired_rows:
            try:
                await bot.send_message(
                    booking.user.telegram_id,
                    "⌛ Время оплаты истекло, поэтому место передано следующему участнику. "
                    "Вы сможете забронировать другое занятие в меню.",
                )
            except Exception:
                logger.exception("Could not notify expired booking %s", booking.id)
        for booking in promoted_rows:
            try:
                await bot.send_message(
                    booking.user.telegram_id,
                    "🎉 <b>Для вас освободилось место!</b>\n\n"
                    f"Оплатите его до {dt_text(booking.payment_deadline, settings.tz)}.",
                )
                await send_invoice(bot, booking.user.telegram_id, booking, settings, session)
            except Exception:
                logger.exception("Could not notify promoted booking %s", booking.id)


async def alert_admins(bot: Bot, database: Database, settings: Settings) -> None:
    async with database.sessions() as session:
        events = list(await session.scalars(
            select(Event)
            .where(
                Event.status == EventStatus.PRELIMINARY,
                Event.confirm_at <= utcnow(),
                Event.admin_alert_sent.is_(False),
            )
            .with_for_update()
        ))
        for event in events:
            delivered = False
            for admin_id in settings.admin_ids:
                try:
                    await bot.send_message(
                        admin_id,
                        "⚠️ <b>Пора проверить прогноз</b>\n\n"
                        + event_card(event, settings.tz)
                        + "\n\nПодтвердите или отмените занятие в панели администратора.",
                    )
                    delivered = True
                except Exception:
                    logger.exception("Could not alert admin %s", admin_id)
            event.admin_alert_sent = delivered
        await session.commit()


async def send_day_reminders(bot: Bot, database: Database, settings: Settings) -> None:
    now = utcnow()
    local_today = now.replace(tzinfo=ZoneInfo("UTC")).astimezone(settings.tz).date()
    async with database.sessions() as session:
        rows = await session.execute(
            select(Booking, Event, User)
            .join(Event, Event.id == Booking.event_id)
            .join(User, User.id == Booking.user_id)
            .where(
                Booking.status == BookingStatus.PAID,
                Booking.reminded.is_(False),
                Event.status == EventStatus.CONFIRMED,
                Event.starts_at > now,
            )
        )
        for booking, event, user in rows.all():
            local_start = event.starts_at.replace(tzinfo=ZoneInfo("UTC")).astimezone(settings.tz)
            hours_left = (event.starts_at - now).total_seconds() / 3600
            if local_start.date() != local_today or hours_left > settings.reminder_hours_before:
                continue
            try:
                await bot.send_message(
                    user.telegram_id,
                    reminder_text(event, settings.tz),
                    disable_web_page_preview=True,
                )
                booking.reminded = True
            except Exception:
                logger.exception("Could not remind booking %s", booking.id)
        await session.commit()


async def scheduler_loop(bot: Bot, database: Database, settings: Settings) -> None:
    while True:
        try:
            await process_expired_payments(bot, database, settings)
            await alert_admins(bot, database, settings)
            await send_day_reminders(bot, database, settings)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Scheduler iteration failed")
        await asyncio.sleep(settings.scheduler_interval_seconds)

