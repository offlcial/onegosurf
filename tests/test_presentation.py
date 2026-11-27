from datetime import datetime
from zoneinfo import ZoneInfo

from onegosurf.presentation import dt_text, money


def test_money_uses_minor_units() -> None:
    assert money(120050, "EGP") == "1 200.50 EGP"


def test_utc_datetime_is_rendered_in_local_timezone() -> None:
    value = datetime(2026, 11, 29, 6, 0)
    assert dt_text(value, ZoneInfo("Africa/Cairo")) == "29.11.2026 · 08:00"

