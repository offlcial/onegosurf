from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup

from .catalog import RENTAL_ITEMS
from .models import BookingStatus, EventStatus


def main_menu(is_admin: bool = False) -> ReplyKeyboardMarkup:
    rows = [
        [KeyboardButton(text="🌊 Ближайшие занятия")],
        [KeyboardButton(text="💰 Цены и услуги"), KeyboardButton(text="📅 Расписание")],
        [KeyboardButton(text="🎟 Мои бронирования"), KeyboardButton(text="⏳ Лист ожидания")],
        [KeyboardButton(text="💬 Связаться с нами")],
    ]
    if is_admin:
        rows.append([KeyboardButton(text="⚙️ Панель администратора")])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True, input_field_placeholder="Выберите действие")


def event_actions(event_id: int, status: EventStatus) -> InlineKeyboardMarkup:
    label = "Забронировать" if status == EventStatus.PRELIMINARY else "В лист ожидания"
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=f"🏄 {label}", callback_data=f"book:{event_id}")]]
    )


def booking_actions(booking_id: str, status: BookingStatus) -> InlineKeyboardMarkup | None:
    rows: list[list[InlineKeyboardButton]] = []
    if status in (
        BookingStatus.RESERVED,
        BookingStatus.WAITLIST,
        BookingStatus.PAYMENT_PENDING,
    ):
        rows.append([
            InlineKeyboardButton(text="🧤 Выбрать экипировку", callback_data=f"eqo:{booking_id}")
        ])
    if status == BookingStatus.PAYMENT_PENDING:
        rows.append([InlineKeyboardButton(text="💳 Оплатить", callback_data=f"pay:{booking_id}")])
    if status in (BookingStatus.RESERVED, BookingStatus.WAITLIST, BookingStatus.PAYMENT_PENDING):
        rows.append([InlineKeyboardButton(text="Отменить бронь", callback_data=f"cancel_booking:{booking_id}")])
    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None


def prices_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🏄‍♂️ Серфинг и прокат", callback_data="prices:surf")],
        [InlineKeyboardButton(text="🏄 SUP-прогулки", callback_data="prices:sup")],
        [InlineKeyboardButton(text="🏊 Подготовка в бассейне", callback_data="prices:pool")],
        [InlineKeyboardButton(text="🎁 Сертификаты", callback_data="prices:certificates")],
        [InlineKeyboardButton(text="🌐 Все услуги на сайте", url="https://onegosurf.ru/")],
    ])


def equipment_menu(booking_id: str, selected_codes: set[str]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for code, item in RENTAL_ITEMS.items():
        icon = "✅" if code in selected_codes else "◻️"
        rows.append([
            InlineKeyboardButton(
                text=f"{icon} {item.short_title}", callback_data=f"eq:{booking_id}:{code}"
            )
        ])
    rows.append([
        InlineKeyboardButton(text="Без аренды", callback_data=f"eqc:{booking_id}"),
        InlineKeyboardButton(text="Готово", callback_data=f"eqd:{booking_id}"),
    ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="➕ Создать занятие", callback_data="admin:create")],
            [InlineKeyboardButton(text="🌊 Управление занятиями", callback_data="admin:events")],
            [
                InlineKeyboardButton(text="📋 Заявки", callback_data="admin:bookings"),
                InlineKeyboardButton(text="👤 Клиенты", callback_data="admin:clients"),
            ],
            [InlineKeyboardButton(text="🏄 Тренеры", callback_data="admin:trainers")],
            [InlineKeyboardButton(text="📣 Рассылка", callback_data="admin:broadcast")],
        ]
    )


def admin_event_actions(event_id: int, status: EventStatus) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text="👥 Участники и оплаты", callback_data=f"admin:stats:{event_id}")]]
    if status in (EventStatus.PRELIMINARY, EventStatus.CONFIRMED):
        rows.append([InlineKeyboardButton(text="✏️ Редактировать", callback_data=f"admin:edit:{event_id}")])
    if status == EventStatus.PRELIMINARY:
        rows.append([InlineKeyboardButton(text="✅ Подтвердить", callback_data=f"admin:confirm:{event_id}")])
    if status in (EventStatus.PRELIMINARY, EventStatus.CONFIRMED):
        rows.append([InlineKeyboardButton(text="❌ Отменить", callback_data=f"admin:cancel:{event_id}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_booking_actions(booking_id: str, status: BookingStatus) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if status == BookingStatus.PAYMENT_PENDING:
        rows.append([
            InlineKeyboardButton(
                text="✅ Отметить оплаченной", callback_data=f"admin:booking_paid:{booking_id}"
            )
        ])
    if status in (
        BookingStatus.RESERVED,
        BookingStatus.WAITLIST,
        BookingStatus.PAYMENT_PENDING,
    ):
        rows.append([
            InlineKeyboardButton(
                text="❌ Отменить заявку", callback_data=f"admin:booking_cancel:{booking_id}"
            )
        ])
    rows.append([InlineKeyboardButton(text="⚙️ Открыть админку", callback_data="admin:bookings")])
    return InlineKeyboardMarkup(inline_keyboard=rows)

