from __future__ import annotations

from datetime import datetime, timedelta

from aiogram.types import User as TelegramUser
from sqlalchemy import case, delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from .catalog import BUNDLE_CODES, RENTAL_ITEMS, effective_item_price
from .models import Booking, BookingItem, BookingStatus, Event, EventStatus, Trainer, User


ACTIVE_BOOKING_STATUSES = (
    BookingStatus.RESERVED,
    BookingStatus.WAITLIST,
    BookingStatus.PAYMENT_PENDING,
    BookingStatus.PAID,
)


async def upsert_user(
    session: AsyncSession, tg_user: TelegramUser, admin_ids: tuple[int, ...]
) -> User:
    user = await session.scalar(select(User).where(User.telegram_id == tg_user.id))
    if user is None:
        user = User(
            telegram_id=tg_user.id,
            username=tg_user.username,
            full_name=tg_user.full_name,
            is_admin=tg_user.id in admin_ids,
        )
        session.add(user)
    else:
        user.username = tg_user.username
        user.full_name = tg_user.full_name
        user.is_admin = tg_user.id in admin_ids
    await session.commit()
    return user


async def upcoming_events(session: AsyncSession, now: datetime) -> list[Event]:
    result = await session.scalars(
        select(Event)
        .where(
            Event.starts_at > now,
            Event.status.in_((EventStatus.PRELIMINARY, EventStatus.CONFIRMED)),
        )
        .order_by(Event.starts_at)
    )
    return list(result)


async def event_counts(session: AsyncSession, event_id: int) -> dict[BookingStatus, int]:
    rows = await session.execute(
        select(Booking.status, func.count(Booking.id))
        .where(Booking.event_id == event_id)
        .group_by(Booking.status)
    )
    counts = {status: 0 for status in BookingStatus}
    counts.update(dict(rows.all()))
    return counts


async def create_booking(
    session: AsyncSession, event_id: int, user_id: int, now: datetime
) -> tuple[Booking, bool]:
    """Create once and allocate under an event row lock (effective on PostgreSQL)."""
    event = await session.scalar(select(Event).where(Event.id == event_id).with_for_update())
    if event is None or event.starts_at <= now or event.status == EventStatus.CANCELLED:
        raise ValueError("event_unavailable")

    existing = await session.scalar(
        select(Booking).where(Booking.event_id == event_id, Booking.user_id == user_id)
    )
    if existing and existing.status in ACTIVE_BOOKING_STATUSES:
        return existing, False

    user = await session.get(User, user_id, with_for_update=True)
    priority = bool(user and user.priority_tokens > 0)
    if priority and user:
        user.priority_tokens -= 1

    if event.status == EventStatus.PRELIMINARY:
        occupied = await session.scalar(
            select(func.count(Booking.id)).where(
                Booking.event_id == event_id, Booking.status == BookingStatus.RESERVED
            )
        )
        status = BookingStatus.RESERVED if (occupied or 0) < event.capacity else BookingStatus.WAITLIST
    else:
        status = BookingStatus.WAITLIST

    if existing:
        existing.status = status
        existing.is_priority = priority
        existing.payment_deadline = None
        booking = existing
    else:
        booking = Booking(event_id=event_id, user_id=user_id, status=status, is_priority=priority)
        session.add(booking)

    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        booking = await session.scalar(
            select(Booking).where(Booking.event_id == event_id, Booking.user_id == user_id)
        )
        if booking is None:
            raise
        return booking, False
    await session.refresh(booking)
    return booking, True


async def waitlist_position(session: AsyncSession, booking: Booking) -> int:
    ahead = await session.scalar(
        select(func.count(Booking.id)).where(
            Booking.event_id == booking.event_id,
            Booking.status == BookingStatus.WAITLIST,
            (
                (Booking.is_priority.is_(True) & (booking.is_priority is False))
                | (
                    Booking.is_priority.is_(booking.is_priority)
                    & (Booking.created_at < booking.created_at)
                )
            ),
        )
    )
    return (ahead or 0) + 1


async def _next_waiting(session: AsyncSession, event_id: int, limit: int) -> list[Booking]:
    rows = await session.scalars(
        select(Booking)
        .where(Booking.event_id == event_id, Booking.status == BookingStatus.WAITLIST)
        .order_by(case((Booking.is_priority.is_(True), 0), else_=1), Booking.created_at)
        .limit(limit)
        .with_for_update()
    )
    return list(rows)


async def cancel_booking(
    session: AsyncSession, booking_id: str, user_id: int, now: datetime
) -> tuple[Booking, list[Booking]]:
    booking = await session.scalar(
        select(Booking)
        .where(Booking.id == booking_id, Booking.user_id == user_id)
        .with_for_update()
    )
    if booking is None or booking.status not in ACTIVE_BOOKING_STATUSES:
        raise ValueError("booking_unavailable")
    if booking.status == BookingStatus.PAID:
        raise ValueError("paid_booking")

    event = await session.get(Event, booking.event_id, with_for_update=True)
    previous = booking.status
    booking.status = BookingStatus.CANCELLED
    booking.payment_deadline = None
    promoted: list[Booking] = []

    if event and previous == BookingStatus.RESERVED:
        promoted = await _next_waiting(session, event.id, 1)
        for item in promoted:
            item.status = BookingStatus.RESERVED
    elif event and previous == BookingStatus.PAYMENT_PENDING:
        promoted = await promote_waitlist(session, event, now, limit=1, commit=False)

    await session.commit()
    return booking, promoted


async def confirm_event(
    session: AsyncSession, event_id: int, now: datetime
) -> tuple[Event, list[Booking]]:
    event = await session.get(Event, event_id, with_for_update=True)
    if event is None or event.status != EventStatus.PRELIMINARY:
        raise ValueError("event_unavailable")
    event.status = EventStatus.CONFIRMED
    deadline = now + timedelta(minutes=event.payment_window_minutes)
    rows = await session.scalars(
        select(Booking).where(
            Booking.event_id == event.id, Booking.status == BookingStatus.RESERVED
        )
    )
    bookings = list(rows)
    for booking in bookings:
        booking.status = BookingStatus.PAYMENT_PENDING
        booking.payment_deadline = deadline
    await session.commit()
    return event, bookings


async def cancel_event(session: AsyncSession, event_id: int) -> tuple[Event, list[User]]:
    event = await session.get(Event, event_id, with_for_update=True)
    if event is None or event.status == EventStatus.CANCELLED:
        raise ValueError("event_unavailable")
    rows = await session.execute(
        select(Booking, User)
        .join(User, User.id == Booking.user_id)
        .where(Booking.event_id == event.id, Booking.status.in_(ACTIVE_BOOKING_STATUSES))
        .with_for_update()
    )
    users: list[User] = []
    for booking, user in rows.all():
        booking.status = BookingStatus.CANCELLED
        booking.payment_deadline = None
        user.priority_tokens += 1
        users.append(user)
    event.status = EventStatus.CANCELLED
    await session.commit()
    return event, users


async def promote_waitlist(
    session: AsyncSession,
    event: Event,
    now: datetime,
    limit: int | None = None,
    *,
    commit: bool = True,
) -> list[Booking]:
    occupied = await session.scalar(
        select(func.count(Booking.id)).where(
            Booking.event_id == event.id,
            Booking.status.in_((BookingStatus.PAYMENT_PENDING, BookingStatus.PAID)),
        )
    )
    available = max(0, event.capacity - (occupied or 0))
    if limit is not None:
        available = min(available, limit)
    promoted = await _next_waiting(session, event.id, available)
    deadline = now + timedelta(minutes=event.payment_window_minutes)
    for booking in promoted:
        booking.status = BookingStatus.PAYMENT_PENDING
        booking.payment_deadline = deadline
    if commit:
        await session.commit()
    return promoted


async def expire_payments(
    session: AsyncSession, now: datetime
) -> list[tuple[Event, Booking, list[Booking]]]:
    event_ids = await session.scalars(
        select(Booking.event_id)
        .where(
            Booking.status == BookingStatus.PAYMENT_PENDING,
            Booking.payment_deadline <= now,
        )
        .distinct()
    )
    changes: list[tuple[Event, Booking, list[Booking]]] = []
    for event_id in list(event_ids):
        event = await session.get(Event, event_id, with_for_update=True)
        if event is None:
            continue
        expired_rows = await session.scalars(
            select(Booking).where(
                Booking.event_id == event_id,
                Booking.status == BookingStatus.PAYMENT_PENDING,
                Booking.payment_deadline <= now,
            )
        )
        expired = list(expired_rows)
        for booking in expired:
            booking.status = BookingStatus.EXPIRED
            booking.payment_deadline = None
        promoted = await promote_waitlist(session, event, now, limit=len(expired), commit=False)
        for index, booking in enumerate(expired):
            changes.append((event, booking, [promoted[index]] if index < len(promoted) else []))
    await session.commit()
    return changes


async def active_trainers(session: AsyncSession) -> list[Trainer]:
    return list(await session.scalars(select(Trainer).where(Trainer.active.is_(True))))


async def booking_items(session: AsyncSession, booking_id: str) -> list[BookingItem]:
    return list(await session.scalars(
        select(BookingItem)
        .where(BookingItem.booking_id == booking_id)
        .order_by(BookingItem.created_at)
    ))


async def toggle_booking_item(
    session: AsyncSession, booking_id: str, user_id: int, product_code: str
) -> tuple[Booking, list[BookingItem]]:
    if product_code not in RENTAL_ITEMS:
        raise ValueError("unknown_product")
    booking = await session.scalar(
        select(Booking)
        .where(Booking.id == booking_id, Booking.user_id == user_id)
        .with_for_update()
    )
    if booking is None or booking.status not in (
        BookingStatus.RESERVED,
        BookingStatus.WAITLIST,
        BookingStatus.PAYMENT_PENDING,
    ):
        raise ValueError("booking_unavailable")
    current = await booking_items(session, booking.id)
    by_code = {item.product_code: item for item in current}
    if product_code in by_code:
        await session.delete(by_code[product_code])
    else:
        if product_code in BUNDLE_CODES:
            await session.execute(delete(BookingItem).where(BookingItem.booking_id == booking.id))
        else:
            await session.execute(
                delete(BookingItem).where(
                    BookingItem.booking_id == booking.id,
                    BookingItem.product_code.in_(BUNDLE_CODES),
                )
            )
        product = RENTAL_ITEMS[product_code]
        session.add(BookingItem(
            booking_id=booking.id,
            product_code=product.code,
            title=product.title,
            price_minor=product.price_minor,
        ))
    await session.flush()
    current = await booking_items(session, booking.id)
    codes = {item.product_code for item in current}
    for item in current:
        item.price_minor = effective_item_price(item.product_code, codes)
    await session.commit()
    return booking, current


async def clear_booking_items(
    session: AsyncSession, booking_id: str, user_id: int
) -> Booking:
    booking = await session.scalar(
        select(Booking).where(Booking.id == booking_id, Booking.user_id == user_id)
    )
    if booking is None or booking.status == BookingStatus.PAID:
        raise ValueError("booking_unavailable")
    await session.execute(delete(BookingItem).where(BookingItem.booking_id == booking.id))
    await session.commit()
    return booking

