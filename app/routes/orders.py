from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException

from app.database import db
from app.schemas import Order, Status
from app.services.security import current, require

router = APIRouter(prefix="/api/orders", tags=["Orders"])


@router.post("")
def place(
    body: Order,
    idempotency_key: str = Header(min_length=1, max_length=128),
    user=Depends(current),
):
    require(user, "customer")
    if not idempotency_key.strip():
        raise HTTPException(422, "Empty key")
    return (
        db()
        .rpc(
            "place_order",
            dict(
                c=user["sub"],
                r=str(body.restaurant_id),
                amount=str(body.total),
                latitude=body.delivery_location.lat,
                longitude=body.delivery_location.lng,
                k=idempotency_key,
            ),
        )
        .execute()
        .data
    )


@router.get("/{id}")
def read(id: UUID, user=Depends(current)):
    rows = (
        db()
        .table("orders")
        .select(
            "id,status,total,customer_id,restaurant_id,delivery_lat,delivery_lng,paid_at,created_at,assignments(rider_id)"
        )
        .eq("id", str(id))
        .execute()
        .data
    )
    if not rows:
        raise HTTPException(404, "Order not found")
    o = rows[0]
    a = o.pop("assignments", None)
    if isinstance(a, list):
        a = a[0] if a else None
    o["rider_id"] = (a or {}).get("rider_id")
    if user["role"] != "admin" and user["sub"] not in (
        o["customer_id"],
        o["restaurant_id"],
        o["rider_id"],
    ):
        raise HTTPException(403, "Access denied")
    return o


@router.post("/{id}/status")
def update(id: UUID, body: Status, user=Depends(current)):
    return (
        db()
        .rpc("set_status", dict(u=user["sub"], oid=str(id), s=body.status))
        .execute()
        .data
    )
