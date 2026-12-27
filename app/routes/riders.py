from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from app.database import db
from app.redis_client import cache
from app.schemas import Point
from app.services.security import current, require

router = APIRouter(prefix="/api/riders", tags=["Riders"])


@router.post("/{id}/location")
def location(id: UUID, body: Point, user=Depends(current)):
    require(user, "rider", id)
    if abs(body.lat) > 85.05112878:
        raise HTTPException(422, "Latitude outside Redis GEO range")
    with cache.pipeline() as p:
        p.geoadd("riders:geo", [body.lng, body.lat, str(id)])
        p.set(f"online:{id}", "1", ex=60)
        p.execute()
    return {"online": True}


@router.get("/{id}/offers")
def offers(id: UUID, user=Depends(current)):
    require(user, "rider", id)
    rows = (
        db()
        .table("offers")
        .select("offer_id:id,order_id")
        .eq("rider_id", str(id))
        .eq("status", "PENDING")
        .gt("expires_at", datetime.now(timezone.utc).isoformat())
        .execute()
        .data
    )
    return {"offers": rows}


@router.post("/{id}/offers/{offerId}/accept")
def accept(id: UUID, offerId: UUID, user=Depends(current)):
    require(user, "rider", id)
    return db().rpc("accept_offer", dict(r=str(id), f=str(offerId))).execute().data
