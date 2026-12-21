from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


DIETS = {"veg", "jain", "eggetarian", "nonveg"}


class ProfileInput(BaseModel):
    diet: str
    allergens: List[str] = Field(default_factory=list)
    city: str = Field(min_length=1, max_length=100)
    budget: int = Field(default=500, ge=1, le=100000)
    address_line: str = Field(default="", max_length=300)
    lat: Optional[float] = Field(default=None, ge=-90, le=90)
    lng: Optional[float] = Field(default=None, ge=-180, le=180)

    @field_validator("diet")
    @classmethod
    def valid_diet(cls, value: str) -> str:
        value = value.lower().strip()
        if value not in DIETS:
            raise ValueError("diet must be veg, jain, eggetarian, or nonveg")
        return value

    @field_validator("allergens")
    @classmethod
    def clean_allergens(cls, values: List[str]) -> List[str]:
        return sorted({item.strip().lower() for item in values if item.strip()})


class SignupInput(ProfileInput):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=10, max_length=200)
    address_line: str = Field(min_length=1, max_length=300)


class LoginInput(BaseModel):
    email: str
    password: str


class ProfileUpdate(BaseModel):
    city: Optional[str] = Field(default=None, min_length=1, max_length=100)
    address_line: Optional[str] = Field(default=None, max_length=300)
    diet: Optional[str] = None
    allergens: Optional[List[str]] = None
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


class PreviewOrderInput(BaseModel):
    large_order_ack: Optional[str] = None


class PlaceOrderInput(BaseModel):
    confirmation_id: str = Field(min_length=32, max_length=200)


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


class PreviewOut(BaseModel):
    confirmation_id: str
    expires_at: str
    total: int
    items: List[CartItemOut]

