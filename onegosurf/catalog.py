from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class CatalogItem:
    code: str
    title: str
    price_minor: int
    short_title: str
    is_bundle: bool = False


@dataclass(frozen=True)
class ScheduledService:
    source_key: str
    title: str
    starts_local: datetime
    location: str
    price_minor: int
    route_url: str


RENTAL_ITEMS: dict[str, CatalogItem] = {
    "soft_board": CatalogItem("soft_board", "Доска софт", 150_000, "Софт-доска · 1 500 ₽"),
    "hard_board": CatalogItem("hard_board", "Доска хард", 190_000, "Хард-доска · 1 900 ₽"),
    "wet_hood": CatalogItem(
        "wet_hood", "Гидрокостюм 5 мм с капюшоном", 180_000, "Гидрик 5 мм + капюшон · 1 800 ₽"
    ),
    "wet_nohood": CatalogItem(
        "wet_nohood", "Гидрокостюм 5 мм без капюшона", 150_000, "Гидрик 5 мм без капюшона · 1 500 ₽"
    ),
    "wet_new": CatalogItem(
        "wet_new", "Гидрокостюм 5/6 мм с капюшоном NEW", 250_000, "Гидрик 5/6 мм NEW · 2 500 ₽"
    ),
    "accessories": CatalogItem(
        "accessories", "Боты, шлем, перчатки и лиш", 40_000, "Аксессуары · 400 ₽ / 300 ₽"
    ),
    "winter_5": CatalogItem(
        "winter_5",
        "Полный зимний комплект: доска + гидрокостюм 5 мм",
        320_000,
        "Комплект 5 мм · 3 200 ₽",
        is_bundle=True,
    ),
    "winter_6": CatalogItem(
        "winter_6",
        "Полный зимний комплект: доска + гидрокостюм 6 мм NEW",
        400_000,
        "Комплект 6 мм NEW · 4 000 ₽",
        is_bundle=True,
    ),
}

BOARD_OR_WET_CODES = {"soft_board", "hard_board", "wet_hood", "wet_nohood", "wet_new"}
BUNDLE_CODES = {code for code, item in RENTAL_ITEMS.items() if item.is_bundle}


def _may_schedule(day: int) -> list[ScheduledService]:
    date_prefix = f"2027-05-{day:02d}"
    return [
        ScheduledService(
            f"site:{date_prefix}:0600:centre",
            "SUP · Утро в центре",
            datetime(2027, 5, day, 6, 0),
            "Миллионная улица, 1",
            300_000,
            "https://onegosurf.ru/supcentr",
        ),
        ScheduledService(
            f"site:{date_prefix}:1100:oredezh",
            "SUP-тур · Оредеж",
            datetime(2027, 5, day, 11, 0),
            "Сиверская ГЭС",
            350_000,
            "https://onegosurf.ru/oredez-sup-tur",
        ),
        ScheduledService(
            f"site:{date_prefix}:1100:kamenny",
            "SUP · Каменный остров",
            datetime(2027, 5, day, 11, 0),
            "Набережная реки Крестовки",
            250_000,
            "https://onegosurf.ru/supkrestovski",
        ),
        ScheduledService(
            f"site:{date_prefix}:1300:kamenny",
            "SUP · Каменный остров",
            datetime(2027, 5, day, 13, 0),
            "Набережная реки Крестовки",
            250_000,
            "https://onegosurf.ru/supkrestovski",
        ),
        ScheduledService(
            f"site:{date_prefix}:1930:kamenny",
            "SUP · Каменный остров",
            datetime(2027, 5, day, 19, 30),
            "Набережная реки Крестовки",
            250_000,
            "https://onegosurf.ru/supkrestovski",
        ),
        ScheduledService(
            f"site:{date_prefix}:1930:lakhta",
            "SUP · Закат на Лахтинском разливе",
            datetime(2027, 5, day, 19, 30),
            "Богатырский проспект, 66",
            250_000,
            "https://onegosurf.ru/lahtasup",
        ),
    ]


SITE_SCHEDULE = [service for day in (1, 2, 3) for service in _may_schedule(day)]


SURF_PRICE_TEXT = """🏄‍♂️ <b>Серфинг и осенне-зимняя аренда</b>

Урок серфинга, 2 часа, всё оборудование включено — <b>5 500 ₽</b>

<b>Прокат:</b>
• Доска софт — <b>1 500 ₽</b>
• Доска хард — <b>1 900 ₽</b>
• Гидрокостюм 5 мм с капюшоном — <b>1 800 ₽</b>
• Гидрокостюм 5 мм без капюшона — <b>1 500 ₽</b>
• Гидрокостюм 5/6 мм с капюшоном NEW — <b>2 500 ₽</b>
• Боты, шлем, перчатки и лиш отдельно — <b>400 ₽</b>
• Аксессуары вместе с доской или гидриком — <b>300 ₽</b>

<b>Комплекты со скидкой:</b>
• Доска + гидрик 5 мм, боты, перчатки и шлем — <b>3 200 ₽</b>
• Доска + гидрик 6 мм NEW, боты и перчатки NEW — <b>4 000 ₽</b>

В холодный сезон рекомендуем тёплый гидрокостюм. На базе есть тёплое место для переодевания."""

SUP_PRICE_TEXT = """🏄 <b>SUP-прогулки</b>

• Каменный остров · 3,5–4 км · до 15 человек — <b>2 500 ₽</b>
• Утро в центре · старт в 06:00 · 4 км — <b>3 000 ₽</b>
• Лахтинский разлив · 2 часа — <b>2 500 ₽</b>
• Оредеж: Сиверский — Белогорка · 6,5 км — <b>3 500 ₽</b>
• Вуокса · 7 км · тур выходного дня — <b>5 500 ₽</b>
• Новая Голландия · 90 минут · 4 км — <b>3 000 ₽</b>
• Оредеж Лесной · 3 часа · 7 км — <b>4 000 ₽</b>
• Выборг · маршрут на весь день — <b>4 900 ₽</b>

В прогулки включены оборудование, инструктаж и сопровождение инструктора. Для бронирования требуется предоплата."""

POOL_PRICE_TEXT = """🏊 <b>Серфподготовка в бассейне</b>

• Разовое занятие — <b>2 500 ₽</b>
• Абонемент на 4 занятия — <b>8 000 ₽</b>

Занятия проходят дважды в неделю с ноября по май в бассейне ПГУПС у метро «Горьковская». Группы до 8 человек, оборудование предоставляется."""

CERTIFICATE_PRICE_TEXT = """🎁 <b>Подарочные сертификаты</b>

<b>Уроки серфинга:</b>
• 1 урок — 5 500 ₽
• 2 урока — 10 000 ₽
• 3 урока — 13 500 ₽
• 5 уроков — 20 000 ₽

• Сертификат на SUP-прогулку — от <b>2 500 ₽</b>
• SUP-прогулка для двоих — от <b>4 900 ₽</b>

Срок действия не ограничен. Электронный сертификат отправляется на почту, печатный можно забрать на Цветочной улице, 25."""


def effective_item_price(code: str, selected_codes: set[str]) -> int:
    item = RENTAL_ITEMS[code]
    if code == "accessories" and selected_codes & BOARD_OR_WET_CODES:
        return 30_000
    return item.price_minor

