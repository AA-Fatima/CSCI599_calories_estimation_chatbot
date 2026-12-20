"""One text normalization shared by the seed (dish names, USDA descriptions, aliases) and
user queries, so both sides of every comparison (embedding, exact, trigram) see the same form.

    normalize("Shawarma")          -> "shawarma"
    normalize("Ma'amoul, dates")   -> "maamoul dates"
    normalize("كِبَّة")              -> "كبه"
    normalize("أرز بالحليب")        -> "ارز بالحليب"

What it does: Unicode NFKC, case folding, accents and Arabic diacritics removed (NFD, then
drop combining marks: this also turns hamza forms أ إ آ ؤ ئ into ا ا ا و ي), ٱ -> ا,
ى -> ي, ة -> ه, tatweel removed, Persian letter forms (ک ی) to Arabic, Arabic-Indic digits
to 0-9, apostrophes removed (ma'amoul -> maamoul), any other punctuation -> space,
whitespace collapsed.

What it does not do: Arabizi digits (2, 3, 5, 7) stay as they are, and nothing is
transliterated or spell-corrected; spelling variants are the job of aliases and trigram
matching.
"""

import re
import unicodedata

_APOSTROPHES = re.compile(r"['\u2018\u2019\u02bc\u0060\u00b4]")
_NON_WORD = re.compile(r"[\W_]+")
_CHAR_MAP = str.maketrans(
    {
        "\u0671": "\u0627",  # ٱ alef wasla -> ا
        "\u0649": "\u064a",  # ى alef maqsura -> ي
        "\u0629": "\u0647",  # ة taa marbuta -> ه
        "\u0640": None,  # tatweel
        "\u06a9": "\u0643",  # ک Persian kaf -> ك
        "\u06cc": "\u064a",  # ی Persian yeh -> ي
        **{chr(0x0660 + d): str(d) for d in range(10)},  # Arabic-Indic digits
        **{chr(0x06F0 + d): str(d) for d in range(10)},  # Extended Arabic-Indic digits
    }
)


def normalize(text: str) -> str:
    """Normalize a food name or query for matching. Idempotent."""
    t = unicodedata.normalize("NFKC", text).casefold()
    t = "".join(c for c in unicodedata.normalize("NFD", t) if not unicodedata.combining(c))
    t = t.translate(_CHAR_MAP)
    t = _APOSTROPHES.sub("", t)
    t = _NON_WORD.sub(" ", t)
    return " ".join(t.split())
