"""Family step: is the user's food a generic family name ("shawarma", "kebbe", "mjadra")?

Detection uses only the user's own words (the parsed item's ``text``, normalized), never
the LLM's English name, because the LLM can add details the user did not say.

A text is generic for a family when, with the same number of words, it equals

- one of the family name's variants ("manakish / manoushe" -> "manakish", "manoushe";
  "mahshi (stuffed vegetables)" -> "mahshi", "stuffed vegetables"), or a family alias, or
- the same consonant skeleton as a variant (see ``skeleton``), so Arabizi spellings such
  as "kebbe" (kibbeh), "mlokheye" / "mlo5eye" (molokhia) or "majadara" (mjadara) match.

A skeleton match is ignored when the text is the exact name or alias of a dish outside the
family (that dish is what the user named). Then the user's country picks the
``family_defaults`` row: a default without ask_first gives the default dish (plus
"did you mean" options); no row, or ask_first, means asking the user.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.matching.normalize import normalize

_DIGRAPHS = [("kh", "x"), ("sh", "$"), ("ch", "$"), ("gh", "g"), ("th", "t"), ("dh", "d")]
_LETTERS = str.maketrans({"5": "x", "7": "h", "8": "g", "q": "k", "c": "k", "2": None, "3": None})
_VOWELS = re.compile(r"[aeiouyاىء]")
_MIN_SKELETON = 2  # shorter skeletons ("kaak" -> "k") only match exactly
_SHORT = 3  # skeletons shorter than this also compare vowel positions ("kebab" is not "kebbe")


def _word_skeleton(word: str, keep_vowels: bool = False) -> str:
    for a, b in _DIGRAPHS:
        word = word.replace(a, b)
    word = _VOWELS.sub("V" if keep_vowels else "", word.translate(_LETTERS))
    word = re.sub(r"(.)\1+", r"\1", word)  # doubled letters: kibbeh -> kbh, "ou" -> V
    return re.sub(r"[hه]+$", "", word)  # final h / ta marbuta: kibbeh -> kb, fatteh -> ft


def skeleton(norm_text: str, keep_vowels: bool = False) -> str:
    """Consonant skeleton of a normalized text, word by word (Arabizi digits mapped).
    With ``keep_vowels`` each run of vowels is kept as one "V" (kebbe, kibbeh -> kVbV)."""
    return " ".join(_word_skeleton(w, keep_vowels) for w in norm_text.split())


def _key(norm_text: str) -> str | None:
    """What two spellings must share to be the same name; None when too short to compare."""
    sk = skeleton(norm_text).replace(" ", "")
    if len(sk) < _MIN_SKELETON:
        return None
    if len(sk) < _SHORT:
        return "V:" + skeleton(norm_text, keep_vowels=True)
    return sk


def name_variants(family_name: str) -> set[str]:
    parts = re.split(r"[/()]", family_name)
    return {normalize(p) for p in parts if normalize(p)}


@dataclass
class Member:
    dish_id: int
    name: str
    country: str
    calories: float | None


@dataclass
class Family:
    id: int
    name: str
    variants: set[str]  # normalized names and aliases
    members: list[Member] = field(default_factory=list)
    defaults: dict[str, tuple[int | None, bool]] = field(default_factory=dict)  # country lower

    def member(self, dish_id: int | None) -> Member | None:
        return next((m for m in self.members if m.dish_id == dish_id), None)


@dataclass
class FamilyMatch:
    family: Family
    how: str  # "name" (name variant or alias) | "skeleton"
    default: Member | None  # chosen dish when the country has a default and no ask_first
    ask_first: bool


async def load_families(db: AsyncSession) -> list[Family]:
    fams = {
        fid: Family(fid, name, name_variants(name))
        for fid, name in (await db.execute(text("SELECT id, name FROM dish_families"))).all()
    }
    for fid, alias_norm in await db.execute(
        text("SELECT family_id, alias_norm FROM family_aliases")
    ):
        fams[fid].variants.add(alias_norm)
    for did, name, country, kcal, fid in await db.execute(
        text(
            "SELECT id, dish_name, country, total_calories, family_id FROM dishes "
            "WHERE family_id IS NOT NULL ORDER BY total_calories NULLS LAST, id"
        )
    ):
        fams[fid].members.append(Member(did, name, country, kcal))
    for fid, country, dish_id, ask in await db.execute(
        text("SELECT family_id, country, default_dish_id, ask_first FROM family_defaults")
    ):
        fams[fid].defaults[country.lower()] = (dish_id, ask)
    return list(fams.values())


def detect_family(
    norm_text: str, families: list[Family], exact_dish_ids: set[int] | None = None
) -> tuple[Family, str] | None:
    """The family whose name the user's (normalized) words are, and how it matched."""
    if not norm_text:
        return None
    words = len(norm_text.split())
    for fam in families:
        if norm_text in fam.variants:
            return fam, "name"
    key = _key(norm_text)
    if key is None:
        return None
    exact_dish_ids = exact_dish_ids or set()
    for fam in families:
        keys = {_key(v) for v in fam.variants if len(v.split()) == words}
        if key in keys:
            member_ids = {m.dish_id for m in fam.members}
            if exact_dish_ids and not exact_dish_ids & member_ids:
                continue  # the user named a dish outside this family exactly
            return fam, "skeleton"
    return None


def resolve_family(fam: Family, how: str, country: str | None) -> FamilyMatch:
    dish_id, ask = fam.defaults.get((country or "").lower(), (None, True))
    default = None if ask else fam.member(dish_id)
    return FamilyMatch(fam, how, default, ask_first=ask or default is None)


def family_options(fam: Family, country: str | None, exclude: int | None = None) -> list[Member]:
    """Members to offer, the user's country first, then by calories."""
    c = (country or "").lower()
    return sorted(
        (m for m in fam.members if m.dish_id != exclude),
        key=lambda m: (m.country.lower() != c, m.calories or 0),
    )
