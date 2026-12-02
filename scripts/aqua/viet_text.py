"""Shared canonical Vietnamese NFC diacritic detection & ASCII folding helpers."""
from __future__ import annotations

import re
import unicodedata

VIET_LOWER_CHARS = (
    "ăâđêôơư"
    "àáảãạằắẳẵặầấẩẫậ"
    "èéẻẽẹềếểễệ"
    "ìíỉĩị"
    "òóỏõọồốổỗộờớởỡợ"
    "ùúủũụừứửữự"
    "ỳýỷỹỵ"
)
VIET_UPPER_CHARS = (
    "ĂÂĐÊÔƠƯ"
    "ÀÁẢÃẠẰẮẲẴẶẦẤẨẪẬ"
    "ÈÉẺẼẸỀẾỂỄỆ"
    "ÌÍỈĨỊ"
    "ÒÓỎÕỌỒỐỔỖỘỜỚỞỠỢ"
    "ÙÚỦŨỤỪỨỬỮỰ"
    "ỲÝỶỸỴ"
)
VIET_DIACRITIC_CHARS = VIET_LOWER_CHARS + VIET_UPPER_CHARS  # 134 NFC chars
VIET_DIACRITIC_RE = re.compile(f"[{VIET_DIACRITIC_CHARS}]")
VIET_WORD_RE = re.compile(f"[0-9A-Za-z{VIET_DIACRITIC_CHARS}]+")


def has_vietnamese_diacritics(text: str) -> bool:
    """Return True if NFC-normalized text contains any Vietnamese diacritic character."""
    if not text:
        return False
    return bool(VIET_DIACRITIC_RE.search(unicodedata.normalize("NFC", str(text))))


def fold_ascii(text: str) -> str:
    """Normalize text to lowercase plain ASCII with whitespace collapsed."""
    norm = unicodedata.normalize("NFD", str(text or "").strip().lower())
    norm = re.sub(r"[\u0300-\u036f]", "", norm).replace("đ", "d")
    return re.sub(r"\s+", " ", norm)
