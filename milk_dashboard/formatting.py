from __future__ import annotations

from datetime import date, datetime


def format_number(value: float | int | None, decimals: int = 0) -> str:
    if value is None:
        return "—"
    text = f"{value:,.{decimals}f}"
    if decimals > 0:
        text = text.rstrip("0").rstrip(".")
    return text.replace(",", " ").replace(".", ",")


def _format_volume(value: float | int | None) -> str:
    if value is None:
        return "—"
    decimals = 0 if abs(value - round(value)) < 1e-9 else 1
    return format_number(value, decimals)


def format_liters(value: float | int | None) -> str:
    return f"{_format_volume(value)} л"


def format_money(value: float | int | None) -> str:
    return f"{format_number(value, 0)} ₽"


def format_price(value: float | int | None) -> str:
    return f"{format_number(value, 2)} ₽/л"


def format_fat(value: float | int | None) -> str:
    return f"{format_number(value, 2)} %"


def format_per_cow(value: float | int | None) -> str:
    return f"{format_number(value, 2)} л"


def format_cows(value: float | int | None) -> str:
    return f"{format_number(value, 1)} гол."


def format_date(value: date | datetime) -> str:
    return value.strftime("%d.%m.%Y")


def format_date_range(start: date | datetime, end: date | datetime) -> str:
    return f"{format_date(start)}–{format_date(end)}"


def format_datetime(value: datetime | None) -> str:
    if value is None:
        return "нет данных"
    if value.tzinfo is not None:
        value = value.astimezone()
    return value.strftime("%d.%m.%Y %H:%M")
