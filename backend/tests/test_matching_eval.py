"""Checks for the matching eval set file and the scoring logic (no DB, no LLM)."""

from collections import defaultdict

import pytest

from app.evaluation.matching import (
    Prediction,
    PredItem,
    load_cases,
    load_families,
    score_case,
)

CASES = load_cases()
FAMILIES = load_families()


def test_ids_unique():
    ids = [c["id"] for c in CASES]
    assert len(ids) == len(set(ids))


def test_each_group_in_one_split():
    splits = defaultdict(set)
    for c in CASES:
        splits[c["group"]].add(c["split"])
    mixed = {g: s for g, s in splits.items() if len(s) > 1}
    assert not mixed, mixed


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["id"])
def test_case_is_well_formed(case):
    assert case["split"] in ("dev", "test")
    assert case["country"]
    for items in [case["items"], *case.get("alt_items", [])]:
        assert items
        for it in items:
            assert it["outcome"] in ("match", "family", "estimated")
            if it["outcome"] == "match":
                assert it["accept"]
                assert all(a.startswith(("dish:", "usda:")) for a in it["accept"])
            if it["outcome"] == "family":
                assert it["family"] in FAMILIES, it["family"]


def _case(items, alt=None):
    c = {"id": "x", "split": "dev", "tags": [], "items": items}
    if alt:
        c["alt_items"] = alt
    return c


FAMS = {"kibbeh": {"dish:fried kibbeh|Lebanon", "dish:kibbeh nayyeh|Lebanon"}}
TABB = {"label": "t", "outcome": "match", "accept": ["dish:tabbouleh|Lebanon"]}
OIL = {"label": "o", "outcome": "match", "accept": ["usda:171413"]}


def test_match_and_recall():
    pred = Prediction(
        [PredItem("dish", "dish:tabbouleh|Lebanon")],
        candidates=["dish:fattoush|Lebanon", "dish:tabbouleh|Lebanon"],
    )
    s = score_case(_case([TABB]), pred, FAMS)
    assert s.case_correct and s.items_correct == 1 and s.recall_at_k is True


def test_wrong_dish_and_recall_miss():
    pred = Prediction([PredItem("dish", "dish:fattoush|Lebanon")], candidates=[])
    s = score_case(_case([TABB]), pred, FAMS)
    assert not s.case_correct and s.items_correct == 0 and s.recall_at_k is False


def test_family_member_or_ask():
    fam = {"label": "k", "outcome": "family", "family": "kibbeh"}
    member = Prediction([PredItem("dish", "dish:fried kibbeh|Lebanon")])
    ask = Prediction([PredItem("ask", family="kibbeh")])
    other = Prediction([PredItem("dish", "dish:tabbouleh|Lebanon")])
    assert score_case(_case([fam]), member, FAMS).case_correct
    assert score_case(_case([fam]), ask, FAMS).case_correct
    assert not score_case(_case([fam]), other, FAMS).case_correct
    assert score_case(_case([fam]), member, FAMS).recall_at_k is None


def test_estimated_needs_estimated():
    est = {"label": "e", "outcome": "estimated"}
    assert score_case(_case([est]), Prediction([PredItem("estimated")]), FAMS).case_correct
    wrong = Prediction([PredItem("dish", "dish:tabbouleh|Lebanon")])
    assert not score_case(_case([est]), wrong, FAMS).case_correct


def test_multi_partial_and_extra_items():
    one = Prediction([PredItem("dish", "dish:tabbouleh|Lebanon")])
    s = score_case(_case([TABB, OIL]), one, FAMS)
    assert s.items_correct == 1 and not s.case_correct and not s.count_correct
    both_plus = Prediction(
        [
            PredItem("usda", "usda:171413"),
            PredItem("dish", "dish:tabbouleh|Lebanon"),
            PredItem("estimated"),
        ]
    )
    s = score_case(_case([TABB, OIL]), both_plus, FAMS)
    assert s.items_correct == 2 and not s.case_correct  # extra item


def test_alt_items_accepted():
    est = {"label": "plate", "outcome": "estimated"}
    s = score_case(_case([TABB, OIL], alt=[[est]]), Prediction([PredItem("estimated")]), FAMS)
    assert s.case_correct and s.n_expected == 1


def test_summary_strict_excludes_estimated_cases():
    from app.evaluation.matching import summarize

    est = {"label": "e", "outcome": "estimated"}
    ok_est = score_case(_case([est]), Prediction([PredItem("estimated")]), FAMS)
    bad_dish = score_case(_case([TABB]), Prediction([PredItem("dish", "dish:x|Lebanon")]), FAMS)
    o = summarize([ok_est, bad_dish])["overall"]
    assert o["case_accuracy_lenient"] == 0.5
    assert o["case_accuracy_strict"] == 0.0 and o["strict_cases"] == 1
    assert o["estimated_cases"] == 1 and o["estimated_accuracy_lenient"] == 1.0
    assert o["estimated_rate"] == 0.5


def test_family_with_default_is_strict():
    fam = {"label": "s", "outcome": "family", "family": "kibbeh"}
    case = _case([fam]) | {"country": "Lebanon"}
    defaults = {("kibbeh", "lebanon"): ("dish:fried kibbeh|Lebanon", False)}
    default = Prediction([PredItem("dish", "dish:fried kibbeh|Lebanon")])
    other_member = Prediction([PredItem("dish", "dish:kibbeh nayyeh|Lebanon")])
    ask = Prediction([PredItem("ask", family="kibbeh")])
    assert score_case(case, default, FAMS, defaults=defaults).case_correct
    assert not score_case(case, other_member, FAMS, defaults=defaults).case_correct
    assert not score_case(case, ask, FAMS, defaults=defaults).case_correct
    ask_first = {("kibbeh", "lebanon"): ("dish:fried kibbeh|Lebanon", True)}
    assert score_case(case, ask, FAMS, defaults=ask_first).case_correct
    assert not score_case(case, default, FAMS, defaults=ask_first).case_correct
