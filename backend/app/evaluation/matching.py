"""Scoring for the matching evaluation set (data/eval/matching_eval.json).

Pure functions, no database or LLM: a system turns a query into a list of
predicted items, and this module checks them against the expected items.

Target keys are strings: ``dish:<name>|<country>`` or ``usda:<fdc_id>``.
"""

from __future__ import annotations

import csv
import json
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal

EVAL_DIR = Path(__file__).resolve().parents[2] / "data" / "eval"
EVAL_FILE = EVAL_DIR / "matching_eval.json"
FAMILIES_FILE = Path(__file__).resolve().parents[2] / "data" / "review" / "dish_families.csv"

PredKind = Literal["dish", "usda", "estimated", "ask", "none", "error"]


def dish_key(name: str, country: str) -> str:
    return f"dish:{name}|{country}"


def usda_key(fdc_id: int) -> str:
    return f"usda:{fdc_id}"


@dataclass
class PredItem:
    """One food the system linked (or failed to link)."""

    kind: PredKind
    key: str | None = None  # dish:/usda: key for kind dish or usda
    family: str | None = None  # for kind "ask": the family the system asks about
    label: str = ""


@dataclass
class Prediction:
    items: list[PredItem]
    # Top-k retrieval candidates (keys), best first; used for Recall@k.
    candidates: list[str] = field(default_factory=list)
    trace: dict = field(default_factory=dict)


def load_cases(split: str | None = None, path: Path = EVAL_FILE) -> list[dict]:
    cases = json.loads(path.read_text(encoding="utf-8"))["cases"]
    return [c for c in cases if split in (None, "all") or c["split"] == split]


def load_families(path: Path = FAMILIES_FILE) -> dict[str, set[str]]:
    """family name -> set of member dish keys (rows marked in_family = no are left out)."""
    families: dict[str, set[str]] = defaultdict(set)
    with path.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            in_family = row.get("in_family (yes/no)", "").strip().lower()
            if in_family == "no":
                continue
            families[row["family"]].add(dish_key(row["dish_name"], row["country"]))
    return dict(families)


def load_family_defaults(path: Path = FAMILIES_FILE) -> dict[tuple[str, str], tuple[str, bool]]:
    """(family, country lowercased) -> (default dish key, ask_first), from rows marked x."""
    out: dict[tuple[str, str], tuple[str, bool]] = {}
    with path.open(encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            if row.get("in_family (yes/no)", "").strip().lower() == "no":
                continue
            if row.get("default (mark one with x)", "").strip().lower() == "x":
                ask = row.get("proposed_ask_first", "").strip().lower() == "yes"
                out[(row["family"], row["country"].lower())] = (
                    dish_key(row["dish_name"], row["country"]),
                    ask,
                )
    return out


def item_correct(
    expected: dict,
    pred: PredItem,
    families: dict[str, set[str]],
    defaults: dict[tuple[str, str], tuple[str, bool]] | None = None,
    country: str | None = None,
) -> bool:
    """Does one predicted item satisfy one expected item?

    - match: the predicted key is in ``accept``.
    - family: when the family has a default for the case's country, the system must
      return that default dish (or ask, when ask_first is set); without a default
      (lenient) asking about the family or returning any member counts.
    - estimated: the system said it is not in the database (recipe fallback).
    Modifications and grams are not scored here.
    """
    outcome = expected["outcome"]
    if outcome == "match":
        return pred.kind in ("dish", "usda") and pred.key in expected["accept"]
    if outcome == "family":
        fam = expected["family"]
        default = (defaults or {}).get((fam, (country or "").lower()))
        if default is not None:
            default_key, ask_first = default
            if ask_first:
                return pred.kind == "ask" and pred.family == fam
            return pred.kind == "dish" and pred.key == default_key
        if pred.kind == "ask":
            return pred.family == fam
        return pred.kind == "dish" and pred.key in families.get(fam, set())
    if outcome == "estimated":
        return pred.kind == "estimated"
    raise ValueError(f"unknown outcome {outcome!r}")


def _align(
    expected: list[dict], preds: list[PredItem], families, defaults=None, country=None
) -> list[bool]:
    """Greedy one-to-one alignment; returns, per expected item, whether it was matched."""
    used: set[int] = set()
    hits = []
    for exp in expected:
        hit = False
        for j, p in enumerate(preds):
            if j not in used and item_correct(exp, p, families, defaults, country):
                used.add(j)
                hit = True
                break
        hits.append(hit)
    return hits


@dataclass
class CaseScore:
    id: str
    split: str
    tags: list[str]
    n_expected: int
    n_predicted: int
    items_correct: int
    case_correct: bool  # every expected item matched and no extra items
    count_correct: bool
    recall_at_k: bool | None  # single-item "match" cases only
    expects_estimated: bool  # some expected item is "not in the DB" (scored leniently)
    predicted: list[dict]
    trace: dict


def score_case(
    case: dict,
    pred: Prediction,
    families: dict[str, set[str]],
    k: int = 5,
    defaults: dict[tuple[str, str], tuple[str, bool]] | None = None,
) -> CaseScore:
    alternatives = [case["items"], *case.get("alt_items", [])]
    best: tuple[int, bool, list[dict]] | None = None
    for items in alternatives:
        hits = _align(items, pred.items, families, defaults, case.get("country"))
        exact = all(hits) and len(pred.items) == len(items)
        cand = (sum(hits) / len(items), exact, items)
        if best is None or (cand[1], cand[0]) > (best[1], best[0]):
            best = cand
    assert best is not None
    share, exact, items = best
    n_correct = round(share * len(items))

    recall = None
    if len(case["items"]) == 1 and case["items"][0]["outcome"] == "match":
        accept = set(case["items"][0]["accept"])
        recall = any(c in accept for c in pred.candidates[:k])

    return CaseScore(
        id=case["id"],
        split=case["split"],
        tags=case.get("tags", []),
        n_expected=len(items),
        n_predicted=len(pred.items),
        items_correct=n_correct,
        case_correct=exact,
        count_correct=len(pred.items) == len(items),
        recall_at_k=recall,
        expects_estimated=any(it["outcome"] == "estimated" for it in case["items"]),
        predicted=[asdict(p) for p in pred.items],
        trace=pred.trace,
    )


def summarize(scores: list[CaseScore]) -> dict:
    """Aggregate metrics, overall and per tag.

    "estimated" items are scored leniently: any "not in the DB" answer counts, even if
    the system misunderstood the food. So the headline metrics are *strict*: computed
    only on cases with no estimated item. The *lenient* ones include every case.
    """

    def agg(rows: list[CaseScore]) -> dict:
        strict = [r for r in rows if not r.expects_estimated]
        est = [r for r in rows if r.expects_estimated]
        rec = [r.recall_at_k for r in rows if r.recall_at_k is not None]
        return {
            "cases": len(rows),
            "case_accuracy_strict": _ratio(sum(r.case_correct for r in strict), len(strict)),
            "item_accuracy_strict": _ratio(
                sum(r.items_correct for r in strict), sum(r.n_expected for r in strict)
            ),
            "strict_cases": len(strict),
            "case_accuracy_lenient": _ratio(sum(r.case_correct for r in rows), len(rows)),
            "item_accuracy_lenient": _ratio(
                sum(r.items_correct for r in rows), sum(r.n_expected for r in rows)
            ),
            "estimated_cases": len(est),
            "estimated_accuracy_lenient": _ratio(sum(r.case_correct for r in est), len(est)),
            # How often the system answered "not in the DB", over all cases.
            "estimated_rate": _ratio(
                sum(any(p["kind"] == "estimated" for p in r.predicted) for r in rows), len(rows)
            ),
            "item_count_accuracy": _ratio(sum(r.count_correct for r in rows), len(rows)),
            "recall_at_5": _ratio(sum(rec), len(rec)),
            "recall_cases": len(rec),
            "errors": sum(any(p["kind"] == "error" for p in r.predicted) for r in rows),
        }

    out = {"overall": agg(scores), "by_tag": {}}
    tags = sorted({t for r in scores for t in r.tags})
    for t in tags:
        out["by_tag"][t] = agg([r for r in scores if t in r.tags])
    return out


def _ratio(a: int, b: int) -> float | None:
    return round(a / b, 4) if b else None
