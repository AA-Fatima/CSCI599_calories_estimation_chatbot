"""Select step: one LLM call chooses, for every item, a candidate BY ID (or not_found /
ambiguous). Candidates come from hybrid retrieval on the user's words and on the parsed
English name, fused; an id that was not offered counts as not_found."""

from __future__ import annotations

from dataclasses import dataclass, field

from loguru import logger
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.llm import LLMProvider
from app.matching.link import Candidate, encode_query, retrieve_dishes, retrieve_usda
from app.matching.normalize import normalize
from app.matching.prompts import SELECT_PROMPT, SELECT_SCHEMA, SELECT_SYSTEM, country_line
from app.matching.schemas import ParsedItem, SelectionAnswer

N_DISHES = 6
N_USDA = 6
N_RAW = 2  # raw-form hits always offered for USDA


def cand_id(c: Candidate) -> str:
    return f"{'D' if c.kind == 'dish' else 'U'}{c.id}"


@dataclass
class ItemCandidates:
    dishes: list[Candidate] = field(default_factory=list)
    usda: list[Candidate] = field(default_factory=list)
    info: dict[str, str] = field(default_factory=dict)  # id -> one-line description

    @property
    def by_id(self) -> dict[str, Candidate]:
        return {cand_id(c): c for c in self.dishes + self.usda}

    def ranked(self) -> list[Candidate]:
        return sorted(self.dishes + self.usda, key=lambda c: (-c.score, c.kind != "dish"))


def _merge(lists: list[list[Candidate]], n: int) -> list[Candidate]:
    best: dict[str, Candidate] = {}
    for cands in lists:
        for c in cands:
            if c.key not in best or c.score > best[c.key].score:
                best[c.key] = c
    return sorted(best.values(), key=lambda c: (-c.score, c.id))[:n]


async def gather_candidates(
    db: AsyncSession, item: ParsedItem, country: str | None
) -> ItemCandidates:
    queries = list(dict.fromkeys(q for q in (item.text, item.name) if normalize(q)))
    dish_lists, usda_lists = [], []
    for q in queries:
        emb = await encode_query(normalize(q))
        dish_lists.append(await retrieve_dishes(db, q, country, k=N_DISHES, embedding=emb))
        usda_lists.append(await retrieve_usda(db, q, k=N_USDA, embedding=emb))
    usda = _merge(usda_lists, N_USDA)
    if not item.preparation:
        # Plain raw forms rank poorly ("lemon" -> juice, peel): always offer the top raw hits.
        raw = await retrieve_usda(db, f"{item.name} raw", k=N_RAW)
        extra = [c for c in raw if c.key not in {u.key for u in usda}]
        usda = usda[: N_USDA - len(extra)] + extra
    out = ItemCandidates(_merge(dish_lists, N_DISHES), usda)
    await _describe(db, out)
    return out


def _short(usda_name: str) -> str:
    return usda_name.split(",")[0].strip().lower()


async def _describe(db: AsyncSession, cands: ItemCandidates) -> None:
    if cands.dishes:
        rows = await db.execute(
            text("SELECT id, total_calories, ingredients FROM dishes WHERE id = ANY(:ids)"),
            {"ids": [c.id for c in cands.dishes]},
        )
        extra = {r[0]: r[1:] for r in rows.all()}
        for c in cands.dishes:
            kcal, ings = extra.get(c.id, (None, []))
            main = sorted(ings or [], key=lambda i: -(i.get("weight_g") or 0))[:5]
            names = ", ".join(dict.fromkeys(_short(i.get("name") or "") for i in main))
            cands.info[cand_id(c)] = (
                f"{c.name} ({c.country}), {kcal or 0:.0f} kcal per serving; main: {names}"
            )
    if cands.usda:
        rows = await db.execute(
            text("SELECT fdc_id, calories FROM usda_foods WHERE fdc_id = ANY(:ids)"),
            {"ids": [c.id for c in cands.usda]},
        )
        kcal = dict(rows.all())
        for c in cands.usda:
            cands.info[cand_id(c)] = f"{c.name}, {kcal.get(c.id, 0):.0f} kcal per 100 g"


def build_prompt(items: list[tuple[int, ParsedItem, ItemCandidates]], country: str | None) -> str:
    blocks = []
    for n, item, cands in items:
        head = f'Item {n}: the user wrote "{item.text}" (English: {item.name}; {item.kind}'
        if item.preparation:
            head += f"; {item.preparation}"
        lines = [head + ")"] + [f"  {cid}: {desc}" for cid, desc in cands.info.items()]
        if not cands.info:
            lines.append("  (no candidates)")
        blocks.append("\n".join(lines))
    return SELECT_PROMPT.format(country_line=country_line(country), items="\n\n".join(blocks))


@dataclass
class Choice:
    decision: str  # "chosen" | "ambiguous" | "not_found" | "error"
    chosen: Candidate | None = None
    alternatives: list[Candidate] = field(default_factory=list)
    reason: str = ""


async def select(
    provider: LLMProvider,
    items: list[tuple[int, ParsedItem, ItemCandidates]],
    country: str | None,
) -> dict[int, Choice]:
    """item number -> Choice. Items the LLM did not answer get decision "error"."""
    if not items:
        return {}
    data = await provider.complete_json(
        SELECT_SYSTEM, build_prompt(items, country), 300 + 150 * len(items), SELECT_SCHEMA
    )
    answer = None
    if data is not None:
        try:
            answer = SelectionAnswer.model_validate(data)
        except ValidationError as e:
            logger.warning(f"select answer invalid: {e}")
    out = {n: Choice("error", reason="no answer from the model") for n, _, _ in items}
    if answer is None:
        return out
    cands_by_n = {n: c.by_id for n, _, c in items}
    for s in answer.selections:
        by_id = cands_by_n.get(s.item)
        if by_id is None:
            continue
        choice = s.choice.strip()
        if choice in by_id:
            out[s.item] = Choice("chosen", by_id[choice], reason=s.reason)
        elif choice == "ambiguous":
            alts = [by_id[a] for a in dict.fromkeys(s.alternatives) if a in by_id]
            if len(alts) >= 2:
                out[s.item] = Choice("ambiguous", alternatives=alts, reason=s.reason)
            elif alts:
                out[s.item] = Choice("chosen", alts[0], reason=f"(single alternative) {s.reason}")
            else:
                out[s.item] = Choice("not_found", reason=f"(no valid alternatives) {s.reason}")
        elif choice == "not_found":
            out[s.item] = Choice("not_found", reason=s.reason)
        else:
            out[s.item] = Choice("not_found", reason=f"(id {choice!r} not offered) {s.reason}")
    return out
