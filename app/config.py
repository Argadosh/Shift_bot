"""
Конфигурация бота. Читается из .env.
"""
import os
from pathlib import Path

from dotenv import load_dotenv
from datetime import datetime, timedelta, timezone

# Загружаем .env из корня проекта
load_dotenv(Path(__file__).parent.parent / ".env")

TELEGRAM_TOKEN: str = os.environ["TELEGRAM_TOKEN"]
SUPERADMIN_ID: int = int(os.environ["SUPERADMIN_ID"])

MSK = timezone(timedelta(hours=3))

def now_msk() -> datetime:
    return datetime.now(MSK).replace(tzinfo=None)