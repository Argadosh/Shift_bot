"""
OCR для скринов смен.

Логика:
    1. Кроп правой нижней четверти.
    2. Несколько вариантов препроцессинга (разный размер + опциональная резкость).
    3. Для каждого варианта — EasyOCR, чистка токенов, проверка согласованности
        (сумма строк == итог по gross и по net).
    4. Первый успешный вариант — возвращаем.
    5. Если ни один не прошёл — возвращаем None (хендлер попросит ручной ввод).
"""
from __future__ import annotations

import logging
from decimal import Decimal
from pathlib import Path

import cv2
import easyocr
import re

_reader = easyocr.Reader(["en"], gpu=False)
log = logging.getLogger(__name__)

TOL = Decimal("0.02")

# Варианты препроцессинга: (целевая ширина, применять ли резкость)
VARIANTS = [
    (1400, False),
    (2000, False),
    (1000, False),
    (1400, True),
    (2000, True),
]


def _clean_token(text: str) -> str | None:
    """
    'Label $1,234.56' / '$ 12.34' / 'S12.34' -> '1234.56'.
    Удаляем первое слово (если есть), заменяем o/O->0,
    оставляем только цифры и $/s/S, срезаем первый символ (валюту),
    вставляем десятичную точку.
    """
    parts = text.strip().replace("o", "0").replace("O", "0").split()
    if not parts:
        return None

    token = parts[-1]  # подпись слева отбрасываем

    # '$ 12.34' -> '$12.34' (если $ отдельным токеном)
    if len(parts) >= 2 and parts[-2] in ("$", "s", "S", "5"):
        token = parts[-2] + token

    token = re.sub(r"[^0-9$sS]", "", token)
    if not re.search(r"\d", token):
        return None

    # Срезаем первый символ (валюту или то, что OCR за неё принял).
    # НО: только если он НЕ цифра — иначе съедим первую цифру числа.
    if token and not token[0].isdigit():
        token = token[1:]
    if len(token) < 3:
        return None

    return token[:-2] + "." + token[-2:]


def _read_numbers(img) -> list[Decimal] | None:
    results = _reader.readtext(img, detail=1)
    extracted: list[str] = []
    for _bbox, text, prob in results:
        cleaned = _clean_token(text)
        print(f"[OCR] {text!r} (p={prob:.2f}) -> {cleaned!r}")
        if cleaned:
            extracted.append(cleaned)

    if not extracted:
        return None
    try:
        return [Decimal(s) for s in extracted]
    except Exception:
        return None


def _is_consistent(nums: list[Decimal]) -> bool:
    """Сумма строк == итог по gross и по net."""
    if len(nums) < 4 or len(nums) % 2:
        return False
    gross, net = nums[0::2], nums[1::2]
    return (
        abs(sum(gross[:-1], Decimal("0")) - gross[-1]) <= TOL
        and abs(sum(net[:-1], Decimal("0")) - net[-1]) <= TOL
    )


def _variants(crop):
    """Генератор вариантов: (имя, изображение)."""
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    w = gray.shape[1]
    for target_w, sharpen in VARIANTS:
        scale = min(max(target_w / w, 1.0), 4.0)
        img = cv2.resize(gray, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        if sharpen:
            blur = cv2.GaussianBlur(img, (0, 0), 3.0)
            img = cv2.addWeighted(img, 1.5, blur, -0.5, 0)
        yield f"w{target_w}{'+sharp' if sharpen else ''}", img


def _parse_numbers(image_path: Path) -> list[Decimal] | None:
    img = cv2.imread(str(image_path))
    if img is None:
        return None

    h, w = img.shape[:2]
    crop = img[h // 2 :, w // 2 :]

    for name, variant in _variants(crop):
        nums = _read_numbers(variant)
        if nums is not None and _is_consistent(nums):
            print(f"[OCR] ✅ Вариант {name} прошёл проверку")
            return nums
        print(f"[OCR] ❌ Вариант {name} не прошёл ({nums})")

    print("[OCR] ⚠️ Ни один вариант не прошёл")
    return None


def extract_stats(image_path: Path | str) -> dict | None:
    """
    Возвращает dict или None (нужен ручной ввод).
    """
    numbers = _parse_numbers(Path(image_path))
    if numbers is None:
        return None

    gross_list, net_list = numbers[0::2], numbers[1::2]
    return {
        "total_net": net_list[-1],
        "total_gross": gross_list[-1],
        "subscriptions_net": net_list[0],
        # referrals / streams пока не определены — хендлер возьмёт 0
        "raw": [str(x) for x in numbers],
    }