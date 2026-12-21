"""
OCR для скринов смен.

Твоя логика:
  1. Кроп правой нижней четверти.
  2. Upscale 2x + unsharp masking.
  3. EasyOCR, удаление первого слова (языконезависимо),
     замена o/O -> 0, re.sub, срез первого символа, вставка точки.
  4. Возврат dict с total_net, total_gross, subscriptions_net, raw.
"""
from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import cv2
import easyocr
import re

_reader = easyocr.Reader(["en"], gpu=False)


def _parse_numbers(image_path: Path) -> list[Decimal] | None:
    img = cv2.imread(str(image_path))
    if img is None:
        return None

    h, w = img.shape[:2]
    x_start = int(w * 0.5)
    y_start = int(h * 0.5)
    cropped_img = img[y_start:h, x_start:w]

    cropped_img = cv2.resize(
        cropped_img, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC
    )
    gaussian = cv2.GaussianBlur(cropped_img, (0, 0), 3.0)
    sharpened = cv2.addWeighted(cropped_img, 1.5, gaussian, -0.5, 0)

    results = _reader.readtext(sharpened, detail=1)

    extracted: list[str] = []
    for (bbox, text, prob) in results:
        clean_text = text.strip()

        print("Нашли: ", clean_text)
        
        parts = clean_text.split(maxsplit=1)
        if len(parts) == 2:
            clean_text = parts[1]
            print("После удаления правой части: ", clean_text)

        clean_text = clean_text.replace('o', '0').replace('O', '0')
        print("После замены о на 0", clean_text)
        clean_text = re.sub(r'[^0-9$Ss]', '', clean_text)
        print("После удаления всех ненужных символов", clean_text)

        if re.search(r'\d', clean_text):
            clean_text = clean_text[1:]
            clean_text = clean_text[:-2] + '.' + clean_text[-2:]

            print("После добавления центов", clean_text)

            if len(clean_text) >= 3:
                extracted.append(clean_text)

    if not extracted:
        return None
    try:
        return [Decimal(s) for s in extracted]
    except Exception:
        return None


def extract_stats(image_path: Path | str) -> dict | None:
    """
    Возвращает dict или None.
    """
    numbers = _parse_numbers(Path(image_path))
    if numbers is None:
        return None

    if len(numbers) < 4 or len(numbers) % 2:
        return None

    gross_list = numbers[0::2]
    net_list = numbers[1::2]

    total_gross = gross_list[-1]
    total_net = net_list[-1]
    subscriptions_net = net_list[0]

    # Проверка суммы
    warnings: list[str] = []
    sum_gross = sum(gross_list[:-1], Decimal("0"))
    sum_net = sum(net_list[:-1], Decimal("0"))
    if abs(sum_gross - total_gross) > Decimal("0.02"):
        warnings.append(f"Сумма gross ({sum_gross}) ≠ итог ({total_gross})")
    if abs(sum_net - total_net) > Decimal("0.02"):
        warnings.append(f"Сумма net ({sum_net}) ≠ итог ({total_net})")

    return {
        "total_net": total_net,
        "total_gross": total_gross,
        "subscriptions_net": subscriptions_net,
        "warnings": warnings,
        "raw": [str(x) for x in numbers],
    }