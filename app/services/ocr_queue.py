"""
Глобальная очередь для OCR.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

from app.services.ocr import extract_stats
from app.services.ocr_dolet import extract_dolet

async def ocr_extract_dolet(image_path):
    async with _ocr_lock:
        return await asyncio.to_thread(extract_dolet, image_path)

_ocr_lock = asyncio.Lock()

async def ocr_extract(image_path: Path | str) -> dict | None:
    async with _ocr_lock:
        return await asyncio.to_thread(extract_stats, image_path)