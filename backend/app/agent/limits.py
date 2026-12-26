"""Restrictions read from the user's own words in code, so they hold even if the model ignores them."""

import re
from dataclasses import dataclass, field

from app.allergens import ALLERGENS, normalize_allergens

# "No paneer" is about one ingredient, not a dairy allergy, so these never widen to a whole tag here.
_INGREDIENTS = {"paneer", "cheese", "butter", "ghee", "curd", "yogurt", "cream"}
_FILLER = {"all", "any", "the", "to", "some", "most", "raw", "kinds", "types", "of"}
# Words that can follow "allergic to" or end the sentence without naming a food.
_NOT_FOODS = {"it", "that", "this", "them", "something", "things", "many", "please", "thanks", "so", "also", "i"}

_ALLERGIC = re.compile(r"(?<!not )(?<!longer )\b(?:allergic to|allergy to)\s+([^.;:!?]+)")
_WITHOUT = re.compile(r"\b(?:no|without|avoid|exclude|(?:can'?t|cannot|can not) (?:eat|have)|don'?t eat)\s+([^.;:!?]+)")
_FREE = re.compile(r"\b((?:tree[ -])?[a-z]+)[\s-]+(?:se )?(?:free|allergy|allergic)\b")

_JAIN = re.compile(r"(?<!not )(?<!non )(?<!non-)\bjain\b")
_VEG = re.compile(
    r"\bi(?:'?m| am)(?: an?)?(?: pure| strict)? (?:vegetarian|veg)\b|(?<!non )(?<!non-)\b(?:pure|strictly|only) veg(?:etarian)?\b"
    r"|(?<!non )(?<!non-)\bveg(?:etarian)? only\b"
)
_VEGAN = re.compile(r"(?<!not )(?<!non )(?<!non-)\bvegan\b")

_CURRENCY = r"(?:₹|\brs\.?|\binr|\brupees?)"
_NUMBER = r"(\d{1,3}(?:,\d{2,3})+|\d{2,6})(?![\d,]*\d)"
_MONEY = rf"({_CURRENCY})?\s*{_NUMBER}(?:\s*({_CURRENCY}))?"
_NOT_MONEY = (
    r"(?!\s*(?:-\s*)?(?:mins?|mints?|minutes?|hours?|hrs?|kms?|kilometers?|kilometres?|cal|kcal|calories|each|per|stars?|%"
    r"|people|persons?|guests?|friends|items?|dishes|plates?|pieces?|portions?|servings?)(?!\w))"
)
_MAX_BEFORE = re.compile(
    r"\b(?:under|below|within|less than|at most|max(?:imum)?(?: of)?|up ?to|budget(?: is| of)?)\s*"
    + _MONEY
    + _NOT_MONEY
)
_MAX_AFTER = re.compile(
    _MONEY + r"\s*(?:max|maximum|budget|or less|(?:ke|k|se) (?:andar|under|neeche|niche|kam)|tak)\b"
)
# Smaller bare numbers are more likely a count, as in "max 10 dosas".
_SMALLEST_BARE_AMOUNT = 100
_NO_MAX = re.compile(
    r"\b(?:no|forget|ignore|drop|remove)\s+(?:the\s+|my\s+)?(?:budget|price limit|limit)\b"
    r"|\b(?:price|budget) (?:does not|doesn'?t) matter\b"
)


@dataclass
class StatedLimits:
    allergens: list[str] = field(default_factory=list)
    diet: str | None = None
    max_total: int | None = None
    clears_max_total: bool = False


def _leading_foods(text: str, keep_unknown: bool) -> set[str]:
    """Read a list such as "milk, soy and peanuts", stopping where it stops being a list."""
    found: set[str] = set()
    for position, part in enumerate(re.split(r",|&|\band\b|\bor\b", text)):
        words = [word for word in re.findall(r"[a-z]+", part) if word not in _FILLER]
        if not words:
            continue
        single = words[0]
        pair = " ".join(words[:2])
        single_tags, pair_tags = normalize_allergens([single]), normalize_allergens([pair])
        if single in _INGREDIENTS and not keep_unknown:
            break
        if single_tags and set(single_tags) <= set(ALLERGENS):
            found.update(single_tags)
        elif len(words) > 1 and pair_tags and set(pair_tags) <= set(ALLERGENS):
            found.update(pair_tags)
        elif keep_unknown and single not in _NOT_FOODS and (position == 0 or len(words) == 1):
            # Not a dataset tag, but an allergy all the same. Later parts may be the rest of the sentence.
            found.update(single_tags)
        else:
            break
    return found


def stated_limits(message: str) -> StatedLimits:
    text = message.lower().replace("’", "'")
    allergens: set[str] = set()
    for match in _ALLERGIC.finditer(text):
        allergens |= _leading_foods(match.group(1), keep_unknown=True)
    for match in _WITHOUT.finditer(text):
        allergens |= _leading_foods(match.group(1), keep_unknown=False)
    for match in _FREE.finditer(text):
        tags = normalize_allergens([match.group(1)])
        if match.group(1) not in _INGREDIENTS and all(tag in ALLERGENS for tag in tags):
            allergens.update(tags)

    diet = "jain" if _JAIN.search(text) else "veg" if _VEG.search(text) else None
    if _VEGAN.search(text):
        diet = diet or "veg"
        allergens |= {"dairy", "egg"}

    amounts = []
    for pattern in (_MAX_BEFORE, _MAX_AFTER):
        for before, number, after in pattern.findall(text):
            amount = int(number.replace(",", ""))
            if before or after or amount >= _SMALLEST_BARE_AMOUNT:
                amounts.append(amount)
    return StatedLimits(
        allergens=sorted(allergens),
        diet=diet,
        max_total=amounts[-1] if amounts else None,
        clears_max_total=bool(_NO_MAX.search(text)),
    )
