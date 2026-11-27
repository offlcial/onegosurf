from __future__ import annotations

from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo

from .models import BookingStatus, Event, EventStatus


STATUS_LABELS = {
    BookingStatus.RESERVED: "место забронировано",
    BookingStatus.WAITLIST: "лист ожидания",
    BookingStatus.PAYMENT_PENDING: "ожидает оплаты",
    BookingStatus.PAID: "оплачено",
    BookingStatus.CANCELLED: "отменено",
    BookingStatus.EXPIRED: "время оплаты истекло",
}


def local_dt(value: datetime, tz: ZoneInfo) -> datetime:
    return value.replace(tzinfo=ZoneInfo("UTC")).astimezone(tz)


def dt_text(value: datetime, tz: ZoneInfo) -> str:
    return local_dt(value, tz).strftime("%d.%m.%Y · %H:%M")


def money(minor: int, currency: str) -> str:
    return f"{minor / 100:,.2f} {currency}".replace(",", " ")


def event_card(event: Event, tz: ZoneInfo, free_places: int | None = None) -> str:
    state = "Предварительно" if event.status == EventStatus.PRELIMINARY else "Подтверждено"
    places = f"\n🏄 Свободно мест: <b>{max(0, free_places)}</b>" if free_places is not None else ""
    return (
        f"🌊 <b>{escape(event.title)}</b>\n"
        f"{state}\n\n"
        f"🗓 {dt_text(event.starts_at, tz)}\n"
        f"📍 {escape(event.location)}\n"
        f"💳 {money(event.price_minor, event.currency)}"
        f"{places}"
    )


def reminder_text(event: Event, tz: ZoneInfo) -> str:
    route = f'\n🧭 <a href="{escape(event.route_url)}">Открыть маршрут</a>' if event.route_url else ""
    return (
        "🌊 <b>Сегодня встречаемся на волне!</b>\n\n"
        f"🕐 {dt_text(event.starts_at, tz)}\n"
        f"📍 {escape(event.location)}{route}\n\n"
        f"🎒 <b>Возьмите с собой:</b>\n{escape(event.checklist)}\n\n"
        "До встречи — OneGoSurf 🤙"
    )

