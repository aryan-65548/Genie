from typing import Annotated, List, Optional

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints

from app.allergens import normalize_allergens

DIETS = {"veg", "jain", "eggetarian", "nonveg"}


def _valid_diet(value: str) -> str:
    value = value.lower().strip()
    if value not in DIETS:
        raise ValueError("diet must be veg, jain, eggetarian, or nonveg")
    return value


_CITY_NAMES = {
    "bangalore": "Bengaluru",
    "bombay": "Mumbai",
    "madras": "Chennai",
    "new delhi": "Delhi",
    "poona": "Pune",
}


def _city(value: str) -> str:
    return _CITY_NAMES.get(value.lower(), value)


City = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100), AfterValidator(_city)]
Email = Annotated[str, StringConstraints(strip_whitespace=True, max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")]
# Spaces are tidied first, so a pasted line break becomes a space.
Name = Annotated[str, AfterValidator(lambda value: " ".join(value.split())), Field(max_length=60)]
Diet = Annotated[str, AfterValidator(_valid_diet)]
Allergens = Annotated[
    List[Annotated[str, Field(max_length=60)]], Field(max_length=30), AfterValidator(normalize_allergens)
]


class ProfileInput(BaseModel):
    diet: Diet
    allergens: Allergens = Field(default_factory=list)
    city: City
    budget: int = Field(default=500, ge=1, le=100000)
    address_line: str = Field(default="", max_length=300)
    lat: Optional[float] = Field(default=None, ge=-90, le=90)
    lng: Optional[float] = Field(default=None, ge=-180, le=180)


class SignupInput(ProfileInput):
    name: Name = ""
    email: Email
    password: str = Field(min_length=10, max_length=200)
    address_line: str = Field(min_length=1, max_length=300)


class ConnectRequest(BaseModel):
    request: str = Field(max_length=8000)


class ConnectDecision(ConnectRequest):
    allow: bool


class LoginInput(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(max_length=200)


class ProfileUpdate(BaseModel):
    name: Optional[Name] = None
    city: Optional[City] = None
    address_line: Optional[str] = Field(default=None, max_length=300)
    diet: Optional[Diet] = None
    allergens: Optional[Allergens] = None
    budget: Optional[int] = Field(default=None, ge=1, le=100000)
    lat: Optional[float] = Field(default=None, ge=-90, le=90)
    lng: Optional[float] = Field(default=None, ge=-180, le=180)


class RestaurantOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    is_open: bool


class DishOut(BaseModel):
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


class AddCartInput(BaseModel):
    dish_id: str
    qty: int = Field(ge=0, le=50)
    replace_cart: bool = False
    exclude_allergens: List[str] = Field(default_factory=list)
    max_total: Optional[int] = Field(default=None, ge=1, le=100000)


class PreviewOrderInput(BaseModel):
    large_order_ack: Optional[str] = None


class ChatInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    message: str = Field(min_length=1, max_length=1000)
    # Without either of these, the message continues the latest chat.
    conversation_id: Optional[str] = Field(default=None, max_length=36)
    new_chat: bool = False


class PlaceOrderInput(BaseModel):
    confirmation_id: str = Field(min_length=32, max_length=200)


class VerifyPaymentInput(BaseModel):
    gateway_payment_id: str = Field(pattern=r"^pay_[A-Za-z0-9]{1,60}$")
    signature: str = Field(max_length=200)


class CartItemOut(BaseModel):
    dish_id: str
    name: str
    qty: int
    unit_price: int
    subtotal: int


class CartOut(BaseModel):
    restaurant_id: Optional[str]
    items: List[CartItemOut]
    total: int
    eta_minutes: int
    version: int
    exclude_allergens: List[str] = Field(default_factory=list)
    max_total: Optional[int] = None
    warnings: List[str] = Field(default_factory=list)


class PreviewOut(BaseModel):
    confirmation_id: str
    expires_at: str
    total: int
    items: List[CartItemOut]
