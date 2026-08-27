"""Вспомогательные функции форматирования для печатных форм."""
from __future__ import annotations

import datetime as dt
from decimal import Decimal

MONTHS_NOMINATIVE = (
    "Январь", "Февраль", "Март", "Апрель", "Май", "Июнь",
    "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь",
)
MONTHS_GENITIVE = (
    "января", "февраля", "марта", "апреля", "мая", "июня",
    "июля", "августа", "сентября", "октября", "ноября", "декабря",
)


# Разряды разделяет неразрывный пробел: в квитанции и договоре сумма
# не должна переноситься по строкам.
THIN_SPACE = "\u00a0"


def money(value: Decimal | float | int | None) -> str:
    """«4\u00a0682,70» — денежный формат с неразрывным пробелом-разделителем."""
    if value is None:
        return "0,00"
    quantized = Decimal(value).quantize(Decimal("0.01"))
    sign = "−" if quantized < 0 else ""
    integer, _, fraction = f"{abs(quantized):.2f}".partition(".")
    groups = []
    while integer:
        groups.insert(0, integer[-3:])
        integer = integer[:-3]
    return f"{sign}{THIN_SPACE.join(groups)},{fraction}"


def date_ru(value: dt.date | None) -> str:
    """«27.08.2026»."""
    return value.strftime("%d.%m.%Y") if value else "—"


def date_long_ru(value: dt.date | None) -> str:
    """«27 августа 2026 г.» — для текста договора."""
    if not value:
        return "—"
    return f"{value.day} {MONTHS_GENITIVE[value.month - 1]} {value.year} г."


def period_ru(value: dt.date | None) -> str:
    """«Август 2026»."""
    if not value:
        return "—"
    return f"{MONTHS_NOMINATIVE[value.month - 1]} {value.year}"


def amount_in_words(value: Decimal) -> str:
    """Сумма прописью: «четыре тысячи шестьсот восемьдесят два рубля 70 коп.»"""
    value = Decimal(value).quantize(Decimal("0.01"))
    rubles = int(abs(value))
    kopecks = int((abs(value) - rubles) * 100)
    words = _int_to_words(rubles) or "ноль"
    return f"{words} {_plural(rubles, 'рубль', 'рубля', 'рублей')} {kopecks:02d} коп."


_ONES_M = ("", "один", "два", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять")
_ONES_F = ("", "одна", "две", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять")
_TEENS = (
    "десять", "одиннадцать", "двенадцать", "тринадцать", "четырнадцать",
    "пятнадцать", "шестнадцать", "семнадцать", "восемнадцать", "девятнадцать",
)
_TENS = (
    "", "", "двадцать", "тридцать", "сорок", "пятьдесят",
    "шестьдесят", "семьдесят", "восемьдесят", "девяносто",
)
_HUNDREDS = (
    "", "сто", "двести", "триста", "четыреста", "пятьсот",
    "шестьсот", "семьсот", "восемьсот", "девятьсот",
)


def _plural(number: int, one: str, few: str, many: str) -> str:
    number = abs(number) % 100
    if 11 <= number <= 14:
        return many
    number %= 10
    if number == 1:
        return one
    if 2 <= number <= 4:
        return few
    return many


def _triple_to_words(number: int, feminine: bool = False) -> list[str]:
    ones = _ONES_F if feminine else _ONES_M
    parts = []
    if number >= 100:
        parts.append(_HUNDREDS[number // 100])
        number %= 100
    if 10 <= number <= 19:
        parts.append(_TEENS[number - 10])
        return parts
    if number >= 20:
        parts.append(_TENS[number // 10])
        number %= 10
    if number:
        parts.append(ones[number])
    return parts


def _int_to_words(number: int) -> str:
    if number == 0:
        return ""
    groups = [
        (1_000_000_000, "миллиард", "миллиарда", "миллиардов", False),
        (1_000_000, "миллион", "миллиона", "миллионов", False),
        (1_000, "тысяча", "тысячи", "тысяч", True),
    ]
    parts: list[str] = []
    for factor, one, few, many, feminine in groups:
        count, number = divmod(number, factor)
        if count:
            parts.extend(_triple_to_words(count, feminine))
            parts.append(_plural(count, one, few, many))
    if number:
        parts.extend(_triple_to_words(number))
    return " ".join(p for p in parts if p)
