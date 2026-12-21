"""Prompts and structured-output schemas for the pipeline's LLM calls.

The country is always passed in from the user's choice; no country is written here.
"""

from __future__ import annotations

PARSE_SYSTEM = (
    "You read food diary messages written in English, Arabic or Arabizi (Franco-Arabic, "
    "with digits for letters: 2 = hamza, 3 = ain, 5 = kha, 7 = ha). Return only JSON."
)

PARSE_PROMPT = """{country_line} Split their message into the foods they ate.

For each food return:
- "text": the user's own words that name this food, copied as written (same spelling), WITHOUT
  quantity words (2, nos, half, kese, kafkir, ml3a, sahen of rice...) and WITHOUT modification
  words (bala X, extra X, m3 X when X is an add-on). Keep words that name a different dish,
  e.g. "sahen shawarma" (the plate dish), "sandwich tawook", "kebbe nayye".
- "name": the plain English name of what the user said. Translate EVERY word of "text"
  ("djej" -> "chicken", "sahen X" naming the plate dish -> "X plate", "laymoun"
  -> "lemon") and NEVER add details that are not in the user's text: "shawarma" stays
  "shawarma" (not "chicken shawarma"), "kebbe" stays "kibbeh".
- "kind": "ingredient" for a basic food or single ingredient (olive oil, egg, rice, bread,
  yogurt, an oil, a fruit), otherwise "dish".
- "quantity": a number if the user gave one ("2" -> 2, "nos" / "half" -> 0.5, Arabic dual
  like "man2ouchten" / "sandwichten" / "rghifen" -> 2, "a little" -> null), else null.
- "unit": the unit as the user said it, in English when obvious ("kese" -> "cup",
  "kafkir" -> "ladle", "ml3a" -> "spoon", "sahen" -> "plate", "rghif" -> "loaf",
  "g" -> "g"), else null.
- "preparation": fried / grilled / boiled / baked... only if the user said it, else null.
- "modifications": changes the user asked for, each {{"action": "remove" | "add" | "extra" |
  "less", "target": the ingredient in English, "amount": number or null, "unit": text or
  null}}. "bala X" / "without X" -> remove; "extra X" -> extra; "m3 X" / "with X" -> add,
  unless "with X" is part of the dish's usual name.

Also return "meal" if the message says which meal (breakfast / lunch / dinner / snack;
"terwi2a" = breakfast, "ghada" / "tghaddet" = lunch, "3asha" / "t3ashet" = dinner), else
null; and "is_food": false if the message names no food at all.
Words like "aklt" / "lyom" / "I ate" are not foods. When unsure whether a word is a food
(a dish name you do not know, a typo), treat it as a food: set "is_food" to false only for
messages with no food at all. Keep typos and cut-off words in "text" ("shawarma pla"). A dish that is usually eaten as one
plate stays one item (e.g. "rice with chicken" when meant as one dish).

Message: {message}"""


def country_line(country: str | None) -> str:
    return f"The user is from {country}." if country else "The user's country is not known."


def where(country: str | None) -> str:
    return f" in {country}" if country else ""


_NULLABLE_STR = {"type": ["string", "null"]}
_NULLABLE_NUM = {"type": ["number", "null"]}

PARSE_SCHEMA = {
    "name": "parsed_message",
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["is_food", "items", "meal"],
        "properties": {
            "is_food": {"type": "boolean"},
            "meal": {
                "type": ["string", "null"],
                "enum": ["breakfast", "lunch", "dinner", "snack", None],
            },
            "items": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": [
                        "text",
                        "name",
                        "kind",
                        "quantity",
                        "unit",
                        "preparation",
                        "modifications",
                    ],
                    "properties": {
                        "text": {"type": "string"},
                        "name": {"type": "string"},
                        "kind": {"type": "string", "enum": ["dish", "ingredient"]},
                        "quantity": _NULLABLE_NUM,
                        "unit": _NULLABLE_STR,
                        "preparation": _NULLABLE_STR,
                        "modifications": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "additionalProperties": False,
                                "required": ["action", "target", "amount", "unit"],
                                "properties": {
                                    "action": {
                                        "type": "string",
                                        "enum": ["add", "remove", "extra", "less"],
                                    },
                                    "target": {"type": "string"},
                                    "amount": _NULLABLE_NUM,
                                    "unit": _NULLABLE_STR,
                                },
                            },
                        },
                    },
                },
            },
        },
    },
}

SELECT_SYSTEM = (
    "You link foods to a nutrition database. You only choose among the given candidates, "
    "by id. Return only JSON."
)

SELECT_PROMPT = """{country_line} For each food, choose the candidate that is the SAME
food the user means, by its id. Rules:
- Choose a dish ("D..") when the user means a prepared dish, a basic food ("U..", USDA) for a
  single ingredient. For a USDA food prefer the plain, raw / standard form unless the user
  gave a preparation (fried, boiled...).
- Spelling and language differ (Arabizi, Arabic, English): judge by meaning.
- The user's own words decide; the English name is only a helper and may be wrong.
- "not_found" if no candidate is that food (a similar but different dish is NOT a match).
- When several candidates fit, choose the everyday, most common form that people in the
  user's country mean by those words (e.g. the usual sandwich / wrap form rather than a
  plate unless the user says plate, the plain everyday bread for "bread").
- "ambiguous" only when the fitting candidates are really different foods AND nothing in the
  user's words or everyday usage points to one; list them in "alternatives".
- Give a short reason.

{items}

Return JSON: {{"selections": [{{"item": <number>, "choice": "<id> | not_found | ambiguous",
"alternatives": ["<id>", ...], "reason": "..."}}]}}"""

SELECT_SCHEMA = {
    "name": "selections",
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["selections"],
        "properties": {
            "selections": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["item", "choice", "alternatives", "reason"],
                    "properties": {
                        "item": {"type": "integer"},
                        "choice": {"type": "string"},
                        "alternatives": {"type": "array", "items": {"type": "string"}},
                        "reason": {"type": "string"},
                    },
                },
            }
        },
    },
}

RECIPE_SYSTEM = "You are a nutritionist who knows home cooking in the Arab world. Return only JSON."

RECIPE_PROMPT = """Give the ingredients of ONE typical serving of this food as it is usually made{where}:
"{name}" (the user wrote: "{text}"). Use plain ingredient names (e.g. "olive oil",
"onion", "ground beef", "white rice, cooked") and grams for one serving.

Return JSON: {{"ingredients": [{{"name": "...", "grams": <number>}}]}}"""

RECIPE_SCHEMA = {
    "name": "recipe",
    "schema": {
        "type": "object",
        "additionalProperties": False,
        "required": ["ingredients"],
        "properties": {
            "ingredients": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["name", "grams"],
                    "properties": {"name": {"type": "string"}, "grams": {"type": "number"}},
                },
            }
        },
    },
}
