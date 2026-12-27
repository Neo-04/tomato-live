from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Point(Model):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class Seed(Model):
    riders: int = Field(ge=0, le=300)
    restaurants: int = Field(ge=0, le=300)
    customers: int = Field(ge=0, le=400)
    near: Point
    rider_capacity: int = Field(default=2, ge=1, le=100)


class Credentials(Model):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class Order(Model):
    restaurant_id: UUID
    total: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    delivery_location: Point


class Status(Model):
    status: Literal["ACCEPTED", "READY", "PICKED_UP", "DELIVERED", "CANCELLED"]


class Details(Model):
    order_id: UUID
    amount: Decimal = Field(gt=0, max_digits=12, decimal_places=2)


class Event(Model):
    id: str = Field(min_length=1, max_length=180)
    type: Literal["payment.succeeded"]
    data: Details


class Question(Model):
    order_id: UUID
    question: str = Field(min_length=1, max_length=1024)
