from __future__ import annotations

import logging

from aiogram import Bot
from aiogram.types import InlineKeyboardMarkup

from .config import Settings

logger = logging.getLogger(__name__)


async def notify_booking_chat(
    bot: Bot,
    settings: Settings,
    text: str,
    reply_markup: InlineKeyboardMarkup | None = None,
) -> bool:
    """Send an operational notification without breaking the user flow on Telegram errors."""
    if settings.booking_chat_id is None:
        return False
    try:
        await bot.send_message(
            settings.booking_chat_id,
            text,
            reply_markup=reply_markup,
            disable_web_page_preview=True,
        )
        return True
    except Exception:
        logger.exception("Could not notify booking chat %s", settings.booking_chat_id)
        return False
