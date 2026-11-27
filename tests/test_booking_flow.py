from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from onegosurf.models import Base, Booking, BookingStatus, Event, EventStatus, User
from onegosurf.services import (
    booking_items,
    cancel_event,
    confirm_event,
    create_booking,
    expire_payments,
    toggle_booking_item,
)


async def make_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    return engine, sessions


async def seed_event(session, *, capacity: int = 2):
    admin = User(telegram_id=1, full_name="Admin", is_admin=True)
    users = [User(telegram_id=number, full_name=f"User {number}") for number in range(2, 6)]
    session.add_all([admin, *users])
    await session.flush()
    now = datetime.utcnow()
    event = Event(
        title="Test wave",
        starts_at=now + timedelta(days=3),
        confirm_at=now + timedelta(days=2),
        location="Beach",
        price_minor=10000,
        capacity=capacity,
        payment_window_minutes=120,
        status=EventStatus.PRELIMINARY,
        created_by=admin.id,
    )
    session.add(event)
    await session.commit()
    return event, users


async def test_capacity_confirmation_and_expiry_promote_waitlist() -> None:
    engine, sessions = await make_session()
    try:
        async with sessions() as session:
            event, users = await seed_event(session)
            first, _ = await create_booking(session, event.id, users[0].id, datetime.utcnow())
            second, _ = await create_booking(session, event.id, users[1].id, datetime.utcnow())
            waiting, _ = await create_booking(session, event.id, users[2].id, datetime.utcnow())
            assert [first.status, second.status, waiting.status] == [
                BookingStatus.RESERVED,
                BookingStatus.RESERVED,
                BookingStatus.WAITLIST,
            ]

            _, payable = await confirm_event(session, event.id, datetime.utcnow())
            assert len(payable) == 2
            payable[0].payment_deadline = datetime.utcnow() - timedelta(seconds=1)
            await session.commit()

            changes = await expire_payments(session, datetime.utcnow())
            assert len(changes) == 1
            statuses = list(await session.scalars(
                select(Booking.status).where(Booking.event_id == event.id)
            ))
            assert statuses.count(BookingStatus.EXPIRED) == 1
            assert statuses.count(BookingStatus.PAYMENT_PENDING) == 2
    finally:
        await engine.dispose()


async def test_same_user_cannot_double_book_and_cancel_grants_priority() -> None:
    engine, sessions = await make_session()
    try:
        async with sessions() as session:
            event, users = await seed_event(session)
            booking, created = await create_booking(session, event.id, users[0].id, datetime.utcnow())
            duplicate, created_again = await create_booking(
                session, event.id, users[0].id, datetime.utcnow()
            )
            assert created is True
            assert created_again is False
            assert duplicate.id == booking.id

            _, affected = await cancel_event(session, event.id)
            assert len(affected) == 1
            assert affected[0].priority_tokens == 1

            next_event = Event(
                title="Next wave",
                starts_at=datetime.utcnow() + timedelta(days=6),
                confirm_at=datetime.utcnow() + timedelta(days=5),
                location="Beach",
                price_minor=10000,
                capacity=2,
                payment_window_minutes=120,
                created_by=1,
            )
            session.add(next_event)
            await session.commit()
            priority_booking, _ = await create_booking(
                session, next_event.id, users[0].id, datetime.utcnow()
            )
            assert priority_booking.is_priority is True
            refreshed_user = await session.get(User, users[0].id)
            assert refreshed_user.priority_tokens == 0
    finally:
        await engine.dispose()


async def test_equipment_discount_and_bundle_exclusivity() -> None:
    engine, sessions = await make_session()
    try:
        async with sessions() as session:
            event, users = await seed_event(session)
            booking, _ = await create_booking(session, event.id, users[0].id, datetime.utcnow())

            await toggle_booking_item(session, booking.id, users[0].id, "soft_board")
            _, items = await toggle_booking_item(
                session, booking.id, users[0].id, "accessories"
            )
            prices = {item.product_code: item.price_minor for item in items}
            assert prices == {"soft_board": 150_000, "accessories": 30_000}

            _, items = await toggle_booking_item(
                session, booking.id, users[0].id, "winter_6"
            )
            assert [(item.product_code, item.price_minor) for item in items] == [
                ("winter_6", 400_000)
            ]

            await toggle_booking_item(session, booking.id, users[0].id, "winter_6")
            assert await booking_items(session, booking.id) == []
    finally:
        await engine.dispose()

