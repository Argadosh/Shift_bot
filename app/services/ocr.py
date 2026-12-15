from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import cv2
import easyocr
import re

_reader = easyocr.Reader(["en"], gpu=False)


def _parse_numbers(image_path: Path) -> list[Decimal] | None:
    # --- ТВОЙ КОД: загрузка и обрезка ---
    img = cv2.imread(str(image_path))
    if img is None:
        return None

    height, width = img.shape[:2]
    x_start = int(width * 0.5)
    y_start = int(height * 0.5)
    cropped_img = img[y_start:height, x_start:width]

    cropped_img = cv2.resize(
        cropped_img, None, fx=1.5, fy=1.5, interpolation=cv2.INTER_CUBIC
    )
    gaussian = cv2.GaussianBlur(cropped_img, (0, 0), 3.0)
    sharpened = cv2.addWeighted(cropped_img, 1.5, gaussian, -0.5, 0)

    # --- Распознавание ---
    results = _reader.readtext(sharpened, detail=1)

    # --- Обработка результатов ---
    extracted: list[str] = []
    for (bbox, text, prob) in results:
        clean_text = text.strip()

        print(f"[OCR] Нашли: {text!r} (prob={prob:.2f})")

        parts = clean_text.split(maxsplit=1)
        if len(parts) == 2:
            clean_text = parts[1]
            print(f"[OCR] После взятия второго: {clean_text!r}")
        else:
            print(f"[OCR] Без пробела, оставляем: {clean_text!r}")

        clean_text = clean_text.replace('o', '0').replace('O', '0')
        print(f"[OCR] После замены o/O→0: {clean_text!r}")

        clean_text = re.sub(r'[^0-9$Ss]', '', clean_text)
        print(f"[OCR] После re.sub: {clean_text!r}")

        if re.search(r'\d', clean_text):
            clean_text = clean_text[1:]
            print(f"[OCR] После среза первого: {clean_text!r}")

            clean_text = clean_text[:-2] + '.' + clean_text[-2:]
            print(f"[OCR] После вставки точки: {clean_text!r}")

            if len(clean_text) >= 3:
                extracted.append(clean_text)
                print(f"[OCR] ✅ Добавлено: {clean_text}")
            else:
                print(f"[OCR] ❌ Слишком короткое: {clean_text}")
        else:
            print(f"[OCR] ❌ Нет цифр: {clean_text!r}")

    if not extracted:
        return None

    # Конвертация строк → Decimal. Если хоть одно не парсится — None.
    try:
        return [Decimal(s) for s in extracted]
    except Exception:
        return None


def extract_stats(image_path: Path | str) -> dict | None:
    """
    Главная функция для бота.

    Возвращает:
    {
        "total_net": Decimal,          # последнее число (ВСЕГО — чистый доход)
        "total_gross": Decimal,        # предпоследнее число (ВСЕГО — общий доход)
        "subscriptions_net": Decimal,  # первый элемент net-столбца (Подписки)
        "warnings": list[str],         # предупреждения (например, суммы не сошлись)
    }
    или None, если не удалось распарсить.

    Порядок в extracted: чередование gross, net, gross, net, ..., 
    последние два — общий gross, общий net.
    Значит: 
        чётные индексы (0, 2, 4, ...) — это gross
        нечётные (1, 3, 5, ...) — это net
    """
    numbers = _parse_numbers(Path(image_path))
    if numbers is None:
        return None

    # Нечётное количество — что-то потерялось при OCR, нельзя доверять
    if len(numbers) % 2 != 0:
        return None

    # Минимум: 6 строк * 2 + 2 (итого) = 14 чисел.
    # Если меньше — таблица не влезла или не распозналась.
    if len(numbers) < 4:
        return None

    gross_list = numbers[0::2]   # чётные индексы
    net_list = numbers[1::2]     # нечётные индексы

    total_gross = gross_list[-1]
    total_net = net_list[-1]
    subscriptions_net = net_list[0]

    # Проверки: сумма строк должна равняться итогу
    warnings: list[str] = []
    sum_gross = sum(gross_list[:-1], Decimal("0"))
    sum_net = sum(net_list[:-1], Decimal("0"))

    if abs(sum_gross - total_gross) > Decimal("0.02"):
        warnings.append(
            f"Сумма gross ({sum_gross}) ≠ итог ({total_gross}) — возможна ошибка OCR"
        )
    if abs(sum_net - total_net) > Decimal("0.02"):
        warnings.append(
            f"Сумма net ({sum_net}) ≠ итог ({total_net}) — возможна ошибка OCR"
        )

    return {
        "total_net": total_net,
        "total_gross": total_gross,
        "subscriptions_net": subscriptions_net,
        "warnings": warnings,
        "raw": [str(x) for x in numbers],
    }