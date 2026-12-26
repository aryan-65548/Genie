"""What the model may do, and how those requests become MCP calls."""

import json
import re
from datetime import UTC, datetime
from typing import Any

from mcp import Client

from app.domain import BUDGET_WARNING
from app.mcp.auth import mcp_user
from app.mcp.server import mcp


def _tool(name: str, description: str, required: tuple[str, ...] = (), **properties: dict[str, Any]) -> dict[str, Any]:
    # Models often send null for a filter they don't need, and Groq rejects the call unless the schema allows it.
    properties = {
        key: value if key in required else {**value, "type": [value["type"], "null"]}
        for key, value in properties.items()
    }
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": properties, "required": list(required)},
        },
    }


_TEXT = {"type": "string"}
_NUMBER = {"type": "integer"}
_ONLY_IF_NAMED = {"type": "string", "description": "Restaurant name, only if the user named one"}
_EXCLUDE = {"type": "array", "items": _TEXT, "description": "Extra allergens to avoid"}

# Short schemas save tokens; the MCP server still validates every call. place_order is deliberately absent.
# reorder_usual is the one addition: the app runs it as several MCP calls, because models tend to skip dishes.
MODEL_TOOLS = [
    _tool(
        "search_restaurants",
        "Search restaurants and dishes in the user's city. Profile diet and allergens are already applied.",
        query={
            "type": "string",
            "description": "Words from a dish, cuisine or restaurant name, in English, e.g. 'paneer biryani'; 'light' "
            "and 'dessert' also work. Leave out for a general request, and never put words like spicy, veg or cheap here",
        },
        veg={"type": "boolean", "description": "True for vegetarian dishes only; otherwise leave out"},
        max_price={"type": "integer", "description": "Per dish, in rupees"},
        min_rating={"type": "number"},
        max_eta={"type": "integer", "description": "Delivery minutes"},
        min_spice={"type": "integer", "description": "1 to 5; spicy means 4 or more"},
        max_spice={"type": "integer", "description": "1 to 5; mild means 2 or less"},
        exclude_allergens=_EXCLUDE,
    ),
    _tool(
        "get_menu",
        "List the dishes this user can order from one restaurant.",
        ("restaurant_id",),
        restaurant_id=_TEXT,
        exclude_allergens=_EXCLUDE,
    ),
    _tool(
        "add_to_cart",
        "Set the quantity of one dish in the cart. Quantity 0 removes it.",
        ("dish_id", "qty"),
        dish_id=_TEXT,
        qty=_NUMBER,
        replace_cart={"type": "boolean", "description": "Empty a cart from another restaurant first"},
        exclude_allergens=_EXCLUDE,
    ),
    _tool(
        "get_usual",
        "Answer questions about what the user ordered before. To order it again, use reorder_usual instead.",
        restaurant=_ONLY_IF_NAMED,
        exclude_allergens=_EXCLUDE,
    ),
    _tool(
        "reorder_usual",
        "Fill the cart with a whole past order: the user's usual one, or their last one.",
        ("which",),
        which={
            "type": "string",
            "enum": ["usual", "last"],
            "description": "usual: ordered most often, for 'my usual'. last: most recent, for 'same as last time'",
        },
        restaurant=_ONLY_IF_NAMED,
        exclude_allergens=_EXCLUDE,
    ),
    _tool("view_cart", "Show the current cart."),
    _tool("preview_order", "Show the user the final cart and ask for their yes. Ends your turn."),
    _tool("track_order", "Get the status of an order; the latest one by default.", order_id=_TEXT),
    _tool(
        "cancel_order", "Ask the user to confirm cancelling an order. Ends your turn.", ("order_id",), order_id=_TEXT
    ),
]
ALLOWED_ARGUMENTS = {
    tool["function"]["name"]: set(tool["function"]["parameters"]["properties"]) for tool in MODEL_TOOLS
}


class ToolFailure(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message

    def as_result(self) -> dict[str, str]:
        return {"error": self.code, "message": self.message}


async def call_mcp(user_id: str, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    """Call one MCP tool as this user."""
    with mcp_user(user_id):
        async with Client(mcp) as client:
            result = await client.call_tool(name, arguments or {})
    if not result.is_error:
        return result.structured_content or {}
    text = "".join(getattr(part, "text", "") for part in result.content)
    try:
        detail = json.loads(text[text.index("{") :])
        raise ToolFailure(str(detail["code"]), " ".join([str(detail["message"]), str(detail.get("hint", ""))]).strip())
    except (ValueError, KeyError, TypeError):
        raise ToolFailure("REQUEST_FAILED", clean(text, 300)) from None


def clean(value: Any, limit: int = 80) -> str:
    """Flatten restaurant data so a name cannot imitate message structure or markup."""
    return re.sub(r"[\s\x00-\x1f\x7f<>`{}\[\]]+", " ", str(value)).strip()[:limit]


def _dish(dish: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": dish["id"],
        "name": clean(dish["name"]),
        "price": dish["price"],
        "rating": dish["rating"],
        "spice": dish["spice_level"],
        "type": dish["veg_type"],
    }


_DIET_WORDS = {"veg", "vegetarian"}
_SPICY_WORDS = {"spicy", "teekha", "tikha"}
_MILD_WORDS = {"mild"}
_VAGUE_WORDS = {"food", "dish", "dishes", "something", "anything", "cheap", "tasty", "best", "quick", "fast"}
_VAGUE_WORDS |= {"meal", "breakfast", "lunch", "dinner", "snack", "snacks"}
# Kinds of food that no dish is named after, with the names to look for instead.
_LIGHT = ["salad", "sprouts", "idli", "khichdi", "upma"]
_SWEET = ["desserts"]
KINDS = {
    **dict.fromkeys(("light", "healthy", "halka"), _LIGHT),
    **dict.fromkeys(("sweet", "sweets", "dessert", "meetha", "mithai"), _SWEET),
}


def tidy_search(arguments: dict[str, Any]) -> dict[str, Any]:
    """Turn descriptions the model left in the name query into the filters they mean."""
    words = str(arguments.get("query") or "").split()
    kept = []
    tidied = {key: value for key, value in arguments.items() if key != "query"}
    for word in words:
        plain = word.lower().strip(",.")
        if plain in _DIET_WORDS:
            tidied["veg"] = True
        elif plain in _SPICY_WORDS:
            if "max_spice" not in tidied:
                tidied.setdefault("min_spice", 4)
        elif plain in _MILD_WORDS:
            if "min_spice" not in tidied:
                tidied.setdefault("max_spice", 2)
        elif plain not in _VAGUE_WORDS:
            kept.append(word)
    if not tidied.get("veg"):
        # "False" would hide every vegetarian dish, which is rarely what a non-vegetarian means.
        tidied.pop("veg", None)
    return {**tidied, "query": " ".join(kept)} if kept else tidied


def merge_searches(results: list[dict[str, Any]]) -> dict[str, Any]:
    """Join searches for several names into one, best rated restaurants first."""
    rows: dict[str, dict[str, Any]] = {}
    for result in results:
        for row in result["restaurants"]:
            known = rows.setdefault(row["id"], {**row, "matching_dishes": []})
            ids = {dish["id"] for dish in known["matching_dishes"]}
            known["matching_dishes"] += [dish for dish in row["matching_dishes"] if dish["id"] not in ids]
    return {**results[0], "restaurants": sorted(rows.values(), key=lambda row: -row["rating"])}


def compact_search(result: dict[str, Any]) -> dict[str, Any]:
    rows = sorted(result["restaurants"], key=lambda row: not row["is_open"])
    return {
        "restaurants": [
            {
                "id": row["id"],
                "name": clean(row["name"]),
                "cuisine": clean(row["cuisine"]),
                "rating": row["rating"],
                "eta": row["eta_minutes"],
                "open": row["is_open"],
                "dishes": [_dish(dish) for dish in row["matching_dishes"][:4]],
            }
            for row in rows[:4]
        ],
        "total_found": len(rows),
        "warnings": result["warnings"],
    }


def compact_order(result: dict[str, Any]) -> dict[str, Any]:
    """Give the current state and time left. A list of future steps reads too much like things that happened."""
    order = {"id": result["id"], "status": result["status"], "total": result["total"]}
    if result["status"] not in {"DELIVERED", "CANCELLED"}:
        due = datetime.fromisoformat(result["timeline"][-1]["at"])
        order["minutes_until_delivery"] = max(1, round((due - datetime.now(UTC)).total_seconds() / 60))
    return order


def compact_menu(result: dict[str, Any]) -> dict[str, Any]:
    allowed = [dish for dish in result["dishes"] if dish["allowed"]]
    return {
        "restaurant": {
            "id": result["restaurant"]["id"],
            "name": clean(result["restaurant"]["name"]),
            "open": result["restaurant"]["is_open"],
        },
        "dishes": [_dish(dish) for dish in allowed],
        "hidden_for_diet_or_allergens": len(result["dishes"]) - len(allowed),
        "warnings": result["warnings"],
    }


def compact_usual(result: dict[str, Any], restaurant: str | None = None) -> dict[str, Any]:
    compact: dict[str, Any] = {
        "usuals": [
            {
                "restaurant_id": usual["restaurant_id"],
                "restaurant": clean(usual["restaurant"]),
                "open": usual["is_open"],
                "times_ordered": usual["times_ordered"],
                "last_ordered": usual["last_ordered_at"][:16],
                "dishes": [
                    {
                        "id": item["dish_id"],
                        "name": clean(item["name"]),
                        "qty": item["qty"],
                        "price": item["unit_price"],
                    }
                    for item in usual["items"]
                    if item["allowed"]
                ],
                "not_available_now": [clean(item["name"]) for item in usual["items"] if not item["allowed"]],
            }
            for usual in result["usuals"]
        ],
        "warnings": result["warnings"],
    }
    if not compact["usuals"]:
        compact["hint"] = (
            "No past orders from that restaurant. There may be some from others: leave the restaurant out to see them."
            if restaurant
            else "This user has no past orders. Say so, and ask what they would like."
        )
    return compact


def compact_cart(result: dict[str, Any]) -> dict[str, Any]:
    return {
        "restaurant_id": result["restaurant_id"],
        "items": [
            {"id": item["dish_id"], "name": clean(item["name"]), "qty": item["qty"], "price": item["unit_price"]}
            for item in result["items"]
        ],
        "total": result["total"],
        "eta": result["eta_minutes"],
        # The app's preview shows this one. Models that see it stop to ask about it instead of previewing.
        "warnings": [warning for warning in result["warnings"] if warning != BUDGET_WARNING],
    }
