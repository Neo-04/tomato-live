from uuid import UUID

from fastapi import APIRouter, Depends

from app.redis_client import cache
from app.schemas import Point
from app.services import location_service, offer_service
from app.services.security import current, require

router = APIRouter(prefix="/api/riders", tags=["Riders"])


@router.post("/{id}/location")
def location(id: UUID, body: Point, user=Depends(current)):
    require(user, "rider", id)
    return location_service.update_location(cache, id, body)


@router.get("/{id}/offers")
def offers(id: UUID, user=Depends(current)):
    require(user, "rider", id)
    return offer_service.inbox(id)


@router.post("/{id}/offers/{offerId}/accept")
def accept(id: UUID, offerId: UUID, user=Depends(current)):
    require(user, "rider", id)
    return offer_service.accept(id, offerId)
