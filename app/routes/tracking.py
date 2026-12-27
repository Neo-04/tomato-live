from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from app.services.security import current, require

router = APIRouter(tags=["Planned"])


@router.get("/api/orders/{id}/track", status_code=501)
def track(id: UUID, user=Depends(current)):
    require(user, "customer")
    raise HTTPException(501, "SSE tracking is planned")
