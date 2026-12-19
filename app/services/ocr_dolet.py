"""
OCR для скринов долётов.

На скрине:
    count 0 -> дата (Nov 30, 2026)
    count 1 -> gross ($30.00)
    count 2 -> fee ($6.00)
    count 3 -> net ($24.00)
    count 4 -> (что-то, не нужно)
    count 5 -> время (19:46)

Возвращаем: дата+время (МСК) и сумма НЕТТО.
"""
from __future__ import annotations

import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

import cv2
import easyocr

from app.services.ocr import _reader

MONTHS = {
    "Jan": 1, "Feb": 2, "Mar": 3, "Apr": 4, "May": 5, "Jun": 6,
    "Jul": 7, "Aug": 8, "Sep": 9, "Oct": 10, "Nov": 11, "Dec": 12,
}

def replace_from_dict(text: str, mapping: dict[str, int]) -> str:
    for key, value in mapping.items():
        if key in text:
            return text.replace(key, str(value))
    return text


def _parse_date(text: str, time: str) -> datetime | None:
    date = text.strip().replace(",", " ").replace(".", " ")

    d = date.strip().replace(",", " ")
    d = replace_from_dict(d, MONTHS)

    result = d + ' ' + time
    try:
        return datetime.strptime(result, "%m %d %Y %H %M")
    except ValueError:
        return None


def _parse_time(text: str) -> str | None:
    time = text.strip().replace(".", " ").replace(":", " ").replace(",", " ")
    parts_t = time.split(maxsplit=1)
    h_str, m_str = parts_t[0], parts_t[1]
    if len(h_str) > 2:
        h_str = h_str[1:]
    h, m = int(h_str), int(m_str)
    if not (0 <= m < 60):
        return None
    if 0 <= h < 24:
        return h_str + ' ' + m_str

    h_fixed_str = (h_str.replace("7", "1"))
    h_fixed = int(h_fixed_str)
    if 0 <= h_fixed < 24:
        return h_fixed_str + ' ' + m_str

    return None


def _parse_money_token(text: str) -> Decimal | None:
    t = text.strip().replace("o", "0").replace("O", "0")
    t = re.sub(r"[^0-9$sS]", "", t)
    if not re.search(r"\d", t):
        return None

    # ВСЕГДА срезаем первый символ (валюту/то, что OCR за неё принял)
    t = t[1:]
    if len(t) < 3:
        return None

    # Вставляем точку перед последними двумя цифрами (если её нет)
    if "." not in t and "," not in t:
        t = t[:-2] + "." + t[-2:]
    else:
        t = t.replace(",", ".")

    try:
        return Decimal(t)
    except InvalidOperation:
        return None


def extract_dolet(image_path: Path | str) -> dict | None:
    """
    Возвращает {'dolet_date': datetime, 'amount': Decimal} или None.
    """
    try:
        img = cv2.imread(str(image_path))
        if img is None:
            return None

        h, w = img.shape[:2]
        cropped_img = img[:, :int(w * 0.4)]

        cropped_img = cv2.resize(
            cropped_img, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC
        )
        gaussian = cv2.GaussianBlur(cropped_img, (0, 0), 3.0)
        sharpened = cv2.addWeighted(cropped_img, 1.5, gaussian, -0.5, 0)

        cv2.imwrite("debug_dolet_processed.png", sharpened)

        results = _reader.readtext(sharpened, detail=1)

        items = [text.strip() for _, text, _ in results]

        # count 5 — время
        time_parts = _parse_time(items[4])
        if time_parts is None:
            return None

        date = _parse_date(items[0], time_parts)
        if date is None:
            return None

        # count 1, 2, 3 — gross, fee, net
        amounts: list[Decimal] = []
        for i in (1, 2, 3):
            amt = _parse_money_token(items[i])
            if amt is None:
                return None
            amounts.append(amt)

        gross, fee, net = amounts
        if abs((gross - fee) - net) > Decimal("0.02"):
            return None

        return {
            "dolet_date": date,
            "amount": net,
        }

    except Exception:
        return None