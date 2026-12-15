from __future__ import annotations

from decimal import Decimal, InvalidOperation
from pathlib import Path

import cv2
import re

from app.services.ocr import _reader


def _parse_numbers(image_path: Path) -> list[str] | None:

    img = cv2.imread(str(image_path))
    if img is None:
        return None

    h, w = img.shape[:2]
    cropped_img = img[:, :int(w * 0.5)]

    cropped_img = cv2.resize(
        cropped_img, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC
    )
    gaussian = cv2.GaussianBlur(cropped_img, (0, 0), 3.0)
    sharpened = cv2.addWeighted(cropped_img, 1.5, gaussian, -0.5, 0)

    results = _reader.readtext(sharpened, detail=1)

    extracted: list[str] = []
    count = 0
    for (bbox, text, prob) in results:
        clean_text = text.strip()

        if count > 1 and count < 5:
            clean_text = clean_text.replace('o', '0').replace('O', '0')
            clean_text = re.sub(r'[^0-9$Ss]', '', clean_text)

            if re.search(r'\d', clean_text):
                clean_text = clean_text[1:]
                clean_text = clean_text[:-2] + '.' + clean_text[-2:]

                if len(clean_text) >= 3:
                    extracted.append(clean_text)

        count += 1

    return extracted


def extract_dolet_amount(image_path: Path | str) -> Decimal | None:

    try:
        numbers = _parse_numbers(Path(image_path))
    except Exception:
        return None

    if numbers is None or len(numbers) < 3:
        return None

    try:
        a = Decimal(numbers[0])
        b = Decimal(numbers[1])
        c = Decimal(numbers[2])
    except InvalidOperation:
        return None

    # Проверка: a - b == c
    if abs((a - b) - c) > Decimal("0.02"):
        return None

    return c