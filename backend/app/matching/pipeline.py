"""The v2 chat pipeline: parse -> family / exact shortcut / select -> portion -> compute.

Per item, in this order:
1. family: the user's own words are a generic family name -> the family default for the
   user's country (with "did you mean" options), or ask when there is no default or the
   row says ask_first;
2. shortcut: the user's words (or the parsed name) are exactly one dish / USDA food's name
   or approved alias -> that food, no LLM;
3. select: one LLM call for all remaining items chooses among retrieved candidates by id;
   "ambiguous" -> ask; "not_found" -> recipe fallback (estimated).

Every item's decision is written to ``selection_log``. The country is the user's choice and
may be None (then nothing is boosted and no family default applies). Modifications are
applied to the linked dish's own ingredients (modify.py).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from loguru import logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.llm import LLMProvider
from app.matching.compute import scale_dish, totals, usda_ingredient
from app.matching.family import detect_family, family_options, load_families, resolve_family
from app.matching.intent import looks_like_food
from app.matching.modify import apply_modifications
from app.matching.normalize import normalize
from app.matching.parse import parse_message
from app.matching.portion import dish_portion, usda_portion
from app.matching.recipe import estimate_recipe
from app.matching.schemas import ParsedItem, ParsedMessage
from app.matching.select import ItemCandidates, cand_id, gather_candidates, select
from app.models.database import SelectionLog
from app.models.schemas import ChatItem, FoodOption

N_OPTIONS = 4


@dataclass
class Analysis:
    status: str  # ok | ask | not_food | error
    items: list[ChatItem] = field(default_factory=list)
    meal: str | None = None
    parse_failed: bool = False
    candidates: list[str] = field(default_factory=list)  # first item's ranked keys (eval)
    trace: dict = field(default_factory=dict)
    provider: str = "none"  # who answered the LLM calls ("none": database only)
    model: str = "none"


@dataclass
class _Link:
    """What one item was linked to, before portions and nutrition."""

    method: str
    decision: str  # chosen | ask | estimated | error
    kind: str | None = None  # dish | usda
    id: int | None = None
    family: str | None = None
    options: list[FoodOption] = field(default_factory=list)
    reason: str = ""


async def _exact_dishes(db: AsyncSession, q: str) -> list[tuple[int, str]]:
    """(dish id, country) of dishes whose normalized name or approved alias is ``q``."""
    if not q:
        return []
    rows = await db.execute(
        text(
            """SELECT id, country FROM dishes WHERE name_norm = :q
               UNION SELECT d.id, d.country FROM dish_aliases a JOIN dishes d ON d.id = a.dish_id
               WHERE a.status = 'approved' AND a.alias_norm = :q"""
        ),
        {"q": q},
    )
    return sorted(rows.all())


async def _exact_usda(db: AsyncSession, q: str) -> list[int]:
    if not q:
        return []
    rows = await db.execute(
        text(
            """SELECT fdc_id FROM usda_foods WHERE description_norm = :q
               UNION SELECT fdc_id FROM usda_aliases WHERE status = 'approved' AND alias_norm = :q"""
        ),
        {"q": q},
    )
    return sorted(r[0] for r in rows.all())


def _unique_dish(hits: list[tuple[int, str]], country: str | None) -> int | None:
    """One hit, or exactly one hit in the user's country (a tie-break, not a filter)."""
    if len(hits) == 1:
        return hits[0][0]
    local = [i for i, c in hits if country and c.lower() == country.lower()]
    return local[0] if len(local) == 1 else None


def _option(m) -> FoodOption:
    return FoodOption(id=f"D{m.dish_id}", name=m.name, country=m.country, calories=m.calories)


def _cand_option(c, cands: ItemCandidates) -> FoodOption:
    return FoodOption(id=cand_id(c), name=c.name, country=c.country)


class Pipeline:
    def __init__(self, provider: LLMProvider):
        self.provider = provider

    async def analyze(
        self,
        db: AsyncSession,
        message: str,
        country: str | None,
        session_id: str | None = None,
    ) -> Analysis:
        parsed = await parse_message(self.provider, message, country)
        parse_failed = parsed is None
        not_food_override = False
        if parsed is None:  # LLM unavailable: database only, the whole message as one item
            parsed = ParsedMessage(items=[ParsedItem(text=message, name=message)])
        elif not parsed.is_food or not parsed.items:
            if not looks_like_food(message):
                return Analysis("not_food", meal=parsed.meal, trace={"parse": parsed.model_dump()},
                                provider=self.provider.name, model=self.provider.model)  # fmt: skip
            # The LLM rejected a short, food-like message ("akhtabout"): one item, continue.
            logger.info(f"parse said not food, kept as one item: {message!r}")
            parsed = ParsedMessage(items=[ParsedItem(text=message, name=message)], meal=parsed.meal)
            not_food_override = True

        families = await load_families(db)
        links: dict[int, _Link] = {}
        cands: dict[int, ItemCandidates] = {}
        pending: list[tuple[int, ParsedItem, ItemCandidates]] = []
        for n, item in enumerate(parsed.items, 1):
            cands[n] = await gather_candidates(db, item, country)
            link = await self._family_or_exact(db, item, country, families)
            if link is not None:
                links[n] = link
            elif parse_failed:
                links[n] = _Link("db_only", "error", reason="no exact match and no LLM")
            else:
                pending.append((n, item, cands[n]))

        choices = await select(self.provider, pending, country)
        for n, _item, c in pending:
            ch = choices[n]
            if ch.decision == "chosen":
                links[n] = _Link("llm_select", "chosen", ch.chosen.kind, ch.chosen.id,
                                 reason=ch.reason)  # fmt: skip
            elif ch.decision == "ambiguous":
                opts = [_cand_option(a, c) for a in ch.alternatives]
                links[n] = _Link("llm_select", "ask", options=opts, reason=ch.reason)
            elif ch.decision == "not_found":
                links[n] = _Link("recipe", "estimated", reason=ch.reason)
            else:
                links[n] = _Link("llm_select", "error", reason=ch.reason)

        items, logs = [], []
        for n, item in enumerate(parsed.items, 1):
            chat = await self._build_item(db, item, links[n], country, message)
            items.append(chat)
            logs.append(self._log(session_id, message, country, item, links[n], chat, cands[n]))
        # Who answered is known only after every call (parse, select, recipes).
        provider, model = self.provider.name, self.provider.model
        for row in logs:
            row.provider, row.model = provider, model
            db.add(row)
        await db.flush()

        statuses = {i.status for i in items}
        if "ask" in statuses:
            status = "ask"
        elif statuses == {"error"}:
            status = "error"
        else:
            status = "ok"
        first = cands[1].ranked() if cands else []
        return Analysis(
            status,
            items,
            parsed.meal,
            parse_failed,
            candidates=[c.key for c in first],
            provider=provider,
            model=model,
            trace={
                "llm_calls": getattr(self.provider, "calls", None),
                "parse": None if parse_failed else parsed.model_dump(),
                "not_food_override": not_food_override,
                "links": {
                    n: vars(lk) | {"options": [o.id for o in lk.options]} for n, lk in links.items()
                },  # fmt: skip
            },
        )

    async def _family_or_exact(
        self, db: AsyncSession, item: ParsedItem, country: str | None, families
    ) -> _Link | None:
        q = normalize(item.text)
        exact = await _exact_dishes(db, q)
        found = detect_family(q, families, {i for i, _ in exact})
        if found:
            fam, how = found
            fm = resolve_family(fam, how, country)
            if fm.default is not None:
                opts = [_option(m) for m in family_options(fam, country, fm.default.dish_id)]
                return _Link("family_default", "chosen", "dish", fm.default.dish_id, fam.name,
                             opts[:N_OPTIONS], f"family {fam.name!r} ({how})")  # fmt: skip
            opts = [_option(m) for m in family_options(fam, country)]
            why = "ask_first" if fam.defaults.get((country or "").lower()) else "no default"
            return _Link("family_ask", "ask", family=fam.name, options=opts,
                         reason=f"family {fam.name!r} ({how}), {why}")  # fmt: skip
        dish_id = _unique_dish(exact, country)
        if dish_id is not None:
            return _Link("exact", "chosen", "dish", dish_id, reason="exact name/alias (text)")
        usda = await _exact_usda(db, q)
        if len(usda) == 1:
            return _Link("exact", "chosen", "usda", usda[0], reason="exact name/alias (text)")
        # The parsed name only when it is a full translation: not shorter than the user's
        # words ("shawarma lahme" -> "shawarma" drops a word) and not a family name.
        name_q = normalize(item.name)
        if (
            name_q != q
            and len(name_q.split()) >= len(q.split())
            and detect_family(name_q, families) is None
        ):
            dish_id = _unique_dish(await _exact_dishes(db, name_q), country)
            if dish_id is not None:
                return _Link("exact", "chosen", "dish", dish_id, reason="exact name/alias (name)")
            usda = await _exact_usda(db, name_q)
            if len(usda) == 1:
                return _Link("exact", "chosen", "usda", usda[0], reason="exact name/alias (name)")
        return None

    async def _build_item(
        self, db: AsyncSession, item: ParsedItem, link: _Link, country: str | None, message: str
    ) -> ChatItem:
        mods = [m.model_dump() for m in item.modifications]
        base = dict(
            text=item.text,
            name=item.name,
            method=link.method,
            family=link.family,
            quantity=item.quantity,
            unit=item.unit,
            options=link.options,
            modifications=mods,
        )
        if link.decision == "ask":
            return ChatItem(status="ask", **base)
        if link.decision == "error":
            return ChatItem(status="error", **base)
        if link.decision == "estimated":
            return await self._estimated_item(db, item, base, country, message)
        if link.kind == "dish":
            row = (
                await db.execute(
                    text("SELECT dish_name, country, ingredients FROM dishes WHERE id = :i"),
                    {"i": link.id},
                )
            ).one()
            name, dish_country, ings = row
            weight = sum((i.get("weight_g") or 0) for i in ings)
            p = await dish_portion(db, link.id, weight, item.quantity, item.unit)
            ingredients, notes = await self._modify(db, item, base, scale_dish(ings, p.servings))
            return ChatItem(status="matched", source="dish", match_id=f"D{link.id}",
                            matched_name=name, country=dish_country, servings=round(p.servings, 2),
                            grams=round(p.grams, 1) if p.grams else None, ingredients=ingredients,
                            totals=totals(ingredients), assumptions=p.assumptions + notes,
                            **base)  # fmt: skip
        row = (
            await db.execute(
                text(
                    "SELECT description, calories, carbs, protein, fat FROM usda_foods "
                    "WHERE fdc_id = :f"
                ),
                {"f": link.id},
            )
        ).one()
        p = await usda_portion(db, link.id, item.quantity, item.unit)
        ing = usda_ingredient(link.id, row[0], tuple(row[1:]), p.grams)
        ingredients, notes = await self._modify(db, item, base, [ing])
        return ChatItem(status="matched", source="usda", match_id=f"U{link.id}",
                        matched_name=row[0], grams=round(p.grams, 1), ingredients=ingredients,
                        totals=totals(ingredients), assumptions=p.assumptions + notes,
                        **base)  # fmt: skip

    async def _modify(self, db, item: ParsedItem, base: dict, ingredients: list):
        """Apply the item's modifications; records what was done in base["modifications"]."""
        if not item.modifications:
            return ingredients, []
        ingredients, done, notes = await apply_modifications(db, ingredients, item.modifications)
        base["modifications"] = done
        return ingredients, notes

    async def _estimated_item(self, db, item: ParsedItem, base: dict, country, message) -> ChatItem:
        from app.repositories.missing_dishes import MissingDishesRepository

        recipe = await estimate_recipe(db, self.provider, item, country)
        if recipe is None:
            return ChatItem(status="error", **base)
        weight = sum(i.weight_g for i in recipe.ingredients)
        p = await dish_portion(db, 0, weight, item.quantity, item.unit)
        ingredients = [
            i.model_copy(update={k: round(getattr(i, k) * p.servings, 1)
                                 for k in ("weight_g", "calories", "carbs", "protein", "fat")})
            for i in recipe.ingredients
        ]  # fmt: skip
        ingredients, notes = await self._modify(db, item, base, ingredients)
        assumptions = ["not in our database: estimated from a typical recipe"]
        if recipe.missing:
            assumptions.append(f"not counted (no match): {', '.join(recipe.missing)}")
        try:
            await MissingDishesRepository(db).add_or_update(
                dish_name=item.name,
                dish_name_arabic=None,
                country=country or "unknown",
                query_text=message,
                gpt_response={"item": item.model_dump(), "recipe": recipe.raw},
                ingredients=recipe.raw,
            )
        except Exception:  # logging for the admin must never break the answer
            logger.exception("could not log the missing dish")
        return ChatItem(status="estimated", source="recipe", servings=round(p.servings, 2),
                        grams=round(p.grams, 1) if p.grams else None, ingredients=ingredients,
                        totals=totals(ingredients),
                        assumptions=assumptions + p.assumptions + notes, **base)  # fmt: skip

    def _log(self, session_id, message, country, item, link: _Link, chat: ChatItem, cands):
        chosen = chat.match_id
        return SelectionLog(
            session_id=session_id,
            message=message,
            country=country,
            item_text=item.text,
            item_name=item.name,
            method=link.method,
            decision=link.decision if chat.status != "error" else "error",
            chosen_key=chosen or (f"family:{link.family}" if link.family else None),
            candidates=[
                {"id": cand_id(c), "key": c.key, "score": round(c.score, 5)}
                for c in cands.ranked()[:12]
            ],
            reason=link.reason[:2000] if link.reason else None,
        )
