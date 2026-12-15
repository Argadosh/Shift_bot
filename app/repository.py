"""
Репозиторий — прослойка между бизнес-логикой и хранилищем.
"""
from __future__ import annotations


class ShiftError(Exception):
    """Ошибка бизнес-правила (например, 'смена уже открыта')."""
    pass
