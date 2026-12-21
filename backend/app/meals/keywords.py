"""Explicit meal words in the user's message (English, Arabizi, Arabic).

Whole words of the normalized text (app/matching/normalize.py, so Arabic letter variants
match). Only an unambiguous mention counts: two different meals named -> None.
Known limit: "ghada" is also a first name ("akalet ma3 ghada").
"""

from __future__ import annotations

import re

from app.matching.normalize import normalize

_WORDS = {
    "breakfast": [
        "breakfast", "brekkie", "ftour", "fotour", "ftor", "fatour", "terwi2a", "trwi2a",
        "tirwi2a", "terwi2", "trawa2et", "traway2et", "tray2et", "terwee2a",
        "فطور", "فطار", "ترويقة", "ترويقه", "ترويقت", "تروقت",
    ],
    "lunch": [
        "lunch", "ghada", "ghade", "ghadaa", "8ada", "8ade", "tghadet", "tghaddet",
        "tghadayt", "t8adet", "t8addet", "t8adayt",
        "غداء", "الغدا", "تغديت",  # not bare "غدا": also "tomorrow" (غداً)
    ],
    "dinner": [
        "dinner", "supper", "3asha", "3ashe", "3ashaa", "t3ashet", "t3ashayt", "t3asheet",
        "t3ashit", "عشا", "عشاء", "العشا", "تعشيت",
    ],
    "snack": ["snack", "snacks", "snacking", "سناك"],
}  # fmt: skip

_INDEX = {normalize(w): meal for meal, words in _WORDS.items() for w in words}
_TOKEN = re.compile(r"\S+")


def meal_from_text(message: str | None) -> str | None:
    if not message:
        return None
    found = {_INDEX[t] for t in _TOKEN.findall(normalize(message)) if t in _INDEX}
    return found.pop() if len(found) == 1 else None
