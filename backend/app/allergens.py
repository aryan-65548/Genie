"""One vocabulary for allergens, matching the tags used in the dish dataset."""

import re
from collections.abc import Iterable

ALLERGENS = ("dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut")

_SYNONYMS: dict[str, tuple[str, ...]] = {
    "milk": ("dairy",),
    "lactose": ("dairy",),
    "paneer": ("dairy",),
    "cheese": ("dairy",),
    "butter": ("dairy",),
    "ghee": ("dairy",),
    "curd": ("dairy",),
    "yogurt": ("dairy",),
    "cream": ("dairy",),
    "wheat": ("gluten",),
    "maida": ("gluten",),
    "groundnut": ("peanut",),
    "moongfali": ("peanut",),
    "mungfali": ("peanut",),
    "doodh": ("dairy",),
    "anda": ("egg",),
    "ande": ("egg",),
    "jhinga": ("shellfish",),
    "soya": ("soy",),
    "soybean": ("soy",),
    "soyabean": ("soy",),
    "prawn": ("shellfish",),
    "shrimp": ("shellfish",),
    "crab": ("shellfish",),
    "lobster": ("shellfish",),
    "crustacean": ("shellfish",),
    "shell_fish": ("shellfish",),
    # The dataset has no fish tag, so "fish" is also kept and matched against dish names.
    "seafood": ("shellfish", "fish"),
    # "Nuts" is ambiguous, so protect against both kinds.
    "nut": ("peanut", "tree_nut"),
    "treenut": ("tree_nut",),
    "almond": ("tree_nut",),
    "cashew": ("tree_nut",),
    "pistachio": ("tree_nut",),
    "walnut": ("tree_nut",),
    "hazelnut": ("tree_nut",),
}


_NOTHING = {"none", "no", "nil", "na", "n a", "nothing", "no allergies"}


def _lookup(value: str) -> tuple[str, ...] | None:
    key = re.sub(r"[\s_-]+", "_", value.strip().lower())
    for candidate in (key, key.removesuffix("s")):
        if candidate in ALLERGENS:
            return (candidate,)
        if candidate in _SYNONYMS:
            return _SYNONYMS[candidate]
    return None


def normalize_allergens(values: Iterable[str]) -> list[str]:
    """Convert names to dataset tags. Names the dataset does not track are kept, never dropped."""
    result: set[str] = set()
    for value in values:
        if " ".join(re.findall(r"[^\W_]+", value.lower())) in _NOTHING:
            continue
        for part in re.split(r"[,;/&]|\band\b", value.lower()):
            words = re.findall(r"[^\W_]+", part)
            if not words:
                continue
            tags = _lookup(part)
            if tags is None:
                # "peanut allergy" or "soy sauce" still names something the dataset tracks.
                tags = tuple(tag for word in words for tag in _lookup(word) or ())
            result.update(tags or (" ".join(words),))
    return sorted(result)


def untracked_allergens(values: Iterable[str]) -> list[str]:
    return [value for value in normalize_allergens(values) if value not in ALLERGENS]
