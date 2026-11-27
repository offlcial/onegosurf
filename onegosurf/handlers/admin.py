from __future__ import annotations

from datetime import datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from html import escape
from zoneinfo import ZoneInfo

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from ..config import Settings
from ..keyboards import admin_booking_actions, admin_event_actions, admin_menu
from ..models import Booking, BookingStatus, Event, Trainer, User
from ..notifications import notify_booking_chat
from ..presentation import STATUS_LABELS, dt_text, event_card
from ..services import (
    active_trainers,
    cancel_booking,
    cancel_event,
    confirm_event,
    event_counts,
    upcoming_events,
    upsert_user,
)
from .user import equipment_summary, send_invoice

router = Router(name="admin")


def utcnow() -> datetime:
    return datetime.utcnow()


def to_utc_naive(local_value: datetime, tz: ZoneInfo) -> datetime:
    return local_value.replace(tzinfo=tz).astimezone(ZoneInfo("UTC")).replace(tzinfo=None)


async def is_admin(telegram_id: int, settings: Settings) -> bool:
    return telegram_id in settings.admin_ids


class CreateEvent(StatesGroup):
    title = State()
    starts_at = State()
    location = State()
    route = State()
    price = State()
    capacity = State()
    payment_window = State()


class EditEvent(StatesGroup):
    value = State()


class AddTrainer(StatesGroup):
    value = State()


class Broadcast(StatesGroup):
    text = State()


@router.message(Command("admin"))
@router.message(F.text == "⚙️ Панель администратора")
async def panel(message: Message, settings: Settings) -> None:
    if not await is_admin(message.from_user.id, settings):
        return
    await message.answer("⚙️ <b>Панель администратора</b>", reply_markup=admin_menu())


@router.callback_query(F.data == "admin:bookings")
async def admin_bookings(
    callback: CallbackQuery, session: AsyncSession, settings: Settings
) -> None:
    if not await is_admin(callback.from_user.id, settings):
        await callback.answer("Нет доступа", show_alert=True)
        return
    rows = list(await session.scalars(
        select(Booking)
        .options(
            selectinload(Booking.user),
            selectinload(Booking.event),
            selectinload(Booking.items),
        )
        .where(Booking.status.in_((
            BookingStatus.RESERVED,
            BookingStatus.WAITLIST,
            BookingStatus.PAYMENT_PENDING,
            BookingStatus.PAID,
        )))
        .order_by(Booking.created_at.desc())
        .limit(50)
    ))
    if not rows:
        await callback.message.answer("📋 Активных заявок пока нет.")
        await callback.answer()
        return
    await callback.message.answer(
        f"📋 <b>Активные заявки: {len(rows)}</b>\n"
        "Ниже можно подтвердить ручную оплату или отменить заявку."
    )
    for booking in rows:
        username = f"@{booking.user.username}" if booking.user.username else "без username"
        deadline = (
            f"\nОплатить до: {dt_text(booking.payment_deadline, settings.tz)}"
            if booking.payment_deadline
            else ""
        )
        await callback.message.answer(
            f"<b>{escape(booking.user.full_name)}</b> · {escape(username)}\n"
            f"ID: <code>{booking.user.telegram_id}</code>\n"
            f"🌊 {escape(booking.event.title)}\n"
            f"🗓 {dt_text(booking.event.starts_at, settings.tz)}\n"
            f"Статус: <b>{STATUS_LABELS[booking.status]}</b>{deadline}\n\n"
            f"{equipment_summary(booking.items, booking.event.price_minor)}",
            reply_markup=admin_booking_actions(booking.id, booking.status),
        )
    await callback.answer()


@router.callback_query(F.data == "admin:clients")
async def admin_clients(
    callback: CallbackQuery, session: AsyncSession, settings: Settings
) -> None:
    if not await is_admin(callback.from_user.id, settings):
        await callback.answer("Нет доступа", show_alert=True)
        return
    result = await session.execute(
        select(User, func.count(Booking.id))
        .outerjoin(Booking, Booking.user_id == User.id)
        .where(User.is_admin.is_(False))
        .group_by(User.id)
        .order_by(User.created_at.desc())
        .limit(50)
    )
    clients = result.all()
    if not clients:
        await callback.message.answer("👤 Клиентов пока нет.")
        await callback.answer()
        return
    buttons = []
    for user, bookings_count in clients:
        label = f"{user.full_name[:24]} · {bookings_count} заявок"
        buttons.append([
            InlineKeyboardButton(text=label, callback_data=f"admin:client:{user.id}")
        ])
    buttons.append([InlineKeyboardButton(text="📋 Все заявки", callback_data="admin:bookings")])
    await callback.message.answer(
        f"👤 <b>Клиенты: {len(clients)}</b>\nВыберите клиента, чтобы открыть историю.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("admin:client:"))
async def admin_client_details(
    callback: CallbackQuery, session: AsyncSession, settings: Settings
) -> None:
    if not await is_admin(callback.from_user.id, settings):
        return
    user_id = int(callback.data.rsplit(":", 1)[1])
    user = await session.get(User, user_id)
    if user is None:
        await callback.answer("Клиент не найден", show_alert=True)
        return
    bookings = list(await session.scalars(
        select(Booking)
        .options(selectinload(Booking.event))
        .where(Booking.user_id == user.id)
        .order_by(Booking.created_at.desc())
        .limit(20)
    ))
    username = f"@{user.username}" if user.username else "без username"
    lines = [
        f"👤 <b>{escape(user.full_name)}</b>",
        f"Username: {escape(username)}",
        f"Telegram ID: <code>{user.telegram_id}</code>",
        f"Приоритетов: {user.priority_tokens}",
        "",
        "<b>Последние заявки:</b>",
    ]
    for booking in bookings:
        lines.append(
            f"• {dt_text(booking.event.starts_at, settings.tz)} — "
            f"{STATUS_LABELS[booking.status]}"
        )
    if not bookings:
        lines.append("Нет заявок")
    await callback.message.answer(
        "\n".join(lines),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="← К клиентам", callback_data="admin:clients")]
        ]),
    )
    await callback.answer()


@router.callback_query(F.data.startswith("admin:booking_paid:"))
async def admin_mark_booking_paid(
    callback: CallbackQuery, session: AsyncSession, settings: Settings, bot: Bot
) -> None:
    if not await is_admin(callback.from_user.id, settings):
        await callback.answer("Нет доступа", show_alert=True)
        return
    booking_id = callback.data.rsplit(":", 1)[1]
    booking = await session.scalar(
        select(Booking)
        .options(selectinload(Booking.user), selectinload(Booking.event))
        .where(Booking.id == booking_id)
        .with_for_update()
    )
    if booking is None or booking.status != BookingStatus.PAYMENT_PENDING:
        await callback.answer("Заявка уже обработана", show_alert=True)
        return
    booking.status = BookingStatus.PAID
    booking.payment_deadline = None
    booking.telegram_payment_charge_id = f"manual:{callback.from_user.id}:{booking.id}"
    await session.commit()
    await bot.send_message(
        booking.user.telegram_id,
        "✅ <b>Администратор подтвердил оплату</b>\n\n"
        f"Ваше место на «{escape(booking.event.title)}» подтверждено.",
    )
    await callback.message.edit_reply_markup(
        reply_markup=admin_booking_actions(booking.id, booking.status)
    )
    await notify_booking_chat(
        bot,
        settings,
        "✅ <b>Ручная оплата подтверждена</b>\n"
        f"Клиент: {escape(booking.user.full_name)}\n"
        f"Администратор: <code>{callback.from_user.id}</code>",
    )
    await callback.answer("Оплата подтверждена")


@router.callback_query(F.data.startswith("admin:booking_cancel:"))
async def admin_cancel_booking(
    callback: CallbackQuery, session: AsyncSession, settings: Settings, bot: Bot
) -> None:
    if not await is_admin(callback.from_user.id, settings):
        await callback.answer("Нет доступа", show_alert=True)
        return
    booking_id = callback.data.rsplit(":", 1)[1]
    booking = await session.scalar(
        select(Booking)
        .options(selectinload(Booking.user), selectinload(Booking.event))
        .where(Booking.id == booking_id)
    )
    if booking is None:
        await callback.answer("Заявка не найдена", show_alert=True)
        return
    try:
        _, promoted = await cancel_booking(
            session, booking.id, booking.user_id, utcnow()
        )
    except ValueError:
        await callback.answer("Эту заявку уже нельзя отменить", show_alert=True)
        return
    await bot.send_message(
        booking.user.telegram_id,
        "🚫 <b>Заявка отменена администратором</b>\n\n"
        f"Занятие: {escape(booking.event.title)}. По вопросам напишите нам через главное меню.",
    )
    await callback.message.edit_reply_markup(reply_markup=None)
    for item in promoted:
        promoted_booking = await session.scalar(
            select(Booking)
            .options(selectinload(Booking.user), selectinload(Booking.event))
            .where(Booking.id == item.id)
        )
        if promoted_booking.status == BookingStatus.PAYMENT_PENDING:
            await bot.send_message(
                promoted_booking.user.telegram_id,
                "🎉 Освободилось место! Оплатите его в течение указанного времени.",
            )
            await send_invoice(
                bot, promoted_booking.user.telegram_id, promoted_booking, settings, session
            )
        else:
            await bot.send_message(
                promoted_booking.user.telegram_id,
                "🎉 Освободилось место — предварительная бронь теперь за вами.",
            )
    await callback.answer("Заявка отменена")


@router.callback_query(F.data == "admin:create")
async def create_start(callback: CallbackQuery, state: FSMContext, settings: Settings) -> None:
    if not await is_admin(callback.from_user.id, settings):
        await callback.answer("Нет доступа", show_alert=True)
        return
    await state.clear()
    await state.set_state(CreateEvent.title)
    await callback.message.answer("Название занятия?\nНапример: <i>Утренняя сёрф-сессия</i>")
    await callback.answer()


@router.message(CreateEvent.title)
async def create_title(message: Message, state: FSMContext) -> None:
    if not message.text or len(message.text) > 255:
        await message.answer("Введите название до 255 символов.")
        return
    await state.update_data(title=message.text.strip())
    await state.set_state(CreateEvent.starts_at)
    await message.answer("Дата и время занятия в формате <b>ДД.ММ.ГГГГ ЧЧ:ММ</b>")


@router.message(CreateEvent.starts_at)
async def create_date(message: Message, state: FSMContext, settings: Settings) -> None:
    try:
        local_start = datetime.strptime(message.text.strip(), "%d.%m.%Y %H:%M")
        starts_at = to_utc_naive(local_start, settings.tz)
        if starts_at <= utcnow():
            raise ValueError
    except (ValueError, AttributeError):
        await message.answer("Не получилось распознать дату. Пример: <b>29.11.2026 08:00</b>")
        return
    await state.update_data(starts_at=starts_at.isoformat())
    await state.set_state(CreateEvent.location)
    await message.answer("Где встречаемся? Укажите понятное название места.")


@router.message(CreateEvent.location)
async def create_location(message: Message, state: FSMContext) -> None:
    if not message.text:
        await message.answer("Введите место встречи текстом.")
        return
    await state.update_data(location=message.text.strip())
    await state.set_state(CreateEvent.route)
    await message.answer("Ссылка на маршрут или геолокацию. Если её нет — отправьте <b>—</b>")


@router.message(CreateEvent.route)
async def create_route(message: Message, state: FSMContext) -> None:
    value = (message.text or "").strip()
    if value not in ("-", "—") and not value.startswith(("https://", "http://")):
        await message.answer("Нужна ссылка с https:// или символ —")
        return
    await state.update_data(route_url=None if value in ("-", "—") else value)
    await state.set_state(CreateEvent.price)
    await message.answer("Стоимость занятия (например, <b>1200</b> или <b>1200.50</b>)")


@router.message(CreateEvent.price)
async def create_price(message: Message, state: FSMContext, settings: Settings) -> None:
    try:
        price_minor = int(Decimal(message.text.replace(",", ".")) * 100)
        if price_minor <= 0:
            raise ValueError
    except (InvalidOperation, ValueError, AttributeError):
        await message.answer("Введите положительную стоимость числом.")
        return
    await state.update_data(price_minor=price_minor)
    await state.set_state(CreateEvent.capacity)
    await message.answer(f"Количество мест? По умолчанию — <b>{settings.default_capacity}</b>.")


@router.message(CreateEvent.capacity)
async def create_capacity(message: Message, state: FSMContext, settings: Settings) -> None:
    try:
        capacity = int(message.text)
        if not 1 <= capacity <= 100:
            raise ValueError
    except (ValueError, TypeError):
        await message.answer("Введите число от 1 до 100.")
        return
    await state.update_data(capacity=capacity)
    await state.set_state(CreateEvent.payment_window)
    await message.answer(
        f"Сколько часов дать на оплату? Рекомендуем <b>2–3</b>. "
        f"По умолчанию — {settings.default_payment_window_minutes // 60}."
    )


@router.message(CreateEvent.payment_window)
async def create_finish(
    message: Message,
    state: FSMContext,
    session: AsyncSession,
    settings: Settings,
    bot: Bot,
) -> None:
    try:
        hours = Decimal(message.text.replace(",", "."))
        minutes = int(hours * 60)
        if not 30 <= minutes <= 24 * 60:
            raise ValueError
    except (InvalidOperation, ValueError, AttributeError):
        await message.answer("Введите число от 0.5 до 24.")
        return
    data = await state.get_data()
    admin = await upsert_user(session, message.from_user, settings.admin_ids)
    starts_at = datetime.fromisoformat(data["starts_at"])
    local_start = starts_at.replace(tzinfo=ZoneInfo("UTC")).astimezone(settings.tz)
    confirm_local = datetime.combine(local_start.date() - timedelta(days=1), time(18, 0))
    event = Event(
        title=data["title"],
        starts_at=starts_at,
        confirm_at=to_utc_naive(confirm_local, settings.tz),
        location=data["location"],
        route_url=data["route_url"],
        price_minor=data["price_minor"],
        currency=settings.default_currency,
        capacity=data["capacity"],
        payment_window_minutes=minutes,
        created_by=admin.id,
    )
    session.add(event)
    await session.commit()
    await session.refresh(event)
    await state.clear()
    await message.answer(
        "✅ <b>Предварительное занятие создано</b>\n\n" + event_card(event, settings.tz),
        reply_markup=admin_event_actions(event.id, event.status),
    )
    for trainer in await active_trainers(session):
        try:
            await bot.send_message(
                trainer.telegram_id,
                "🌊 <b>Предварительное занятие OneGoSurf</b>\n\n" + event_card(event, settings.tz),
            )
        except Exception:
            pass


@router.callback_query(F.data == "admin:events")
async def admin_events(callback: CallbackQuery, session: AsyncSession, settings: Settings) -> None:
    if not await is_admin(callback.from_user.id, settings):
        return
    events = await upcoming_events(session, utcnow())
    if not events:
        await callback.message.answer("Нет активных занятий.")
    for event in events:
        await callback.message.answer(
            event_card(event, settings.tz), reply_markup=admin_event_actions(event.id, event.status)
        )
    await callback.answer()


@router.callback_query(F.data.startswith("admin:confirm:"))
async def admin_confirm(
    callback: CallbackQuery, session: AsyncSession, settings: Settings, bot: Bot
) -> None:
    if not await is_admin(callback.from_user.id, settings):
        return
    event_id = int(callback.data.rsplit(":", 1)[1])
    try:
        event, initial = await confirm_event(session, event_id, utcnow())
    except ValueError:
        await callback.answer("Занятие уже обработано", show_alert=True)
        return
    ids = [item.id for item in initial]
    bookings = list(await session.scalars(
        select(Booking)
        .options(selectinload(Booking.user), selectinload(Booking.event))
        .where(Booking.id.in_(ids))
    )) if ids else []
    for booking in bookings:
        try:
            await bot.send_message(
                booking.user.telegram_id,
                "✅ <b>Волна есть — занятие подтверждено!</b>\n"
                f"Оплатите место до {dt_text(booking.payment_deadline, settings.tz)}.",
            )
            await send_invoice(bot, booking.user.telegram_id, booking, settings, session)
        except Exception:
            pass
    await callback.message.answer(f"Занятие подтверждено. Счета отправлены: {len(bookings)}.")
    await callback.answer()


@router.callback_query(F.data.startswith("admin:cancel:"))
async def admin_cancel(
    callback: CallbackQuery, session: AsyncSession, settings: Settings, bot: Bot
) -> None:
    if not await is_admin(callback.from_user.id, settings):
        return
    event_id = int(callback.data.rsplit(":", 1)[1])
    try:
        event, users = await cancel_event(session, event_id)
    except ValueError:
        await callback.answer("Занятие уже отменено", show_alert=True)
        return
    for user in users:
        try:
            await bot.send_message(
                user.telegram_id,
                "🌊 <b>Занятие отменено</b>\n\n"
                f"{dt_text(event.starts_at, settings.tz)} волна не состоится. "
                "Ваш приоритет сохранён для следующего занятия. "
                "Если место было оплачено, администратор оформит возврат через платёжного провайдера.",
            )
        except Exception:
            pass
    await callback.message.answer(f"Занятие отменено. Уведомлено участников: {len(users)}.")
    await callback.answer()


@router.callback_query(F.data.startswith("admin:stats:"))
async def admin_stats(callback: CallbackQuery, session: AsyncSession, settings: Settings) -> None:
    if not await is_admin(callback.from_user.id, settings):
        return
    event_id = int(callback.data.rsplit(":", 1)[1])
    event = await session.get(Event, event_id)
    if event is None:
        await callback.answer("Занятие не найдено", show_alert=True)
        return
    counts = await event_counts(session, event_id)
    rows = await session.execute(
        select(Booking, User)
        .join(User, User.id == Booking.user_id)
        .where(Booking.event_id == event_id, Booking.status.in_((
            BookingStatus.RESERVED,
            BookingStatus.WAITLIST,
            BookingStatus.PAYMENT_PENDING,
            BookingStatus.PAID,
        )))
        .order_by(Booking.created_at)
    )
    lines = [
        f"👥 <b>{escape(event.title)}</b>",
        "",
        f"Забронировано: {counts[BookingStatus.RESERVED]}",
        f"Ожидают оплаты: {counts[BookingStatus.PAYMENT_PENDING]}",
        f"Оплачено: {counts[BookingStatus.PAID]}",
        f"Лист ожидания: {counts[BookingStatus.WAITLIST]}",
        "",
    ]
    for booking, user in rows.all():
        handle = f"@{user.username}" if user.username else str(user.telegram_id)
        lines.append(f"• {escape(user.full_name)} ({handle}) — {STATUS_LABELS[booking.status]}")
    text = "\n".join(lines)
    await callback.message.answer(text[:4096])
    await callback.answer()


@router.callback_query(F.data.startswith("admin:edit:"))
async def edit_start(
    callback: CallbackQuery, state: FSMContext, session: AsyncSession, settings: Settings
) -> None:
    if not await is_admin(callback.from_user.id, settings):
        return
    event_id = int(callback.data.rsplit(":", 1)[1])
    event = await session.get(Event, event_id)
    if event is None:
        return
    await state.set_state(EditEvent.value)
    await state.update_data(event_id=event_id)
    await callback.message.answer(
        "Отправьте новые данные одной строкой через <b>|</b>:\n"
        "<code>Название | ДД.ММ.ГГГГ ЧЧ:ММ | Место | ссылка или — | цена | места | часов на оплату</code>"
    )
    await callback.answer()


@router.message(EditEvent.value)
async def edit_finish(
    message: Message, state: FSMContext, session: AsyncSession, settings: Settings
) -> None:
    try:
        parts = [part.strip() for part in message.text.split("|")]
        if len(parts) != 7:
            raise ValueError
        local_start = datetime.strptime(parts[1], "%d.%m.%Y %H:%M")
        price_minor = int(Decimal(parts[4].replace(",", ".")) * 100)
        capacity = int(parts[5])
        window = int(Decimal(parts[6].replace(",", ".")) * 60)
        if price_minor <= 0 or not 1 <= capacity <= 100 or not 30 <= window <= 1440:
            raise ValueError
        if parts[3] not in ("-", "—") and not parts[3].startswith(("http://", "https://")):
            raise ValueError
    except (ValueError, InvalidOperation, AttributeError):
        await message.answer("Формат не распознан. Проверьте семь полей и разделители <b>|</b>.")
        return
    data = await state.get_data()
    event = await session.get(Event, data["event_id"], with_for_update=True)
    if event is None:
        await state.clear()
        return
    event.title = parts[0]
    event.starts_at = to_utc_naive(local_start, settings.tz)
    event.confirm_at = to_utc_naive(
        datetime.combine(local_start.date() - timedelta(days=1), time(18, 0)), settings.tz
    )
    event.location = parts[2]
    event.route_url = None if parts[3] in ("-", "—") else parts[3]
    event.price_minor = price_minor
    event.capacity = capacity
    event.payment_window_minutes = window
    await session.commit()
    await state.clear()
    await message.answer("✅ Данные занятия обновлены.\n\n" + event_card(event, settings.tz))


@router.callback_query(F.data == "admin:trainers")
async def trainers_panel(callback: CallbackQuery, session: AsyncSession, settings: Settings) -> None:
    if not await is_admin(callback.from_user.id, settings):
        return
    trainers = list(await session.scalars(select(Trainer).order_by(Trainer.name)))
    rows = [
        [InlineKeyboardButton(text="➕ Добавить тренера", callback_data="admin:trainer_add")]
    ]
    for trainer in trainers:
        icon = "✅" if trainer.active else "◻️"
        rows.append([
            InlineKeyboardButton(
                text=f"{icon} {trainer.name}", callback_data=f"admin:trainer_toggle:{trainer.id}"
            )
        ])
    await callback.message.answer(
        "🏄 <b>Тренеры</b>\nНажмите на имя, чтобы включить или выключить уведомления.",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )
    await callback.answer()


@router.callback_query(F.data == "admin:trainer_add")
async def trainer_add_start(callback: CallbackQuery, state: FSMContext, settings: Settings) -> None:
    if not await is_admin(callback.from_user.id, settings):
        return
    await state.set_state(AddTrainer.value)
    await callback.message.answer("Отправьте: <code>Telegram ID | Имя</code>")
    await callback.answer()


@router.message(AddTrainer.value)
async def trainer_add_finish(message: Message, state: FSMContext, session: AsyncSession) -> None:
    try:
        telegram_id_text, name = [part.strip() for part in message.text.split("|", 1)]
        telegram_id = int(telegram_id_text)
        if not name:
            raise ValueError
    except (ValueError, AttributeError):
        await message.answer("Пример: <code>123456789 | Алексей</code>")
        return
    trainer = await session.scalar(select(Trainer).where(Trainer.telegram_id == telegram_id))
    if trainer:
        trainer.name = name
        trainer.active = True
    else:
        session.add(Trainer(telegram_id=telegram_id, name=name))
    await session.commit()
    await state.clear()
    await message.answer("✅ Тренер добавлен и будет получать предварительные уведомления.")


@router.callback_query(F.data.startswith("admin:trainer_toggle:"))
async def trainer_toggle(callback: CallbackQuery, session: AsyncSession, settings: Settings) -> None:
    if not await is_admin(callback.from_user.id, settings):
        return
    trainer = await session.get(Trainer, int(callback.data.rsplit(":", 1)[1]))
    if trainer:
        trainer.active = not trainer.active
        await session.commit()
        await callback.answer("Статус изменён")


@router.callback_query(F.data == "admin:broadcast")
async def broadcast_start(callback: CallbackQuery, state: FSMContext, settings: Settings) -> None:
    if not await is_admin(callback.from_user.id, settings):
        return
    await state.set_state(Broadcast.text)
    await callback.message.answer("Отправьте текст рассылки. HTML-разметка поддерживается.")
    await callback.answer()


@router.message(Broadcast.text)
async def broadcast_finish(
    message: Message, state: FSMContext, session: AsyncSession, settings: Settings, bot: Bot
) -> None:
    if not await is_admin(message.from_user.id, settings) or not message.text:
        return
    telegram_ids = list(await session.scalars(select(User.telegram_id)))
    sent = 0
    for telegram_id in telegram_ids:
        try:
            await bot.send_message(telegram_id, message.text)
            sent += 1
        except Exception:
            pass
    await state.clear()
    await message.answer(f"Рассылка завершена: {sent} из {len(telegram_ids)}.")

