from __future__ import annotations

import itertools
import re
import statistics
from collections import Counter
from decimal import Decimal
from pathlib import Path

import cv2
import easyocr

_reader = easyocr.Reader(["en"], gpu=False)

# ----------------------------------------------------------------- настройки

DEBUG = True                    # печатать промежуточные результаты
MERGE_GAP = 0.6                 # зазор для склейки боксов, в долях высоты бокса

EXPECTED_COUNT = 14             # 6 строк + итог, по 2 числа (gross, net). None — не проверять
SUM_TOL = Decimal("0")          # допуск при сравнении суммы строк с итогом (на ваших скринах суммы точные)
RATIO_TOL = Decimal("0.05")     # допуск на |net - gross * комиссия| (подписки округляются)
COMMISSION_RATIO: Decimal | None = None   # напр. Decimal("0.80"); None — оценивать по скрину
RATIO_MIN = Decimal("0.50")     # правдоподобный диапазон net/gross (отсекает мусорные «комиссии»)
RATIO_MAX = Decimal("1.00")
STRICT_RATIO_CHECK = True       # быстрый путь тоже проверяет пары gross/net по комиссии
MAX_STRIP = 3                   # сколько первых символов максимум считаем мусором вместо '$'

# буква -> цифра (то, что EasyOCR реально путал на ваших скринах)
LETTER_TO_DIGIT = {"o": "0", "O": "0", "G": "6", "g": "6"}
# «прочитано -> могло быть на самом деле». Расширяйте по результатам бенчмарка.
CONFUSIONS = {"0": "9", "7": "1", "8": "6"}


def _dbg(*args) -> None:
    if DEBUG:
        print(*args)


# ------------------------------------------------------------ склейка боксов

def _merge_line_boxes(results) -> list[str]:
    items = []
    for bbox, text, _prob in results:
        xs = [p[0] for p in bbox]
        ys = [p[1] for p in bbox]
        items.append({
            "x0": min(xs), "x1": max(xs),
            "yc": (min(ys) + max(ys)) / 2,
            "h": max(ys) - min(ys),
            "text": text.strip(),
        })
    if not items:
        return []

    med_h = statistics.median(i["h"] for i in items)

    # 1) группируем по строкам
    items.sort(key=lambda i: i["yc"])
    lines: list[list[dict]] = []
    for it in items:
        if lines:
            line_y = sum(i["yc"] for i in lines[-1]) / len(lines[-1])
            if abs(it["yc"] - line_y) <= 0.5 * med_h:
                lines[-1].append(it)
                continue
        lines.append([it])

    # 2) внутри строки склеиваем соседей
    merged: list[str] = []
    for line in lines:
        line.sort(key=lambda i: i["x0"])
        cur = dict(line[0])
        for nxt in line[1:]:
            gap = nxt["x0"] - cur["x1"]
            # законченную сумму (...XX.XX) ни с чем не склеиваем,
            # иначе gross склеится с соседним net
            complete = re.search(r"\.\d{2}\s*$", cur["text"]) is not None

            if gap <= MERGE_GAP * med_h and not complete:
                sep = "" if cur["text"].endswith((",", ".")) else " "
                _dbg(f"Склеили: {cur['text']!r} + {nxt['text']!r}")
                cur["text"] = cur["text"] + sep + nxt["text"]
                cur["x1"] = max(cur["x1"], nxt["x1"])
            else:
                merged.append(cur["text"])
                cur = dict(nxt)
        merged.append(cur["text"])
    return merged


# ------------------------------------------------------------ разбор токена

def _strip_label(t: str) -> str:
    """'Gross $1,046.45' / 'HETTO 5837.75' / 'O6uuM 53,015.39' -> число без подписи."""
    parts = t.split(None, 1)
    if (
        len(parts) == 2
        and sum(c.isalpha() for c in parts[0]) >= 2
        and re.search(r"[\dOo]", parts[1])     # нули часто читаются как 'O': 'SO.OO'
    ):
        return parts[1]
    return t


_CUR_RE = re.compile(r"^[~|!I\s]*[$Ss]")


def _clean(text: str) -> tuple[str, bool]:
    """
    Возвращает (digits, has_cur):
      digits  — только цифры (o/O -> 0, G/g -> 6); последние 2 — центы;
      has_cur — токен начинается с символа валюты ($, S, s).
    Пробелы внутри числа ('45306. 80', '52, 314.43') не мешают.
    """
    t = _strip_label(text.strip())
    t = re.sub(r"([.,])\s+(?=\d)", r"\1", t)
    has_cur = bool(_CUR_RE.match(t))
    t = "".join(LETTER_TO_DIGIT.get(c, c) for c in t)
    return re.sub(r"\D", "", t), has_cur


_MONEY_LETTERS = set("SsoOGg")


def _keep_token(text: str) -> bool:
    """
    Токен похож на сумму? Нужно >= 3 цифр, и в нём не должно быть слов
    (подписи дат вида '19 Kek 26'). Буквы S/o/O/G/g допустимы — это «испорченные» $, 0, 6.
    """
    t = _strip_label(text.strip())
    stray = sum(1 for c in t if c.isalpha() and c not in _MONEY_LETTERS)
    if stray >= 2:
        return False
    return len(_clean(text)[0]) >= 3


def _to_decimal(s: str) -> Decimal:
    return Decimal(f"{s[:-2] or '0'}.{s[-2:]}")


def _plain_value(text: str) -> Decimal | None:
    """Быстрый путь: срезаем валюту (или то, что её заменило) и ставим точку."""
    digits, has_cur = _clean(text)
    s = digits[0 if has_cur else 1:]
    if len(s) < 2:
        return None
    return _to_decimal(s)


def _candidates(digits: str, has_cur: bool) -> list[tuple[Decimal, int]]:
    """Варианты значения: сколько первых символов было мусором. cost = отход от обычного."""
    default = 0 if has_cur else 1
    out = []
    for k in range(MAX_STRIP + 1):
        s = digits[k:]
        if len(s) < 3:
            break
        out.append((_to_decimal(s), abs(k - default)))
    return out


def _options(text: str) -> list[tuple[Decimal, int, int]]:
    """(значение, стоимость, число замен цифр)."""
    digits, has_cur = _clean(text)
    opts = [(v, c, 0) for v, c in _candidates(digits, has_cur)]
    for i, ch in enumerate(digits):
        if ch in CONFUSIONS:
            fixed = digits[:i] + CONFUSIONS[ch] + digits[i + 1:]
            opts += [(v, c + 2, 1) for v, c in _candidates(fixed, has_cur)]
    return opts


# ------------------------------------------------------------------- ремонт

def _estimate_ratio(pairs: list[tuple[str, str]]) -> Decimal | None:
    """Комиссия = net/gross. Каждая строка голосует за те отношения, которые возможны."""
    votes: Counter = Counter()
    for g_tok, n_tok in pairs:
        seen = set()
        for (g, cg, _), (n, cn, _) in itertools.product(_options(g_tok), _options(n_tok)):
            if cg + cn <= 1 and g > 0 and n > 0:
                r = (n / g).quantize(Decimal("0.01"))
                if RATIO_MIN <= r <= RATIO_MAX:
                    seen.add(r)
        votes.update(seen)
    if not votes:
        return None
    ranked = votes.most_common(2)
    best, cnt = ranked[0]
    if cnt < 2 or (len(ranked) > 1 and ranked[1][1] == cnt):
        return None
    return best


def _solve_row(g_tok: str, n_tok: str, ratio: Decimal):
    """Список лучших пар (gross, net), согласованных с комиссией (обычно одна)."""
    sols: dict[tuple[Decimal, Decimal], int] = {}
    for (g, cg, sg), (n, cn, sn) in itertools.product(_options(g_tok), _options(n_tok)):
        if sg + sn > 1:
            continue
        if abs(n - g * ratio) > RATIO_TOL:
            continue
        key = (g, n)
        cost = cg + cn
        if key not in sols or cost < sols[key]:
            sols[key] = cost
    if not sols:
        return None, "нет пары, согласованной с комиссией"
    best = min(sols.values())
    return [k for k, c in sols.items() if c == best], ""


def _plain_ratio_ok(gross: list[Decimal], net: list[Decimal]) -> bool:
    """Все ненулевые строки согласованы с одной комиссией (защита от «двух ошибок в сумме»)."""
    votes: Counter = Counter()
    for g, n in zip(gross, net):
        if g > 0 and n > 0:
            r = (n / g).quantize(Decimal("0.01"))
            if RATIO_MIN <= r <= RATIO_MAX:
                votes[r] += 1
    if not votes:
        # нет ни одной нормальной пары: допустимо только если везде нули
        return all(g == 0 and n == 0 for g, n in zip(gross, net))
    ratio = COMMISSION_RATIO or votes.most_common(1)[0][0]
    return all(abs(n - g * ratio) <= RATIO_TOL for g, n in zip(gross, net))


def _net_sum_ok(net: list[Decimal]) -> bool:
    return abs(sum(net[:-1], Decimal("0")) - net[-1]) <= SUM_TOL


def _repair(tokens: list[str]):
    """Возвращает ((gross, net), []) или (None, [причины])."""
    if EXPECTED_COUNT is None:
        if len(tokens) < 4 or len(tokens) % 2:
            return None, [f"Распознано {len(tokens)} чисел, нужно чётное количество ≥ 4"]
    elif len(tokens) != EXPECTED_COUNT:
        return None, [f"Распознано {len(tokens)} чисел вместо {EXPECTED_COUNT}"]

    pairs = list(zip(tokens[0::2], tokens[1::2]))
    ratio = COMMISSION_RATIO or _estimate_ratio(pairs)
    if ratio is None:
        return None, ["Не удалось определить комиссию по скрину"]
    _dbg(f"[ремонт] комиссия (net/gross) = {ratio}")

    row_options = []
    for i, (g_tok, n_tok) in enumerate(pairs, 1):
        res, why = _solve_row(g_tok, n_tok, ratio)
        if res is None:
            return None, [f"Строка {i}: {why} ({g_tok!r} / {n_tok!r})"]
        row_options.append(res)

    # Строка может иметь несколько равноценных вариантов (например, 514.00/411.20 и 14.00/11.20:
    # срезали 500 и 400, а комиссия та же). Выбираем тот набор, где сходится сумма net.
    combos = 1
    for r in row_options:
        combos *= len(r)
    if combos > 5000:
        return None, ["Слишком много неоднозначных строк"]

    good: dict[tuple, list[Decimal]] = {}
    first = None
    for combo in itertools.product(*row_options):
        net = [n for _, n in combo]
        if first is None:
            first = net
        if _net_sum_ok(net):
            good[tuple(net)] = [g for g, _ in combo]

    if not good:
        return None, [
            f"После ремонта сумма net ({sum(first[:-1], Decimal('0'))}) ≠ итог ({first[-1]})"
        ]
    if len(good) > 1:
        return None, ["Неоднозначно: несколько наборов чисел дают сходящуюся сумму"]
    net = list(next(iter(good)))
    return (good[tuple(net)], net), []


# --------------------------------------------------------------- основной путь

def stats_from_tokens(tokens: list[str]) -> dict:
    """Чистая логика без OCR: список текстов -> результат (удобно тестировать)."""
    warnings: list[str] = []
    method = None
    gross: list[Decimal] = []
    net: list[Decimal] = []

    # быстрый путь
    plain = [_plain_value(t) for t in tokens]
    plain_ok = None not in plain and (
        len(plain) == EXPECTED_COUNT
        if EXPECTED_COUNT is not None
        else len(plain) >= 4 and len(plain) % 2 == 0
    )
    if (
        plain_ok
        and _net_sum_ok(plain[1::2])
        and (not STRICT_RATIO_CHECK or _plain_ratio_ok(plain[0::2], plain[1::2]))
    ):
        gross, net, method = plain[0::2], plain[1::2], "plain"
    else:
        rep, why = _repair(tokens)
        if rep is not None:
            (gross, net), method = rep, "repaired"
            _dbg("[ремонт] значения подобраны: net =", [str(x) for x in net])
        else:
            warnings.extend(why)

    raw = [str(x) for x in plain] if None not in plain else list(tokens)

    if method is None:
        return {"warnings": warnings or ["Не удалось распознать скриншот"],
                "raw": raw, "method": None}

    result = {
        "total_net": net[-1],
        "total_gross": gross[-1],
        "subscriptions_net": net[0],
        "warnings": [],
        "raw": [str(x) for pair in zip(gross, net) for x in pair],
        "method": method,                    # "plain" | "repaired"
        "net_list": net,                     # для бенчмарка
        "gross_sum_ok": abs(sum(gross[:-1], Decimal("0")) - gross[-1]) <= SUM_TOL,
    }
    if len(net) == 7:                        # Подписки, Чаевые, Посты, Сообщения, Рефералы, Стримы, Итого
        result["referrals_net"] = net[4]
        result["streams_net"] = net[5]
    return result


def _ocr_tokens(image_path: Path) -> list[str] | None:
    img = cv2.imread(str(image_path))
    if img is None:
        return None

    h, w = img.shape[:2]
    cropped_img = img[int(h * 0.5):h, int(w * 0.5):w]

    cropped_img = cv2.resize(
        cropped_img, None, fx=2.0, fy=2.0, interpolation=cv2.INTER_CUBIC
    )
    gaussian = cv2.GaussianBlur(cropped_img, (0, 0), 3.0)
    sharpened = cv2.addWeighted(cropped_img, 1.5, gaussian, -0.5, 0)

    results = _reader.readtext(sharpened, detail=1)

    tokens = []
    for text in _merge_line_boxes(results):
        _dbg("Нашли:", text)
        if _keep_token(text):
            tokens.append(text)
        else:
            _dbg("  пропущено (не похоже на сумму):", text)
    return tokens


def extract_stats(image_path: Path | str) -> dict | None:
    """
    Возвращает dict. Если "warnings" не пустой — числам доверять нельзя
    (нужен ручной ввод). None — картинку не удалось прочитать.
    """
    tokens = _ocr_tokens(Path(image_path))
    if tokens is None:
        return None
    return stats_from_tokens(tokens)