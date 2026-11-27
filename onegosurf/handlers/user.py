from __future__ import annotations

import asyncio
from contextlib import suppress
from datetime import datetime
from html import escape

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LabeledPrice,
    Message,
    PreCheckoutQuery,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ..catalog import (
    CERTIFICATE_PRICE_TEXT,
    POOL_PRICE_TEXT,
    SUP_PRICE_TEXT,
    SURF_PRICE_TEXT,
)
from ..config import Settings
from ..keyboards import (
    admin_booking_actions,
    booking_actions,
    equipment_menu,
    event_actions,
    main_menu,
    prices_menu,
)
from ..models import Booking, BookingStatus, Event, User
from ..notifications import notify_booking_chat
from ..presentation import STATUS_LABELS, dt_text, event_card
from ..services import (
    cancel_booking,
    booking_items,
    clear_booking_items,
    create_booking,
    event_counts,
    toggle_booking_item,
    upcoming_events,
    upsert_user,
    waitlist_position,
)

router = Router(name="user")


def utcnow() -> datetime:
    return datetime.utcnow()


async def current_user(session: AsyncSession, message_user, settings: Settings) -> User:
    return await upsert_user(session, message_user, settings.admin_ids)


async def load_upcoming_events(message: Message, session: AsyncSession) -> list[Event]:
    loading = await message.answer("🔎 Проверяем свободные места…")
    events = await upcoming_events(session, utcnow())
    await asyncio.sleep(0.7)
    with suppress(TelegramBadRequest):
        await loading.edit_text("📅 Ищем доступные даты…")
    await asyncio.sleep(0.6)
    with suppress(TelegramBadRequest):
        await loading.delete()
    return events


async def send_invoice(
    bot: Bot,
    chat_id: int,
    booking: Booking,
    settings: Settings,
    session: AsyncSession,
) -> bool:
    if not settings.payment_provider_token:
        await bot.send_message(
            chat_id,
            "Оплата пока не подключена. Администратор уже получил информацию — напишите нам через меню.",
        )
        return False
    event = booking.event
    items = await booking_items(session, booking.id)
    prices = [LabeledPrice(label="Занятие OneGoSurf", amount=event.price_minor)]
    prices.extend(
        LabeledPrice(label=item.title[:32], amount=item.price_minor) for item in items
    )
    await bot.send_invoice(
        chat_id=chat_id,
        title=event.title[:32],
        description=f"Занятие {dt_text(event.starts_at, settings.tz)} · {event.location}"[:255],
        payload=f"booking:{booking.id}",
        provider_token=settings.payment_provider_token,
        currency=event.currency,
        prices=prices,
        start_parameter=f"onegosurf-{booking.id}",
        protect_content=True,
    )
    return True


def equipment_summary(items, event_price_minor: int | None = None) -> str:
    if items:
        lines = [f"• {escape(item.title)} — <b>{item.price_minor / 100:,.0f} ₽</b>" for item in items]
        rental_total = sum(item.price_minor for item in items)
        lines.append(f"\nАренда: <b>{rental_total / 100:,.0f} ₽</b>")
    else:
        lines = ["Без дополнительной аренды"]
        rental_total = 0
    if event_price_minor is not None:
        lines.append(f"Итого с занятием: <b>{(event_price_minor + rental_total) / 100:,.0f} ₽</b>")
    return "\n".join(lines).replace(",", " ")


@router.message(CommandStart())
async def start(message: Message, session: AsyncSession, settings: Settings) -> None:
    user = await current_user(session, message.from_user, settings)
    await message.answer(
        "🌊 <b>OneGoSurf</b>\n\n"
        "Лови волну, а организацию мы возьмём на себя. Здесь можно выбрать занятие, "
        "забронировать место и оплатить его после подтверждения прогноза.",
        reply_markup=main_menu(user.is_admin),
    )


@router.message(Command("menu"))
async def menu(message: Message, session: AsyncSession, settings: Settings) -> None:
    user = await current_user(session, message.from_user, settings)
    await message.answer("Главное меню", reply_markup=main_menu(user.is_admin))


@router.message(F.text == "🌊 Ближайшие занятия")
async def events_list(message: Message, session: AsyncSession, settings: Settings) -> None:
    await current_user(session, message.from_user, settings)
    events = await load_upcoming_events(message, session)
    if not events:
        await message.answer("Пока нет открытых занятий. Мы сообщим, когда появится хорошая волна 🌊")
        return
    await message.answer("<b>Ближайшие занятия</b>\nПрогноз подтверждаем накануне.")
    for event in events:
        counts = await event_counts(session, event.id)
        occupied = counts[BookingStatus.RESERVED]
        if event.status.value == "confirmed":
            occupied = counts[BookingStatus.PAID] + counts[BookingStatus.PAYMENT_PENDING]
        await message.answer(
            event_card(event, settings.tz, event.capacity - occupied),
            reply_markup=event_actions(event.id, event.status),
        )


@router.message(F.text == "💰 Цены и услуги")
async def prices(message: Message) -> None:
    await message.answer(
        "💰 <b>Цены и услуги OneGoSurf</b>\n\n"
        "Выберите направление. Прайс уже заполнен — при бронировании экипировку можно "
        "добавить кнопками, итог рассчитается автоматически.",
        reply_markup=prices_menu(),
    )


@router.callback_query(F.data == "prices:surf")
async def prices_surf(callback: CallbackQuery) -> None:
    await callback.message.answer(SURF_PRICE_TEXT)
    await callback.answer()


@router.callback_query(F.data == "prices:sup")
async def prices_sup(callback: CallbackQuery) -> None:
    await callback.message.answer(SUP_PRICE_TEXT)
    await callback.answer()


@router.callback_query(F.data == "prices:pool")
async def prices_pool(callback: CallbackQuery) -> None:
    await callback.message.answer(POOL_PRICE_TEXT)
    await callback.answer()


@router.callback_query(F.data == "prices:certificates")
async def prices_certificates(callback: CallbackQuery) -> None:
    await callback.message.answer(CERTIFICATE_PRICE_TEXT)
    await callback.answer()


@router.message(F.text == "📅 Расписание")
async def schedule(message: Message) -> None:
    await message.answer(
        "📅 <b>Расписание OneGoSurf</b>\n\n"
        "SUP-сезон 2027 стартует 1 мая. На сайте опубликованы прогулки в центре, "
        "на Каменном острове, Лахтинском разливе и Оредеже.\n\n"
        "Сёрф-занятия появляются в боте только при наличии волны, а бассейн проходит "
        "дважды в неделю с ноября по май.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="Открыть расписание на сайте", url="https://onegosurf.ru/schedule")],
            [InlineKeyboardButton(text="🌊 Ближайшие занятия", callback_data="show:events")],
        ]),
    )


@router.callback_query(F.data == "show:events")
async def schedule_events(callback: CallbackQuery, session: AsyncSession, settings: Settings) -> None:
    events = await load_upcoming_events(callback.message, session)
    if not events:
        await callback.message.answer("Сейчас нет открытых занятий — ждём подходящую волну 🌊")
    for event in events:
        await callback.message.answer(
            event_card(event, settings.tz), reply_markup=event_actions(event.id, event.status)
        )
    await callback.answer()


@router.callback_query(F.data.startswith("book:"))
async def book(
    callback: CallbackQuery, session: AsyncSession, settings: Settings, bot: Bot
) -> None:
    user = await current_user(session, callback.from_user, settings)
    event_id = int(callback.data.split(":", 1)[1])
    try:
        booking, created = await create_booking(session, event_id, user.id, utcnow())
    except ValueError:
        await callback.answer("Занятие уже недоступно", show_alert=True)
        return
    if not created:
        await callback.answer("У вас уже есть бронь на это занятие", show_alert=True)
        return
    if booking.status == BookingStatus.RESERVED:
        text = (
            "✅ <b>Место за вами</b>\n\n"
            "Бронь бесплатная. После подтверждения волны пришлём счёт — его нужно будет "
            "оплатить в указанное время."
        )
    else:
        position = await waitlist_position(session, booking)
        priority = " Приоритет после прошлой отмены учтён." if booking.is_priority else ""
        text = f"⏳ <b>Вы в листе ожидания</b>\n\nТекущая позиция: {position}.{priority}"
    await callback.message.answer(text, reply_markup=booking_actions(booking.id, booking.status))
    await callback.message.answer(
        "🧤 <b>Нужна экипировка?</b>\n\n"
        "Можно выбрать отдельные позиции или комплект со скидкой. Если всё своё — нажмите "
        "«Без аренды».",
        reply_markup=equipment_menu(booking.id, set()),
    )
    event = await session.get(Event, event_id)
    if event:
        username = f"@{callback.from_user.username}" if callback.from_user.username else "без username"
        await notify_booking_chat(
            bot,
            settings,
            "🆕 <b>Новая заявка</b>\n\n"
            f"Клиент: <b>{escape(callback.from_user.full_name)}</b> ({escape(username)})\n"
            f"Telegram ID: <code>{callback.from_user.id}</code>\n"
            f"Занятие: <b>{escape(event.title)}</b>\n"
            f"Дата: {dt_text(event.starts_at, settings.tz)}\n"
            f"Статус: <b>{STATUS_LABELS[booking.status]}</b>",
            admin_booking_actions(booking.id, booking.status),
        )
    await callback.answer("Готово")


@router.callback_query(F.data.startswith("eqo:"))
async def equipment_open(
    callback: CallbackQuery, session: AsyncSession, settings: Settings
) -> None:
    user = await current_user(session, callback.from_user, settings)
    booking_id = callback.data.split(":", 1)[1]
    booking = await session.scalar(
        select(Booking).where(Booking.id == booking_id, Booking.user_id == user.id)
    )
    if booking is None or booking.status == BookingStatus.PAID:
        await callback.answer("Экипировку для этой заявки уже нельзя изменить", show_alert=True)
        return
    items = await booking_items(session, booking.id)
    await callback.message.answer(
        "🧤 <b>Экипировка и прокат</b>\n\n" + equipment_summary(items),
        reply_markup=equipment_menu(booking.id, {item.product_code for item in items}),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("eq:"))
async def equipment_toggle(
    callback: CallbackQuery, session: AsyncSession, settings: Settings
) -> None:
    user = await current_user(session, callback.from_user, settings)
    _, booking_id, product_code = callback.data.split(":", 2)
    try:
        booking, items = await toggle_booking_item(session, booking_id, user.id, product_code)
    except ValueError:
        await callback.answer("Не удалось изменить комплект", show_alert=True)
        return
    await callback.message.edit_text(
        "🧤 <b>Экипировка и прокат</b>\n\n" + equipment_summary(items),
        reply_markup=equipment_menu(booking.id, {item.product_code for item in items}),
    )
    await callback.answer("Состав обновлён")


@router.callback_query(F.data.startswith("eqc:"))
async def equipment_clear(
    callback: CallbackQuery, session: AsyncSession, settings: Settings
) -> None:
    user = await current_user(session, callback.from_user, settings)
    booking_id = callback.data.split(":", 1)[1]
    try:
        booking = await clear_booking_items(session, booking_id, user.id)
    except ValueError:
        await callback.answer("Экипировку уже нельзя изменить", show_alert=True)
        return
    await callback.message.edit_text(
        "🧤 <b>Экипировка и прокат</b>\n\nБез дополнительной аренды",
        reply_markup=equipment_menu(booking.id, set()),
    )
    await callback.answer("Выбрано: без аренды")


@router.callback_query(F.data.startswith("eqd:"))
async def equipment_done(
    callback: CallbackQuery,
    session: AsyncSession,
    settings: Settings,
    bot: Bot,
) -> None:
    user = await current_user(session, callback.from_user, settings)
    booking_id = callback.data.split(":", 1)[1]
    booking = await session.scalar(
        select(Booking)
        .options(selectinload(Booking.event))
        .where(Booking.id == booking_id, Booking.user_id == user.id)
    )
    if booking is None:
        await callback.answer("Заявка не найдена", show_alert=True)
        return
    items = await booking_items(session, booking.id)
    summary = equipment_summary(items, booking.event.price_minor)
    await callback.message.edit_text(
        "✅ <b>Комплект сохранён</b>\n\n" + summary,
        reply_markup=booking_actions(booking.id, booking.status),
    )
    await notify_booking_chat(
        bot,
        settings,
        "🧤 <b>Клиент выбрал экипировку</b>\n\n"
        f"Клиент: {escape(callback.from_user.full_name)}\n"
        f"Занятие: {escape(booking.event.title)}\n\n{summary}",
        admin_booking_actions(booking.id, booking.status),
    )
    await callback.answer("Выбор сохранён")


@router.message(F.text == "🎟 Мои бронирования")
async def my_bookings(message: Message, session: AsyncSession, settings: Settings) -> None:
    user = await current_user(session, message.from_user, settings)
    rows = await session.scalars(
        select(Booking)
        .options(selectinload(Booking.event), selectinload(Booking.items))
        .where(Booking.user_id == user.id, Booking.status.in_((
            BookingStatus.RESERVED,
            BookingStatus.PAYMENT_PENDING,
            BookingStatus.PAID,
        )))
        .order_by(Booking.created_at.desc())
    )
    bookings = list(rows)
    if not bookings:
        await message.answer("У вас пока нет активных бронирований.")
        return
    for booking in bookings:
        deadline = ""
        if booking.payment_deadline:
            deadline = f"\nОплатить до: <b>{dt_text(booking.payment_deadline, settings.tz)}</b>"
        await message.answer(
            f"{event_card(booking.event, settings.tz)}\n\n"
            f"Статус: <b>{STATUS_LABELS[booking.status]}</b>{deadline}\n\n"
            f"{equipment_summary(booking.items, booking.event.price_minor)}",
            reply_markup=booking_actions(booking.id, booking.status),
        )


@router.message(F.text == "⏳ Лист ожидания")
async def my_waitlist(message: Message, session: AsyncSession, settings: Settings) -> None:
    user = await current_user(session, message.from_user, settings)
    rows = await session.scalars(
        select(Booking)
        .options(selectinload(Booking.event), selectinload(Booking.items))
        .where(Booking.user_id == user.id, Booking.status == BookingStatus.WAITLIST)
        .order_by(Booking.created_at)
    )
    bookings = list(rows)
    if not bookings:
        await message.answer("Вы пока не состоите в листах ожидания.")
        return
    for booking in bookings:
        position = await waitlist_position(session, booking)
        await message.answer(
            f"{event_card(booking.event, settings.tz)}\n\nПозиция: <b>{position}</b>\n\n"
            f"{equipment_summary(booking.items, booking.event.price_minor)}",
            reply_markup=booking_actions(booking.id, booking.status),
        )


@router.callback_query(F.data.startswith("cancel_booking:"))
async def cancel_user_booking(
    callback: CallbackQuery, session: AsyncSession, settings: Settings, bot: Bot
) -> None:
    user = await current_user(session, callback.from_user, settings)
    booking_id = callback.data.split(":", 1)[1]
    try:
        cancelled, promoted = await cancel_booking(session, booking_id, user.id, utcnow())
    except ValueError as exc:
        if str(exc) == "paid_booking":
            await callback.answer("Для возврата оплаченной брони свяжитесь с нами", show_alert=True)
        else:
            await callback.answer("Эта бронь уже неактивна", show_alert=True)
        return
    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.message.answer("Бронь отменена. Спасибо, что предупредили 🤙")
    event = await session.get(Event, cancelled.event_id)
    await notify_booking_chat(
        bot,
        settings,
        "🚫 <b>Клиент отменил заявку</b>\n\n"
        f"Клиент: <b>{escape(callback.from_user.full_name)}</b>\n"
        f"Telegram ID: <code>{callback.from_user.id}</code>\n"
        + (f"Занятие: <b>{escape(event.title)}</b>" if event else ""),
    )
    for item in promoted:
        promoted_row = await session.scalar(
            select(Booking)
            .options(selectinload(Booking.event), selectinload(Booking.user))
            .where(Booking.id == item.id)
        )
        if promoted_row.status == BookingStatus.RESERVED:
            await bot.send_message(
                promoted_row.user.telegram_id,
                "🎉 Освободилось место — ваша бронь подтверждена предварительно.",
            )
        else:
            await bot.send_message(
                promoted_row.user.telegram_id,
                "🎉 Освободилось место! Оплатите его в течение указанного времени.",
            )
            await send_invoice(bot, promoted_row.user.telegram_id, promoted_row, settings, session)
    await callback.answer()


@router.callback_query(F.data.startswith("pay:"))
async def pay(callback: CallbackQuery, session: AsyncSession, settings: Settings, bot: Bot) -> None:
    booking_id = callback.data.split(":", 1)[1]
    booking = await session.scalar(
        select(Booking)
        .options(selectinload(Booking.event), selectinload(Booking.user))
        .where(Booking.id == booking_id)
    )
    if (
        booking is None
        or booking.user.telegram_id != callback.from_user.id
        or booking.status != BookingStatus.PAYMENT_PENDING
        or booking.payment_deadline is None
        or booking.payment_deadline <= utcnow()
    ):
        await callback.answer("Счёт уже недоступен", show_alert=True)
        return
    await send_invoice(bot, callback.from_user.id, booking, settings, session)
    await callback.answer()


@router.pre_checkout_query()
async def pre_checkout(query: PreCheckoutQuery, session: AsyncSession) -> None:
    payload = query.invoice_payload
    if not payload.startswith("booking:"):
        await query.answer(ok=False, error_message="Некорректный счёт")
        return
    booking = await session.scalar(
        select(Booking).options(selectinload(Booking.event)).where(Booking.id == payload.split(":", 1)[1])
    )
    valid = bool(
        booking
        and booking.status == BookingStatus.PAYMENT_PENDING
        and booking.payment_deadline
        and booking.payment_deadline > utcnow()
    )
    # telegram user id is checked below through the related local user in a separate query
    if valid and booking:
        owner = await session.get(User, booking.user_id)
        items = await booking_items(session, booking.id)
        expected_total = booking.event.price_minor + sum(item.price_minor for item in items)
        valid = bool(
            owner
            and owner.telegram_id == query.from_user.id
            and query.currency == booking.event.currency
            and query.total_amount == expected_total
        )
    await query.answer(ok=valid, error_message=None if valid else "Счёт истёк или уже оплачен")


@router.message(F.successful_payment)
async def payment_success(
    message: Message, session: AsyncSession, settings: Settings, bot: Bot
) -> None:
    payment = message.successful_payment
    if not payment.invoice_payload.startswith("booking:"):
        return
    booking = await session.scalar(
        select(Booking).options(selectinload(Booking.event)).where(
            Booking.id == payment.invoice_payload.split(":", 1)[1]
        ).with_for_update()
    )
    if booking is None:
        return
    if booking.status == BookingStatus.PAID:
        await message.answer("Платёж уже учтён ✅")
        return
    items = await booking_items(session, booking.id)
    expected_total = booking.event.price_minor + sum(item.price_minor for item in items)
    if payment.total_amount != expected_total or payment.currency != booking.event.currency:
        await message.answer("Не удалось сопоставить платёж. Администратор свяжется с вами.")
        return
    booking.status = BookingStatus.PAID
    booking.telegram_payment_charge_id = payment.telegram_payment_charge_id
    booking.provider_payment_charge_id = payment.provider_payment_charge_id
    await session.commit()
    await message.answer(
        "✅ <b>Оплата прошла</b>\n\nМесто подтверждено. В день занятия пришлём детали и маршрут."
    )
    await notify_booking_chat(
        bot,
        settings,
        "💳 <b>Получена оплата</b>\n\n"
        f"Клиент: <b>{escape(message.from_user.full_name)}</b>\n"
        f"Telegram ID: <code>{message.from_user.id}</code>\n"
        f"Занятие: <b>{escape(booking.event.title)}</b>\n"
        f"Сумма: {expected_total / 100:.2f} {booking.event.currency}",
    )


@router.message(F.text == "💬 Связаться с нами")
async def contact(message: Message, settings: Settings) -> None:
    username = settings.admin_username.lstrip("@")
    await message.answer(f'Напишите администратору: <a href="https://t.me/{username}">@{username}</a>')

    toggle_booking_item,
