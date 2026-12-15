"""
Глобальная очередь для OCR.

Использование:
    from app.services.ocr_queue import ocr_extract
    result = await ocr_extract(path)
"""
from __future__ import annotations

import asyncio
from pathlib import Path

from app.services.ocr import extract_stats
from app.services.ocr_dolet import extract_dolet_amount

async def ocr_extract_dolet(image_path):
    async with _ocr_lock:
        return await asyncio.to_thread(extract_dolet_amount, image_path)

_ocr_lock = asyncio.Lock()


async def ocr_extract(image_path: Path | str) -> dict | None:
    """
    Безопасно вызвать extract_stats: гарантирует,
    что в один момент работает не больше одного OCR.
    """
    async with _ocr_lock:
        return await asyncio.to_thread(extract_stats, image_path)