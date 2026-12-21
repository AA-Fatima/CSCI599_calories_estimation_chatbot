"""Code-level check for messages the parse step calls "not food".

The LLM sometimes rejects a real but unfamiliar food ("akhtabout", "amhiye"). A short
message that is not an obvious greeting, thanks or question is treated as one food item
instead, so it still goes through retrieval and, if needed, the recipe fallback.
Word lists are about language (English, Arabic, Arabizi), never about a country.
"""

from __future__ import annotations

from app.matching.normalize import normalize

MAX_WORDS = 4

_SMALL_TALK = {
    # English
    "hi", "hello", "hey", "thanks", "thank", "thx", "bye", "goodbye", "ok", "okay", "yes",
    "no", "please", "help", "good", "morning", "evening", "night", "how", "what", "who",
    "why", "when", "where", "which", "can", "could", "are", "you", "is", "do", "does",
    # Arabizi
    "marhaba", "mar7aba", "ahla", "ahlan", "kifak", "kifik", "keefak", "keefik", "salam",
    "salamat", "shukran", "chokran", "merci", "yalla", "sabah", "masa", "shu", "chou",
    "lesh", "laysh", "kif", "ween", "wen", "eh", "la2", "tayeb", "tamem",
    # Arabic
    "مرحبا", "اهلا", "كيفك", "سلام", "شكرا", "صباح", "مساء", "شو", "ليش", "كيف", "وين", "نعم",
    "لا", "تمام",
}  # fmt: skip


def looks_like_food(message: str) -> bool:
    """True for a short message with no question mark and no small-talk word."""
    if "?" in message or "؟" in message:
        return False
    words = normalize(message).split()
    if not words or len(words) > MAX_WORDS:
        return False
    if any(w.isdigit() for w in words) and len(words) == 1:
        return False
    return not any(w in _SMALL_TALK for w in words)
