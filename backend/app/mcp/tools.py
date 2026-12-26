import json
from typing import Annotated, List, Optional

from fastapi import HTTPException
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.domain import (
    add_cart_item,
    allergen_warnings,
    cancel_user_order,
    cart_snapshot,
    menu_for_user,
    place_confirmed_order,
    preview_cart_order,
    search_restaurant_cards,
    track_user_order,
    usual_orders,
)
from app.mcp.auth import current_mcp_user_id
from app.mcp.server import mcp
from app.models import User


class SearchRestaurantsInput(BaseModel):
    query: Optional[str] = Field(default=None, max_length=120)
    cuisine: Optional[str] = Field(default=None, max_length=80)
    veg: Optional[bool] = None
    max_price: Optional[int] = Field(default=None, ge=0, le=100000)
    min_rating: Optional[float] = Field(default=None, ge=0, le=5)
    max_eta: Optional[int] = Field(default=None, ge=1, le=300)
    min_spice: Optional[int] = Field(default=None, ge=0, le=5)
    max_spice: Optional[int] = Field(default=None, ge=0, le=5)
    exclude_allergens: List[str] = Field(default_factory=list, max_length=30)


class GetMenuInput(BaseModel):
    restaurant_id: str = Field(min_length=1, max_length=40)
    exclude_allergens: List[str] = Field(default_factory=list, max_length=30)


class AddToCartInput(BaseModel):
    dish_id: str = Field(min_length=1, max_length=40)
    qty: int = Field(ge=0, le=50, description="Set to zero to remove this dish.")
    replace_cart: bool = False
    exclude_allergens: List[str] = Field(default_factory=list, max_length=30)
    max_total: Optional[int] = Field(default=None, ge=1, le=100000)


class PreviewOrderInput(BaseModel):
    large_order_ack: Optional[str] = None


class PlaceOrderInput(BaseModel):
    confirmation_id: str = Field(min_length=32, max_length=200)


class TrackOrderInput(BaseModel):
    order_id: Optional[str] = Field(default=None, max_length=40)


class CancelOrderInput(BaseModel):
    order_id: str = Field(min_length=1, max_length=40)


class DishBrief(BaseModel):
    id: str
    name: str
    veg_type: str
    price: int
    rating: float
    spice_level: int


class RestaurantResult(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    is_open: bool
    eta_minutes: int
    matching_dishes: List[DishBrief]


class SearchRestaurantsOutput(BaseModel):
    restaurants: List[RestaurantResult]
    warnings: List[str] = Field(default_factory=list)


class MenuDish(BaseModel):
    id: str
    restaurant_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: List[str]
    price: int
    prep_minutes: int
    rating: float
    allowed: bool
    blocked_reason: Optional[str] = None


class RestaurantInfo(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    is_open: bool


class GetMenuOutput(BaseModel):
    restaurant: RestaurantInfo
    dishes: List[MenuDish]
    warnings: List[str] = Field(default_factory=list)


class UsualItem(BaseModel):
    dish_id: str
    name: str
    qty: int
    unit_price: int = Field(description="Today's price, which may differ from last time.")
    allowed: bool
    blocked_reason: Optional[str] = None


class UsualOrder(BaseModel):
    restaurant_id: str
    restaurant: str
    is_open: bool
    times_ordered: int
    last_ordered_at: str
    items: List[UsualItem]
    total: int = Field(description="Today's total for the allowed items.")


class GetUsualOutput(BaseModel):
    usuals: List[UsualOrder]
    warnings: List[str] = Field(default_factory=list)


class CartItemOutput(BaseModel):
    dish_id: str
    name: str
    qty: int
    unit_price: int
    subtotal: int


class CartOutput(BaseModel):
    restaurant_id: Optional[str]
    items: List[CartItemOutput]
    total: int
    eta_minutes: int
    version: int
    exclude_allergens: List[str]
    max_total: Optional[int]
    warnings: List[str]


class PreviewOrderOutput(BaseModel):
    confirmation_id: Optional[str] = None
    expires_at: Optional[str] = None
    requires_large_order_ack: bool = False
    large_order_ack: Optional[str] = None
    total: int
    restaurant: Optional[str] = None
    budget_warning: bool = False
    message: Optional[str] = None
    warnings: List[str] = Field(default_factory=list)
    items: List[CartItemOutput] = Field(default_factory=list)


class OrderOutput(BaseModel):
    id: str
    status: str
    total: int
    placed_at: str


class TimelineEvent(BaseModel):
    status: str
    at: str
    reached: bool = Field(description="False means this step is only expected and has not happened yet.")


class TrackOrderOutput(BaseModel):
    id: str
    status: str
    total: int
    placed_at: str
    timeline: List[TimelineEvent]


class CancelOrderOutput(BaseModel):
    id: str
    status: str


def _user_for_call(db: Session) -> User:
    user = db.get(User, current_mcp_user_id())
    if user is None:
        raise ToolError(json.dumps({"code": "USER_NOT_FOUND", "message": "Authenticated user no longer exists."}))
    return user


def _as_tool_error(exc: HTTPException) -> ToolError:
    detail = exc.detail
    if isinstance(detail, dict) and detail.get("code"):
        payload = detail
    else:
        payload = {"code": "REQUEST_FAILED", "message": str(detail)}
    return ToolError(json.dumps(payload, ensure_ascii=False))


ExcludeAllergens = Annotated[
    Optional[List[str]],
    Field(
        max_length=30,
        description="Allergens the user mentions in conversation, e.g. ['peanut'] for 'no peanuts'. Pass them on every "
        "call. Those in their profile are always applied.",
    ),
]


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
def search_restaurants(
    query: Annotated[
        Optional[str],
        Field(max_length=120, description="Words from a dish, restaurant, or cuisine name, e.g. 'chicken biryani'."),
    ] = None,
    cuisine: Annotated[Optional[str], Field(max_length=80)] = None,
    veg: Optional[bool] = None,
    max_price: Annotated[Optional[int], Field(ge=0, le=100000, description="Per dish, in rupees.")] = None,
    min_rating: Annotated[Optional[float], Field(ge=0, le=5)] = None,
    max_eta: Annotated[Optional[int], Field(ge=1, le=300)] = None,
    min_spice: Annotated[Optional[int], Field(ge=0, le=5)] = None,
    max_spice: Annotated[Optional[int], Field(ge=0, le=5)] = None,
    exclude_allergens: ExcludeAllergens = None,
) -> SearchRestaurantsOutput:
    """Find restaurants and matching dishes in the authenticated user's city."""
    try:
        args = SearchRestaurantsInput(
            query=query,
            cuisine=cuisine,
            veg=veg,
            max_price=max_price,
            min_rating=min_rating,
            max_eta=max_eta,
            min_spice=min_spice,
            max_spice=max_spice,
            exclude_allergens=exclude_allergens or [],
        )
        with SessionLocal() as db:
            user = _user_for_call(db)
            rows = search_restaurant_cards(
                db,
                user,
                query=args.query,
                cuisine=args.cuisine,
                veg=args.veg,
                max_price=args.max_price,
                min_rating=args.min_rating,
                max_eta=args.max_eta,
                min_spice=args.min_spice,
                max_spice=args.max_spice,
                exclude_allergens=args.exclude_allergens,
            )
            return SearchRestaurantsOutput(
                restaurants=rows, warnings=allergen_warnings(user.profile, args.exclude_allergens)
            )
    except HTTPException as exc:
        raise _as_tool_error(exc) from exc


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
def get_menu(
    restaurant_id: Annotated[str, Field(min_length=1, max_length=40)],
    exclude_allergens: ExcludeAllergens = None,
) -> GetMenuOutput:
    """Return a restaurant menu with per-dish diet and allergen eligibility."""
    try:
        args = GetMenuInput(restaurant_id=restaurant_id, exclude_allergens=exclude_allergens or [])
        with SessionLocal() as db:
            user = _user_for_call(db)
            return GetMenuOutput(**menu_for_user(db, user, args.restaurant_id, args.exclude_allergens))
    except HTTPException as exc:
        raise _as_tool_error(exc) from exc


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
def get_usual(
    restaurant: Annotated[
        Optional[str], Field(max_length=120, description="Only orders from a restaurant with this name.")
    ] = None,
    exclude_allergens: ExcludeAllergens = None,
) -> GetUsualOutput:
    """Return what the authenticated user has ordered before, most often first, with today's prices.
    The latest order is always included.

    Use it for "my usual" or "same as last time". Nothing is added to the cart. Items that are not allowed no longer
    fit the user's diet or allergens, or are no longer sold.
    """
    with SessionLocal() as db:
        return GetUsualOutput(**usual_orders(db, _user_for_call(db), restaurant, exclude_allergens))


@mcp.tool(annotations=ToolAnnotations(destructive_hint=False))
def add_to_cart(
    dish_id: Annotated[str, Field(min_length=1, max_length=40)],
    qty: Annotated[int, Field(ge=0, le=50, description="Set to zero to remove this dish.")],
    replace_cart: bool = False,
    exclude_allergens: ExcludeAllergens = None,
    max_total: Annotated[
        Optional[int],
        Field(
            ge=1,
            le=100000,
            description="Limit for the whole order in rupees, whenever the user states one, e.g. 300 for 'under 300'. "
            "It stays with the cart, and checkout refuses a higher total.",
        ),
    ] = None,
) -> CartOutput:
    """Add or update a dish quantity in the authenticated user's cart."""
    try:
        args = AddToCartInput(
            dish_id=dish_id,
            qty=qty,
            replace_cart=replace_cart,
            exclude_allergens=exclude_allergens or [],
            max_total=max_total,
        )
        with SessionLocal() as db:
            user = _user_for_call(db)
            result = add_cart_item(
                db,
                user,
                args.dish_id,
                args.qty,
                args.replace_cart,
                args.exclude_allergens,
                args.max_total,
            )
            return CartOutput(**result)
    except HTTPException as exc:
        raise _as_tool_error(exc) from exc


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
def view_cart() -> CartOutput:
    """View the authenticated user's cart, total, ETA, and saved restrictions."""
    with SessionLocal() as db:
        user = _user_for_call(db)
        return CartOutput(**cart_snapshot(db, user))


@mcp.tool()
def preview_order(large_order_ack: Optional[str] = None) -> PreviewOrderOutput:
    """Preview the cart and get a short-lived confirmation id.

    Show the items, total, and warnings to the user, then wait for their explicit yes. Orders above ₹2,000 first
    return large_order_ack instead: ask the user to approve the large total before calling again with it.
    If budget_warning is true, tell the user the total is above their usual budget.
    """
    try:
        args = PreviewOrderInput(large_order_ack=large_order_ack)
        with SessionLocal() as db:
            user = _user_for_call(db)
            return PreviewOrderOutput(**preview_cart_order(db, user, args.large_order_ack))
    except HTTPException as exc:
        raise _as_tool_error(exc) from exc


@mcp.tool(annotations=ToolAnnotations(destructive_hint=True, idempotent_hint=False))
def place_order(confirmation_id: Annotated[str, Field(min_length=32, max_length=200)]) -> OrderOutput:
    """Place the order using a valid, unexpired, single-use preview confirmation id.

    Call this only after the user has seen that preview and explicitly said yes. Never approve on their behalf.
    """
    try:
        args = PlaceOrderInput(confirmation_id=confirmation_id)
        with SessionLocal() as db:
            user = _user_for_call(db)
            return OrderOutput(**place_confirmed_order(db, user, args.confirmation_id))
    except HTTPException as exc:
        raise _as_tool_error(exc) from exc


@mcp.tool(annotations=ToolAnnotations(read_only_hint=True))
def track_order(order_id: Annotated[Optional[str], Field(max_length=40)] = None) -> TrackOrderOutput:
    """Track one of the authenticated user's orders, defaulting to the latest order.

    `status` is the current state. Timeline steps that are not reached are estimates.
    """
    try:
        args = TrackOrderInput(order_id=order_id)
        with SessionLocal() as db:
            user = _user_for_call(db)
            return TrackOrderOutput(**track_user_order(db, user, args.order_id))
    except HTTPException as exc:
        raise _as_tool_error(exc) from exc


@mcp.tool(annotations=ToolAnnotations(destructive_hint=True))
def cancel_order(order_id: Annotated[str, Field(min_length=1, max_length=40)]) -> CancelOrderOutput:
    """Cancel an order while its status is PLACED or ACCEPTED."""
    try:
        args = CancelOrderInput(order_id=order_id)
        with SessionLocal() as db:
            user = _user_for_call(db)
            return CancelOrderOutput(**cancel_user_order(db, user, args.order_id))
    except HTTPException as exc:
        raise _as_tool_error(exc) from exc
