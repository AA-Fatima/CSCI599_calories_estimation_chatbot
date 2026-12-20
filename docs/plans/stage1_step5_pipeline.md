# Stage 1, step 5: the new chat pipeline (plan, waiting for OK)

Goal: replace `services/chat_service.py` with the matching pipeline
`parse -> link -> (family) -> select -> portion -> compute -> respond`, one step per file
in `app/matching/`, measured on dev against the current numbers.

Where we start (dev, `case_accuracy_strict`): current pipeline 0.522-0.543 (3 runs);
`llm_hybrid` (same LLM call + hybrid retrieval top-1) 0.674, Recall@5 0.729. So the right
dish is often in the top 5 but not first (e.g. "Molokhia" -> moussaka first, molokhia with
chicken second): the select step is aimed at exactly that.

## Files

| file | does |
|---|---|
| `matching/schemas.py` | Pydantic models: ParsedItem, ParsedMessage, Selection, LinkedItem, PipelineResult |
| `matching/parse.py` | 1 LLM call: message -> list of items |
| `matching/link.py` | exists: hybrid retrieval |
| `matching/family.py` | generic name -> family default / ask, per user country |
| `matching/select.py` | 1 LLM call for all items: pick a candidate by id, or not_found / ambiguous |
| `matching/portion.py` | minimal now: servings multiplier ("2", "half"); full portions are the next step |
| `matching/compute.py` | totals (uses `services/nutrition.calculate_totals`) |
| `matching/respond.py` | response text + structured items |
| `matching/pipeline.py` | wires the steps, error handling, logging |

## Steps

1. **Parse** (LLM). Output per item: `text` (the user's words for this food), `name`
   (normalized English name), `kind_hint` (dish | ingredient), `quantity`, `unit`,
   `preparation`, `modifications` [{action add|remove|extra|less, target, amount, unit}],
   plus `meal` for the message. Never asks for USDA names. The user's country is passed in.
   OpenAI: strict `json_schema`; DeepSeek: `json_object`; **both validated with Pydantic**.
   On a validation error, one retry with the error in the prompt; then the DB-only answer.
2. **Link** per item: hybrid retrieval with two query strings, the user's own words and the
   LLM's English name, fused (RRF) -> top 8 dishes + top 8 USDA foods.
3. **Family resolution, before any shortcut**: if the item's text or name is a family name
   (or a family alias), look up `family_defaults(family, user country)`: no row or
   `ask_first` -> answer "ask" with the variants; otherwise the default dish plus "did you
   mean" choices.
4. **Shortcut**: exactly one exact hit (name or approved alias) that is not a family name ->
   take it, no select call.
5. **Select** (LLM, one call for all remaining items): candidates by id with name, country,
   kcal and main ingredients -> `{item, choice_id | not_found | ambiguous, reason}`. An id that
   is not in the list counts as not_found. USDA items: "prefer the plain raw form unless a
   preparation is given". **Every selection is logged** (candidates, chosen id, reason,
   provider, model) in a new table `selection_log` (Alembic 0003).
6. **Not found** (minimal now, full fallback is a later step): LLM ingredient list, each
   ingredient linked to USDA with the same retrieval, marked `estimated`, and logged as a
   missing dish with the user's original text (fixes review finding 11).
7. **Portion** (minimal now): quantity as a multiplier of the dish serving or of 100 g for
   USDA; units (kafkir, sahen, rghif) and grams come in the portions step.
8. **Compute** and **respond**: a list of items, each with source (dataset | estimated |
   ask), kcal and macros and the assumptions made, plus totals.

## API and safety

- `/api/chat` switches to the new pipeline behind a setting (`CHAT_PIPELINE=v2|v1`); the old
  pipeline stays until the frontend uses the new response, then is deleted (I will ask).
- `ChatResponse` gains `items` and `assumptions`; the old fields stay filled for the current
  frontend (first item / totals), so nothing breaks before the frontend step.
- Never a 500: an LLM failure gives the DB-only answer (exact or alias match) or a clear
  "try again" message. (Provider fallback comes later, as planned.)
- Every LLM call: temperature 0, timeout, retries, provider and model logged.

## Evaluation and tests

- New eval system `v2` (the real pipeline): items with kinds dish / usda / estimated / ask
  (+ family), so multi-food messages and "ask" are scored. Dev run after it works; compare
  with `current` and `llm_hybrid` in `summary.csv`.
- Unit tests with a fake LLM provider (no network): parse validation for both providers'
  formats, family resolution (default, ask_first, no row), shortcut, select validation (id
  not in the list), compute. Integration test of `/api/chat` with the fake provider
  (review findings 4-13 each get a test where they apply).

## Cost

Two LLM calls per message (parse + select) instead of one; the select call is skipped for
exact / alias hits and family answers. About 2x the tokens of today per message on gpt-4o.

## Questions for you

1. OK to add `selection_log` (migration 0003) for the "log every selection" rule?
2. OK with two LLM calls per message (parse + select)?
3. Family detection rule in step 3 (text or LLM name equals a family name or family alias):
   OK, or should a generic name only count when the user's own words match?
4. OK to keep the old pipeline until the frontend step, behind `CHAT_PIPELINE`?
