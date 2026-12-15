"""
Терминальный "бот" — проигрывание сценариев без Telegram.

Запуск:  python main_terminal.py
Выход:   /exit  или Ctrl+C

Сценарии, которые можно проиграть:
    1. "адидас вход 1858.58"          — открыть смену, НЕТТО на входе
    2. "адидас выход 2000.00 чужие 5" — закрыть смену с долётом
    3. "/day"                         — итог за сегодня
    4. "/stats"                       — все смены (для отладки)
"""
from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

from app.db import init_db
from app.repository import ShiftError                # исключение берём из общего места
from app.repository_sqlite import SQLiteRepository   # ← новый репозиторий
from app.services.shifts import open_shift, close_shift
from app.services.reports import render_shift_report, render_day_report
from app.services.ocr import extract_stats


# Регулярки для парсинга ввода.
# re.IGNORECASE — регистронезависимо ("Адидас" == "адидас")
OPEN_RE = re.compile(
    r"^\s*(?P<account>.+?)\s+вход\s+"
    r"(?P<arg>.+?)"                                      # путь ИЛИ сумма
    r"(?:\s+подписки\s+(?P<subs>[\d.,]+))?\s*$",
    re.IGNORECASE,
)
CLOSE_RE = re.compile(
    r"^\s*(?P<account>.+?)\s+выход\s+"
    r"(?P<arg>.+?)"
    r"(?:\s+подписки\s+(?P<subs>[\d.,]+))?"
    r"(?:\s+чужие\s+(?P<dolet>[\d.,]+))?\s*$",
    re.IGNORECASE,
)


def parse_money(s: str) -> Decimal:
    """
    '1858.58' или '1858,58' или '1 858.58' -> Decimal('1858.58').
    Кидает ValueError если не число.
    """
    cleaned = s.replace(" ", "").replace(",", ".")
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        raise ValueError(f"Не число: {s!r}")


def normalize_account(s: str) -> str:
    """'Адидас' -> 'адидас'. Единый вид для поиска."""
    return s.strip().lower()

def looks_like_path(s: str) -> bool:
    """
    Простая эвристика: похоже ли на путь к файлу.
    Признаки: содержит / или \\, или оканчивается на .jpg/.jpeg/.png.
    """
    s = s.strip().strip('"').strip("'")
    if "/" in s or "\\" in s:
        return True
    return s.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))

def resolve_net_and_subs(
    arg: str, subs_arg: str | None
) -> tuple[Decimal, Decimal] | tuple[None, None]:
    """
    Принимает 'arg' из команды (число или путь) и опциональный 'подписки N'.

    Возвращает (net, subs) или (None, None) если надо запросить ручной ввод.

    Логика:
      - если arg — путь И существует файл → OCR, берём total_net + subscriptions_net
      - если arg — число → ручной режим, net = arg, subs = subs_arg или 0
      - если arg — путь И файла нет → (None, None) → ручной ввод
      - если OCR вернул None → (None, None) → ручной ввод
    """
    arg = arg.strip().strip('"').strip("'")

    # --- путь к файлу ---
    if looks_like_path(arg):
        from pathlib import Path
        if not Path(arg).exists():
            print(f"⚠️ Файл не найден: {arg}")
            return None, None

        stats = extract_stats(arg)
        if stats is None:
            print("⚠️ Не удалось распарсить скрин")
            return None, None

        for w in stats["warnings"]:
            print(f"⚠️ {w}")

        return stats["total_net"], stats["subscriptions_net"]

    # --- ручной ввод числом ---
    try:
        net = parse_money(arg)
        subs = parse_money(subs_arg) if subs_arg else Decimal("0")
        return net, subs
    except ValueError as e:
        print(f"❌ {e}")
        return None, None


def main() -> None:
    init_db()                       # создаём таблицы, если их нет
    repo = SQLiteRepository()       # данные теперь в файл

    # В терминале "группа" = 1, "сотрудник" = 100.
    # В Telegram это будут реальные chat_id и user_id из сообщения.
    GROUP_ID = 1
    EMPLOYEE_ID = 100
    PERCENT = 40

    print("=" * 60)
    print("Терминальный бот для смен.")
    print("Команды:")
    print("  адидас вход 1858.58")
    print("  адидас выход 2000.00 чужие 5")
    print("  адидас выход 2000.00         (без долёта)")
    print("  /day                          итог за сегодня")
    print("  /stats                        все смены (отладка)")
    print("  /exit")
    print("=" * 60)

    while True:
        try:
            line = input("\n> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nВыход.")
            break

        if not line:
            continue
        if line.lower() in ("/exit", "/quit", "exit", "quit"):
            print("Выход.")
            break

        # -------- /stats --------
        if line.lower() == "/stats":
            shifts = repo.all_shifts()
            if not shifts:
                print("Смен нет.")
                continue
            print(f"{'id':>3} {'account':<10} {'start':>10} {'end':>10} "
                f"{'dolet':>8} {'status':<7}")
            for s in shifts:
                print(f"{s.id:>3} {s.account:<10} "
                    f"{(s.start_net):>10} "
                    f"{(s.end_net if s.end_net is not None else '-'):>10} "
                    f"{(s.dolet_reported):>8} "
                    f"{s.status.value:<7}")
            continue

        # -------- /day --------
        if line.lower() == "/day":
            all_shifts = [s for s in repo.all_shifts()
                        if s.group_id == GROUP_ID
                        and s.employee_id == EMPLOYEE_ID
                        and s.end_net is not None]
            accruals_by_shift = {
                s.id: repo.get_accruals_to_shift(s.id) for s in all_shifts
            }
            from datetime import datetime
            print(render_day_report(
                employee_id=EMPLOYEE_ID,
                day=datetime.utcnow(),
                closed_shifts=all_shifts,
                accruals_by_shift=accruals_by_shift,
                percent=PERCENT,
            ))
            continue

        # -------- вход --------
        if (m := OPEN_RE.match(line)) is not None:
            account = normalize_account(m["account"])
            net, subs = resolve_net_and_subs(m["arg"], m["subs"])
            if net is None:
                print("❌ Введите НЕТТО и подписки вручную:")
                print(f"   {account} вход <нетто> подписки <сумма>")
                print(f"   Пример: {account} вход 204.80 подписки 2.80")
                continue
            try:
                shift = open_shift(
                    repo,
                    group_id=GROUP_ID,
                    account=account,
                    employee_id=EMPLOYEE_ID,
                    start_net=net,
                    start_subs_net=subs,
                )
                print(f"✅ Смена #{shift.id} на «{account}» открыта. "
                    f"НЕТТО: ${net:,.2f}, подписки: ${subs:,.2f}")
            except ShiftError as e:
                print(f"❌ {e}")
            continue

        # -------- выход --------
        if (m := CLOSE_RE.match(line)) is not None:
            account = normalize_account(m["account"])
            net, subs = resolve_net_and_subs(m["arg"], m["subs"])
            if net is None:
                print("❌ Введите НЕТТО и подписки вручную:")
                print(f"   {account} выход <нетто> подписки <сумма> [чужие <сумма>]")
                print(f"   Пример: {account} выход 343.80 подписки 3.80 чужие 10")
                continue
            try:
                dolet = parse_money(m["dolet"]) if m["dolet"] else Decimal("0")
            except ValueError as e:
                print(f"❌ {e}")
                continue

            try:
                closed, accrual = close_shift(
                    repo,
                    group_id=GROUP_ID,
                    account=account,
                    employee_id=EMPLOYEE_ID,
                    end_net=net,
                    end_subs_net=subs,
                    dolet_reported=dolet,
                )
            except ShiftError as e:
                print(f"❌ {e}")
                continue

            print()
            print(render_shift_report(closed, PERCENT))
            if accrual is not None:
                print(f"\n↪ Долёт ${accrual.amount:,.2f} начислен "
                    f"смене #{accrual.to_shift_id}.")
            continue

        # -------- не распознали --------
        print("❓ Не понял. Примеры:")
        print("   адидас вход 1858.58")
        print("   адидас выход 2000.00 чужие 5")
        print("   /day  |  /stats  |  /exit")


if __name__ == "__main__":
    main()