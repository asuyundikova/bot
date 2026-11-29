"""Телефоны: нормализация в цифры международного формата и ссылки wa.me."""
from __future__ import annotations

import re
from urllib.parse import quote

# Telegram не гарантирует работу очень длинных URL-кнопок; дальше — ссылка без текста
MAX_WA_URL = 2000

_PHONE_IN_TEXT = re.compile(r"(?:\+|00)?\d[\d\s().\-]{7,18}\d")


def normalize(raw: str | None, default_cc: str = "971") -> str:
    """'+971 50 123-45-67' -> '971501234567'. Пустая строка, если это не телефон."""
    if not raw:
        return ""
    digits = re.sub(r"\D", "", str(raw))
    if str(raw).strip().startswith("00"):
        digits = digits[2:]
    elif digits.startswith("00"):
        digits = digits[2:]
    if not digits:
        return ""
    explicit = str(raw).strip().startswith(("+", "00"))
    # Местный формат ОАЭ: 050 123 4567 / 50 123 4567 (только если код страны не указан явно)
    if default_cc == "971" and not explicit:
        if len(digits) == 10 and digits.startswith("05"):
            digits = "971" + digits[1:]
        elif len(digits) == 9 and digits.startswith("5"):
            digits = "971" + digits
    # Российский 8XXXXXXXXXX
    if len(digits) == 11 and digits.startswith("8") and not explicit:
        digits = "7" + digits[1:]
    if not (8 <= len(digits) <= 15):
        return ""
    return digits


def find_phone(text: str, default_cc: str = "971") -> str:
    for m in _PHONE_IN_TEXT.finditer(text or ""):
        p = normalize(m.group(0), default_cc)
        if p:
            return p
    return ""


def wa_link(phone: str, text: str = "") -> str:
    """Ссылка, открывающая чат в WhatsApp с уже вставленным текстом."""
    if not phone:
        return ""
    base = f"https://wa.me/{phone}"
    if not text:
        return base
    url = f"{base}?text={quote(text, safe='')}"
    return url if len(url) <= MAX_WA_URL else base
