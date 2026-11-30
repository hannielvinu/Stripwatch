"""Normalisation helpers shared by the parser, the matcher and the API.

Every function here is pure (no I/O) so it can be unit-tested and reused by the
AWS Lambda functions and the local tools alike.
"""
from __future__ import annotations

import re
import unicodedata

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
MONTHS.update({"sept": 9, "june": 6, "july": 7, "febr": 2})

# Characters a camera or a printer commonly confuses on strip foil.
CONFUSABLE = str.maketrans({"O": "0", "Q": "0", "D": "0", "I": "1", "L": "1", "Z": "2", "S": "5", "B": "8", "G": "6"})

_BATCH_PREFIX = re.compile(r"^(?:B\.?\s*NO\.?|BATCH\s*(?:NO\.?|NUMBER)?|LOT\s*(?:NO\.?)?|B\.N\.?)\s*[:.\-]?\s*", re.I)


def clean_text(s: str | None) -> str:
    """Collapse whitespace and strip control characters."""
    if not s:
        return ""
    s = unicodedata.normalize("NFKC", s)
    s = s.replace(" ", " ")
    return re.sub(r"\s+", " ", s).strip()


def norm_batch(raw: str | None) -> str:
    """Canonical batch key: upper case, label prefix removed, only letters and digits.

    'B.No.: mt-24e30' -> 'MT24E30'. Separators (space, '-', '/', '.') are dropped because
    the same batch is printed as 'MT-24E30' on the strip and 'MT 24E30' in some lists.
    """
    s = clean_text(raw).upper()
    s = _BATCH_PREFIX.sub("", s)
    return re.sub(r"[^A-Z0-9]", "", s)


def confusable_key(batch_key: str) -> str:
    """Map look-alike characters to one form so 'O'/'0' or 'S'/'5' read errors still meet."""
    return batch_key.translate(CONFUSABLE)


def parse_month(raw: str | None) -> str | None:
    """Parse the many date styles in the lists to 'YYYY-MM'. Returns None if not a date.

    Handles '11/2023', '09/23', 'Mar-24', 'Feb-2025', 'MAR-2026', 'Sept. 2025', '05/2024'.
    """
    s = clean_text(raw).lower().replace(".", " ").replace(",", " ")
    if not s or s in {"na", "n/a", "-", "nil", "not mentioned"}:
        return None
    m = re.search(r"\b(\d{1,2})\s*[/\-]\s*(\d{2,4})\b", s)
    if m:
        mon, yr = int(m.group(1)), int(m.group(2))
        if 1 <= mon <= 12:
            yr = yr + 2000 if yr < 100 else yr
            if 1990 <= yr <= 2045:
                return f"{yr:04d}-{mon:02d}"
    m = re.search(r"\b([a-z]{3,5})[a-z]*\s*[\-/ ]?\s*'?(\d{2,4})\b", s)
    if m:
        word = m.group(1)
        key = word[:4] if word[:4] in MONTHS else word[:3]
        if key in MONTHS:
            yr = int(m.group(2))
            yr = yr + 2000 if yr < 100 else yr
            if 1990 <= yr <= 2045:
                return f"{yr:04d}-{MONTHS[key]:02d}"
    return None


def months_between(a: str, b: str) -> int:
    """Whole months from 'YYYY-MM' a to 'YYYY-MM' b (b - a)."""
    ay, am = map(int, a.split("-"))
    by, bm = map(int, b.split("-"))
    return (by - ay) * 12 + (bm - am)


def name_tokens(name: str | None) -> set[str]:
    """Meaningful lower-case tokens of a product name (drops dosage words and numbers)."""
    stop = {"tablets", "tablet", "tab", "tabs", "ip", "bp", "usp", "mg", "ml", "injection", "inj",
            "capsules", "capsule", "cap", "syrup", "oral", "suspension", "solution", "film", "coated",
            "and", "the", "of", "for", "with", "gastro", "resistant", "sustained", "release", "w/v", "w/w"}
    toks = re.findall(r"[a-z]+", clean_text(name).lower())
    return {t for t in toks if len(t) > 2 and t not in stop}


def classify(result_text: str | None, title_hint: str = "") -> str:
    """'spurious' | 'adulterated' | 'misbranded' | 'nsq' from the result column (or a section title)."""
    s = (clean_text(result_text) + " " + title_hint).lower()
    if "spurious" in s:
        return "spurious"
    if "adulterat" in s:
        return "adulterated"
    if "misbrand" in s:
        return "misbranded"
    return "nsq"
