"""Family detection on the user's own words (no database)."""

import pytest

from app.matching.family import (
    Family,
    Member,
    detect_family,
    family_options,
    name_variants,
    resolve_family,
)


def _fam(fid, name, members=(), defaults=None):
    return Family(
        fid,
        name,
        name_variants(name),
        [Member(*m) for m in members],
        defaults or {},
    )


KIBBEH = _fam(
    1, "kibbeh", [(10, "kibbeh nayyeh", "Lebanon", 300), (11, "potato kibbeh", "Lebanon", 200)]
)
SHAWARMA = _fam(
    2,
    "shawarma",
    [(20, "chicken shawarma wrap", "Lebanon", 915), (21, "shawarma", "Egypt", 885)],
    {"lebanon": (20, False)},
)
MANAKISH = _fam(3, "manakish / manoushe")
MAHSHI = _fam(4, "mahshi (stuffed vegetables)")
MOLOKHIA = _fam(5, "molokhia")
FATTEH = _fam(6, "fatteh", [(60, "fattet hummus", "Lebanon", 700)])
FAMS = [KIBBEH, SHAWARMA, MANAKISH, MAHSHI, MOLOKHIA, FATTEH]


def test_name_variants():
    assert name_variants("manakish / manoushe") == {"manakish", "manoushe"}
    assert name_variants("mahshi (stuffed vegetables)") == {"mahshi", "stuffed vegetables"}


@pytest.mark.parametrize(
    "text,family",
    [
        ("shawarma", "shawarma"),
        ("kebbe", "kibbeh"),
        ("kibi", "kibbeh"),
        ("manushe", "manakish / manoushe"),
        ("mahashi", "mahshi (stuffed vegetables)"),
        ("stuffed vegetables", "mahshi (stuffed vegetables)"),
        ("mlo5eye", "molokhia"),
        ("mlukhieh", "molokhia"),
        ("fattee", "fatteh"),
    ],
)
def test_generic_spellings(text, family):
    found = detect_family(text, FAMS)
    assert found is not None and found[0].name == family


@pytest.mark.parametrize(
    "text",
    ["shawarma lahme", "sahen shawarma", "kebbe nayye", "kebab", "meal", "chicken", ""],
)
def test_not_generic(text):
    assert detect_family(text, FAMS) is None


def test_exact_dish_outside_family_wins_over_skeleton():
    # "kebe" is also the exact name of dish 99, which is not a kibbeh member
    assert detect_family("kebe", FAMS, exact_dish_ids={99}) is None
    assert detect_family("kebe", FAMS, exact_dish_ids={10})[0] is KIBBEH


def test_resolve_uses_the_users_country():
    m = resolve_family(SHAWARMA, "name", "Lebanon")
    assert m.default.dish_id == 20 and not m.ask_first
    for country in ("Egypt", None):  # no row for that country -> ask
        m = resolve_family(SHAWARMA, "name", country)
        assert m.default is None and m.ask_first


def test_ask_first_row_asks():
    fam = _fam(7, "bamieh", [(70, "okra stew with meat", "Lebanon", 400)], {"lebanon": (70, True)})
    m = resolve_family(fam, "name", "lebanon")
    assert m.default is None and m.ask_first


def test_options_country_first():
    opts = family_options(SHAWARMA, "Egypt")
    assert [o.dish_id for o in opts] == [21, 20]
    assert [o.dish_id for o in family_options(SHAWARMA, "Lebanon", exclude=20)] == [21]
